"""Support tickets: validation, visibility and rate limiting."""
from datetime import timedelta

from .models import SupportTicket, SupportTicketMessage
from .notification_service import utc_now


CATEGORIES = {
    "account": "Llogaria",
    "billing": "Abonimi dhe pagesat",
    "orders": "Porositë",
    "inventory": "Produktet dhe stoku",
    "shipping": "Dërgesat dhe korrierët",
    "reports": "Raportet",
    "technical": "Problem teknik",
    "other": "Tjetër",
}
PRIORITIES = {"low": "E ulët", "normal": "Normale", "high": "E lartë", "urgent": "Urgjente"}
STATUSES = {
    "open": "E hapur",
    "in_progress": "Në trajtim",
    "awaiting_customer": "Pret përgjigjen tuaj",
    "resolved": "E zgjidhur",
    "closed": "E mbyllur",
}
SUBJECT_MAX = 200
BODY_MIN = 10
BODY_MAX = 5000
TICKETS_PER_HOUR = 10
MESSAGES_PER_HOUR = 60


def clean_text(value, limit):
    return (value or "").replace("\x00", "").strip()[:limit + 1]


def validate_ticket(subject, category, priority, body):
    errors = []
    if len(subject) < 3 or len(subject) > SUBJECT_MAX:
        errors.append(f"Subjekti duhet të ketë 3–{SUBJECT_MAX} karaktere.")
    if category not in CATEGORIES:
        errors.append("Zgjidhni një kategori të vlefshme.")
    if priority not in PRIORITIES:
        errors.append("Zgjidhni një prioritet të vlefshëm.")
    errors.extend(validate_body(body))
    return errors


def validate_body(body):
    if len(body) < BODY_MIN or len(body) > BODY_MAX:
        return [f"Mesazhi duhet të ketë {BODY_MIN}–{BODY_MAX} karaktere."]
    return []


def ticket_rate_limited(user_id, now=None):
    since = (now or utc_now()) - timedelta(hours=1)
    return SupportTicket.query.filter(
        SupportTicket.created_by_id == user_id, SupportTicket.created_at >= since
    ).count() >= TICKETS_PER_HOUR


def message_rate_limited(user_id, now=None):
    since = (now or utc_now()) - timedelta(hours=1)
    return SupportTicketMessage.query.filter(
        SupportTicketMessage.author_id == user_id, SupportTicketMessage.created_at >= since
    ).count() >= MESSAGES_PER_HOUR


def tenant_ticket_query(business_id, user_id, can_see_all):
    query = SupportTicket.query.filter(SupportTicket.business_id == business_id)
    if not can_see_all:
        query = query.filter(SupportTicket.created_by_id == user_id)
    return query


def public_messages(ticket):
    return [message for message in ticket.messages if not message.is_internal]
