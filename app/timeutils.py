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
