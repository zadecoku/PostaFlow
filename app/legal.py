"""Legal document versions and acceptance records.

The documents are DRAFTS pending professional legal review (see
docs/LEGAL_ASSUMPTIONS.md). Versions identify exactly which text a user
accepted; bump a version whenever the text of that document changes.
No legal facts (entity, NIPT, retention periods, refunds) are defined here.
"""
import hashlib
import hmac

from flask import current_app, request

from .extensions import db
from .models import LegalAcceptance

LEGAL_LAST_UPDATED = "7 dhjetor 2026"

# Documents accepted at registration, with the version of the current text.
LEGAL_DOCUMENTS = {
    "terms": {"version": "2026-12-04-draft", "title": "Kushtet e përdorimit", "endpoint": "public.terms"},
    "privacy": {"version": "2026-12-07-draft", "title": "Politika e privatësisë", "endpoint": "public.privacy"},
    "subscription": {"version": "2026-12-04-draft", "title": "Politika e abonimit",
                     "endpoint": "public.subscription_policy"},
}


def _ip_hash():
    secret = current_app.config["SECRET_KEY"].encode("utf-8")
    return hmac.new(secret, f"legal-ip:{request.remote_addr or 'unknown'}".encode("utf-8"),
                    hashlib.sha256).hexdigest()


def record_acceptance(user, documents=None):
    """Record acceptance of the current version of each document (idempotent)."""
    for key in documents or LEGAL_DOCUMENTS:
        version = LEGAL_DOCUMENTS[key]["version"]
        exists = LegalAcceptance.query.filter_by(user_id=user.id, document=key, version=version).first()
        if exists is None:
            db.session.add(LegalAcceptance(user_id=user.id, document=key, version=version,
                                           ip_hash=_ip_hash()))


def pending_documents(user):
    """Documents whose current version this user has not accepted."""
    accepted = {
        (row.document, row.version)
        for row in LegalAcceptance.query.filter_by(user_id=user.id).all()
    }
    return [key for key, meta in LEGAL_DOCUMENTS.items() if (key, meta["version"]) not in accepted]
