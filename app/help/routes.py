from flask import Blueprint, abort, current_app, g, render_template, request
from flask_login import current_user
from werkzeug.exceptions import HTTPException

from ..notification_service import allowed_permission_keys
from ..tenant import current_business
from .content import ARTICLES, CATEGORIES, FAQ, get_article, search


help_bp = Blueprint("help", __name__, url_prefix="/ndihme")


def _membership_or_none():
    if not current_user.is_authenticated:
        return None
    try:
        current_business()
    except HTTPException:
        return None
    return getattr(g, "membership", None)


def _visible_links(article):
    """Only show links to existing endpoints the signed-in reader may open."""
    membership = _membership_or_none()
    if membership is None:
        return []
    endpoints = current_app.view_functions
    needed = {permission for _, _, permission in article.get("links", []) if permission}
    allowed = allowed_permission_keys(membership, needed)
    return [
        (label, endpoint) for label, endpoint, permission in article.get("links", [])
        if endpoint in endpoints and (permission is None or permission in allowed)
    ]


@help_bp.route("/")
def index():
    _membership_or_none()
    grouped = {key: [] for key in CATEGORIES}
    for article in ARTICLES:
        grouped[article["category"]].append(article)
    return render_template("help/index.html", categories=CATEGORIES, grouped=grouped, faq=FAQ)


@help_bp.route("/kerko")
def search_view():
    _membership_or_none()
    query = request.args.get("q", "").strip()[:100]
    articles, faq = search(query)
    return render_template("help/search.html", query=query, articles=articles, faq=faq, categories=CATEGORIES)


@help_bp.route("/<slug>")
def article(slug):
    item = get_article(slug)
    if item is None:
        abort(404)
    related = [a for a in ARTICLES if a["category"] == item["category"] and a["slug"] != slug]
    return render_template(
        "help/article.html", article=item, links=_visible_links(item),
        related=related, categories=CATEGORIES,
    )
