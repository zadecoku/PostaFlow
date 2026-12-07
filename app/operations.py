"""Operational helpers: health check, log redaction and SQLite backups."""
import logging
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, jsonify
from sqlalchemy import text

from .extensions import db

ops_bp = Blueprint("ops", __name__)

EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# Long URL-safe tokens (verification/reset/invitation tokens, hashes).
TOKEN_PATTERN = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{32,}(?![A-Za-z0-9_-])")


@ops_bp.route("/healthz")
def health():
    """Liveness/readiness probe: no details beyond ok/unavailable."""
    try:
        db.session.execute(text("SELECT 1"))
        return jsonify(status="ok"), 200
    except Exception:
        db.session.rollback()
        return jsonify(status="unavailable"), 503


def redact(message):
    message = EMAIL_PATTERN.sub("[email]", message)
    return TOKEN_PATTERN.sub("[token]", message)


class RedactingFilter(logging.Filter):
    """Masks email addresses and long tokens in log records."""

    def filter(self, record):
        try:
            message = record.getMessage()
        except Exception:
            return True
        cleaned = redact(message)
        if cleaned != message:
            record.msg = cleaned
            record.args = ()
        return True


def configure_logging(app):
    level = getattr(logging, str(app.config.get("LOG_LEVEL", "INFO")).upper(), logging.INFO)
    app.logger.setLevel(level)
    redactor = RedactingFilter()
    for logger in (app.logger, logging.getLogger("postaflow"), logging.getLogger("postaflow.security"),
                   logging.getLogger("werkzeug")):
        if not any(isinstance(item, RedactingFilter) for item in logger.filters):
            logger.addFilter(redactor)
    for handler in logging.getLogger().handlers + app.logger.handlers:
        if not any(isinstance(item, RedactingFilter) for item in handler.filters):
            handler.addFilter(redactor)


def sqlite_database_path(app):
    uri = app.config["SQLALCHEMY_DATABASE_URI"]
    if not uri.startswith("sqlite:///"):
        return None
    raw = uri[len("sqlite:///"):]
    path = Path(raw)
    if not path.is_absolute():
        path = Path(app.instance_path) / raw
    return path


def backup_sqlite(app, destination=None):
    """Consistent online copy with the SQLite backup API, then integrity check.

    Never overwrites an existing file. Returns the backup path.
    """
    source = sqlite_database_path(app)
    if source is None:
        raise RuntimeError("backup-db mbështet vetëm SQLite; për PostgreSQL përdorni pg_dump.")
    if not source.exists():
        raise RuntimeError("Databaza burim nuk u gjet.")
    folder = Path(destination) if destination else Path(app.instance_path) / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    target = folder / f"{source.stem}-{stamp}.db"
    if target.exists():
        raise RuntimeError("Skedari i kopjes ekziston tashmë; nuk mbishkruhet.")
    with sqlite3.connect(f"file:{source}?mode=ro", uri=True) as src, sqlite3.connect(target) as dst:
        src.backup(dst)
    with sqlite3.connect(f"file:{target}?mode=ro", uri=True) as check:
        result = check.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        raise RuntimeError(f"Kontrolli i integritetit dështoi për kopjen: {result}")
    return target


def production_checks(app):
    """Refuse unsafe production configuration (in addition to the existing checks)."""
    if app.config.get("APP_ENV") != "production":
        return
    if app.debug:
        raise RuntimeError("Production requires debug mode to be disabled.")
    if app.config.get("NOTIFICATION_EMAILS_ENABLED"):
        base = app.config.get("APP_BASE_URL", "")
        if not base.startswith("https://"):
            raise RuntimeError("NOTIFICATION_EMAILS_ENABLED requires an https APP_BASE_URL.")
    if app.config.get("CSP_REPORT_ONLY"):
        app.logger.warning("CSP is in report-only mode in production.")
