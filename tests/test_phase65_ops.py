"""Phase 6.5: health check, log redaction, production guards, backups, query budget."""
import logging
import sqlite3

import pytest
from sqlalchemy import event

from app import create_app
from app.extensions import db
from app.operations import RedactingFilter, backup_sqlite, redact

from test_app import TestConfig, app, client, login  # noqa: F401  (fixtures)


def test_health_check_is_public_and_minimal(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_health_check_reports_database_failure_without_details(client, app, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("database password=secret")
    monkeypatch.setattr(db.session, "execute", broken)
    response = client.get("/healthz")
    assert response.status_code == 503
    assert response.get_json() == {"status": "unavailable"}
    assert b"secret" not in response.data


def test_log_redaction_masks_emails_and_tokens():
    token = "Abc123_-" * 6
    assert redact(f"user owner@test.local reset {token}") == "user [email] reset [token]"
    record = logging.LogRecord("postaflow", logging.INFO, __file__, 1,
                               "login failed for %s", ("someone@example.com",), None)
    RedactingFilter().filter(record)
    assert record.getMessage() == "login failed for [email]"


class ProductionConfig(TestConfig):
    APP_ENV = "production"
    SECRET_KEY = "x" * 40
    SESSION_COOKIE_SECURE = True


def test_production_refuses_insecure_notification_email_base_url():
    class Unsafe(ProductionConfig):
        NOTIFICATION_EMAILS_ENABLED = True
        APP_BASE_URL = "http://postaflow.example"
    with pytest.raises(RuntimeError, match="https APP_BASE_URL"):
        create_app(Unsafe)

    class Safe(ProductionConfig):
        NOTIFICATION_EMAILS_ENABLED = True
        APP_BASE_URL = "https://postaflow.example"
    assert create_app(Safe).config["APP_ENV"] == "production"


def test_backup_db_creates_verified_copy_and_never_overwrites(tmp_path, monkeypatch):
    source = tmp_path / "source.db"
    with sqlite3.connect(source) as connection:
        connection.execute("create table sample (id integer primary key, name text)")
        connection.execute("insert into sample (name) values ('a'), ('b')")

    class FileConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{source.as_posix()}"

    app = create_app(FileConfig)
    target = backup_sqlite(app, tmp_path / "backups")
    with sqlite3.connect(target) as connection:
        assert connection.execute("select count(*) from sample").fetchone()[0] == 2
    assert target.parent == tmp_path / "backups"

    # A second backup in the same second would reuse the name: refused, not overwritten.
    import app.operations as operations
    from datetime import datetime as real_datetime

    class FrozenDatetime(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return real_datetime(2026, 12, 7, 12, 0, 0, tzinfo=tz)

    monkeypatch.setattr(operations, "datetime", FrozenDatetime)
    first = backup_sqlite(app, tmp_path / "frozen")
    first_bytes = first.read_bytes()
    with pytest.raises(RuntimeError, match="nuk mbishkruhet"):
        backup_sqlite(app, tmp_path / "frozen")
    assert first.read_bytes() == first_bytes

    # Non-SQLite databases are refused (no driver needed: only the URI is read).
    app.config["SQLALCHEMY_DATABASE_URI"] = "postgresql://user:pw@localhost/db"
    with pytest.raises(RuntimeError, match="SQLite"):
        backup_sqlite(app, tmp_path)

    result = create_app(FileConfig).test_cli_runner().invoke(args=["backup-db", "--dest", str(tmp_path / "cli")])
    assert result.exit_code == 0 and "verifikua" in result.output


def count_queries(app, client, path):
    with app.app_context():
        engine = db.engine
    counter = [0]

    def count(*args, **kwargs):
        counter[0] += 1

    event.listen(engine, "before_cursor_execute", count)
    try:
        assert client.get(path).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", count)
    return counter[0]


def test_page_query_budget(client, app):
    """Permission checks are resolved once per request (baseline before Phase 6.5:
    orders 25, products 26, dashboard 59 queries on an empty business)."""
    login(client)
    client.get("/dashboard/")  # first visit runs the notification scan
    assert count_queries(app, client, "/orders/") <= 18
    assert count_queries(app, client, "/products/") <= 20
    assert count_queries(app, client, "/dashboard/") <= 46
