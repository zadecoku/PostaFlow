"""Server-side storage for product import previews.

Previews can hold thousands of rows, far beyond the ~4 KB a browser keeps in a
cookie, so only a random token and the business id live in the session; the
rows are stored as JSON under instance/import_previews/<business_id>/.
Previews expire after PREVIEW_TTL_SECONDS and are removed when confirmed.
"""
import json
import os
import secrets
import time
from pathlib import Path

from flask import current_app, session

SESSION_KEY = "product_import_preview"
PREVIEW_TTL_SECONDS = 60 * 60


def _root():
    return Path(current_app.config.get("IMPORT_PREVIEW_FOLDER")
                or Path(current_app.instance_path) / "import_previews")


def _folder(business_id):
    folder = _root() / str(int(business_id))
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _purge_expired(folder):
    cutoff = time.time() - PREVIEW_TTL_SECONDS
    for path in folder.glob("*.json"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            pass


def save_preview(business_id, rows):
    discard_preview()
    folder = _folder(business_id)
    _purge_expired(folder)
    token = secrets.token_hex(16)
    (folder / f"{token}.json").write_text(json.dumps(rows), encoding="utf-8")
    session[SESSION_KEY] = {"token": token, "business_id": int(business_id)}
    return token


def _path_for(business_id):
    ref = session.get(SESSION_KEY)
    if not isinstance(ref, dict) or ref.get("business_id") != int(business_id):
        return None
    token = str(ref.get("token", ""))
    if len(token) != 32 or not all(c in "0123456789abcdef" for c in token):
        return None
    path = _folder(business_id) / f"{token}.json"
    if not path.exists() or path.stat().st_mtime < time.time() - PREVIEW_TTL_SECONDS:
        return None
    return path


def load_preview(business_id):
    path = _path_for(business_id)
    if path is None:
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def pop_preview(business_id):
    rows = load_preview(business_id)
    discard_preview()
    return rows


def discard_preview():
    ref = session.pop(SESSION_KEY, None)
    if isinstance(ref, dict):
        token = str(ref.get("token", ""))
        if len(token) == 32 and all(c in "0123456789abcdef" for c in token):
            try:
                path = _root() / str(int(ref.get("business_id"))) / f"{token}.json"
                if path.exists():
                    os.remove(path)
            except (OSError, TypeError, ValueError):
                pass
