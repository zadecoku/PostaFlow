"""Phase 6.5: terms acceptance, versioned legal documents and privacy requests."""
import json

from app.extensions import db
from app.legal import LEGAL_DOCUMENTS
from app.models import (
    Business, BusinessMembership, DataRequest, LegalAcceptance, PlatformAuditLog, User,
)

from test_app import app, client, login  # noqa: F401  (fixtures)
from test_app import clear_cached_login_user
from test_phase65 import naive_now

REGISTRATION = {
    "name": "Pronar i Ri", "email": "new-owner@example.com", "password": "password123",
    "password_confirmation": "password123", "business_name": "Biznes i Ri",
}


def test_registration_requires_and_records_versioned_acceptance(client, app):
    refused = client.post("/auth/register", data=REGISTRATION)
    assert refused.status_code == 200
    assert "duhet të pranoni" in refused.get_data(as_text=True)
    with app.app_context():
        assert User.query.filter_by(email="new-owner@example.com").first() is None

    accepted = client.post("/auth/register", data={**REGISTRATION, "accept_terms": "yes"})
    assert accepted.status_code == 302
    with app.app_context():
        user = User.query.filter_by(email="new-owner@example.com").one()
        rows = {(row.document, row.version) for row in LegalAcceptance.query.filter_by(user_id=user.id)}
        assert rows == {(key, meta["version"]) for key, meta in LEGAL_DOCUMENTS.items()}
        assert all(row.accepted_at and row.ip_hash for row in LegalAcceptance.query.filter_by(user_id=user.id))


def test_existing_users_are_not_backfilled_and_legal_pages_keep_draft_banner(client, app):
    with app.app_context():
        assert LegalAcceptance.query.count() == 0
    for path, key in (("/kushtet", "terms"), ("/privatesia", "privacy"), ("/politika-e-abonimit", "subscription")):
        html = client.get(path).get_data(as_text=True)
        assert "DRAFT" in html and "[Për t'u plotësuar]" in html
        assert LEGAL_DOCUMENTS[key]["version"] in html


def test_user_can_record_privacy_requests_and_export_own_data(client, app):
    login(client)
    page = client.get("/settings/privacy/")
    assert page.status_code == 200 and "Privatësia dhe të dhënat" in page.get_data(as_text=True)
    assert client.post("/settings/privacy/", data={"request_type": "bogus"}).status_code == 302
    client.post("/settings/privacy/", data={"request_type": "access", "details": "Dua kopjen"})
    client.post("/settings/privacy/", data={"request_type": "access"})  # duplicate open request
    client.post("/settings/privacy/", data={"request_type": "deletion"})
    with app.app_context():
        assert DataRequest.query.filter_by(request_type="access").count() == 1
        assert DataRequest.query.count() == 2
        assert all(item.status == "submitted" for item in DataRequest.query)

    export = client.get("/settings/privacy/export.json")
    assert export.status_code == 200
    payload = json.loads(export.get_data(as_text=True))
    assert payload["profile"]["email"] == "owner@test.local"
    assert {item["type"] for item in payload["data_requests"]} == {"access", "deletion"}
    assert "password" not in export.get_data(as_text=True).lower().replace("password123", "")
    assert "password_hash" not in json.dumps(payload)


def make_platform_admin(app):
    with app.app_context():
        admin = User(name="Admin", email="admin@test.local", platform_admin=True,
                     email_verified_at=naive_now())
        admin.set_password("password123")
        db.session.add(admin)
        db.session.commit()


def test_platform_admin_handles_requests_without_deleting_data(client, app):
    login(client)
    client.post("/settings/privacy/", data={"request_type": "account_closure"})
    client.post("/settings/privacy/", data={"request_type": "deletion"})
    with app.app_context():
        closure_id = DataRequest.query.filter_by(request_type="account_closure").one().id
        deletion_id = DataRequest.query.filter_by(request_type="deletion").one().id
        owner_id = User.query.filter_by(email="owner@test.local").one().id
    owner_session = client
    make_platform_admin(app)
    with app.app_context():
        counts_before = (User.query.count(), Business.query.count(), BusinessMembership.query.count())
    admin = app.test_client()
    clear_cached_login_user(app)
    admin.post("/auth/login", data={"email": "admin@test.local", "password": "password123"})
    clear_cached_login_user(app)
    queue = admin.get("/platform-admin/data-requests")
    assert queue.status_code == 200 and "owner@test.local" in queue.get_data(as_text=True)

    # Closing requires a note.
    admin.post(f"/platform-admin/data-requests/{closure_id}/update", data={"status": "completed"})
    with app.app_context():
        assert db.session.get(DataRequest, closure_id).status == "submitted"
    # Account action only applies to closure requests.
    assert admin.post(f"/platform-admin/data-requests/{deletion_id}/update", data={
        "status": "in_review", "account_action": "deactivate",
    }).status_code == 400

    admin.post(f"/platform-admin/data-requests/{closure_id}/update", data={
        "status": "completed", "resolution_note": "Llogaria u çaktivizua sipas kërkesës.",
        "account_action": "deactivate",
    })
    admin.post(f"/platform-admin/data-requests/{deletion_id}/update", data={
        "status": "completed", "resolution_note": "Trajtuar manualisht; asnjë fshirje automatike.",
    })
    with app.app_context():
        owner = db.session.get(User, owner_id)
        assert owner.active is False
        closure = db.session.get(DataRequest, closure_id)
        assert closure.status == "completed" and closure.handled_at and closure.handled_by_id
        assert (User.query.count(), Business.query.count(), BusinessMembership.query.count()) == counts_before
        actions = PlatformAuditLog.query.filter_by(action="data_request_updated").all()
        assert len(actions) == 2 and any("account=inactive" in (a.details or "") for a in actions)
    # The closed account's session no longer works.
    clear_cached_login_user(app)
    assert owner_session.get("/dashboard/").status_code == 302
    clear_cached_login_user(app)

    # Reversible: the account can be reactivated.
    admin.post(f"/platform-admin/data-requests/{closure_id}/update", data={
        "status": "completed", "resolution_note": "Riaktivizuar.", "account_action": "reactivate",
    })
    with app.app_context():
        assert db.session.get(User, owner_id).active is True


def test_reacceptance_is_enforced_only_when_enabled(client, app):
    login(client)
    assert client.get("/dashboard/").status_code == 200
    app.config["LEGAL_ACCEPTANCE_ENFORCED"] = True
    response = client.get("/dashboard/")
    assert response.status_code == 302 and "/settings/privacy/accept" in response.headers["Location"]
    assert client.get("/settings/privacy/accept").status_code == 200
    client.post("/settings/privacy/accept", data={"accept_terms": "yes"})
    assert client.get("/dashboard/").status_code == 200
    with app.app_context():
        assert LegalAcceptance.query.count() == len(LEGAL_DOCUMENTS)
