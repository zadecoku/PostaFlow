from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo


DEFAULT_BUSINESS_TIMEZONE = "Europe/Tirane"


def business_timezone(business):
    settings = getattr(business, "settings", None)
    return ZoneInfo(settings.timezone if settings and settings.timezone else DEFAULT_BUSINESS_TIMEZONE)


def local_midnight_to_utc_naive(value, zone):
    return datetime.combine(value, time.min, tzinfo=zone).astimezone(timezone.utc).replace(tzinfo=None)


def utc_naive_to_local(value, zone):
    return value.replace(tzinfo=timezone.utc).astimezone(zone)


def request_period_bounds(business):
    """Report period from ?start=YYYY-MM-DD&end=YYYY-MM-DD (inclusive local days).

    Defaults to the current local month. Returns UTC-naive bounds of local
    midnights plus the local dates and zone:
    (start_utc, end_utc_exclusive, start_date, end_date_exclusive, zone).
    """
    from datetime import timedelta
    from flask import abort, request

    start_text = request.args.get("start", "").strip()
    end_text = request.args.get("end", "").strip()
    zone = business_timezone(business)
    today = datetime.now(zone).date()
    try:
        start_date = datetime.strptime(start_text, "%Y-%m-%d").date() if start_text else today.replace(day=1)
        end_date = (
            datetime.strptime(end_text, "%Y-%m-%d").date() + timedelta(days=1)
            if end_text else (today.replace(day=28) + timedelta(days=4)).replace(day=1)
        )
    except ValueError:
        abort(400)
    if end_date <= start_date:
        abort(400)
    return (
        local_midnight_to_utc_naive(start_date, zone),
        local_midnight_to_utc_naive(end_date, zone),
        start_date,
        end_date,
        zone,
    )
