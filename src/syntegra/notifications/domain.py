"""Notification rules (CEDA §26.1, ADR-034): which channels a notification goes by, when quiet
hours hold it back, and when the daily email digest goes. Pure: no I/O."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta, timezone

WAT = timezone(timedelta(hours=1), "WAT")  # West Africa Time; Nigeria keeps no daylight saving

IN_APP, EMAIL, SMS, PUSH = "in_app", "email", "sms", "push"
CHANNELS = (IN_APP, EMAIL, SMS, PUSH)
HELD_BY_QUIET_HOURS = frozenset({SMS, PUSH})  # in-app and email never wake anyone

# Category → channels on by default. In-app is always on: it is the record of the notification.
CATEGORIES: dict[str, frozenset[str]] = {
    "message": frozenset({IN_APP, PUSH}),
    "announcement": frozenset({IN_APP, PUSH, EMAIL}),
    "emergency": frozenset({IN_APP, PUSH, EMAIL, SMS}),
    "fees": frozenset({IN_APP, EMAIL}),
    "attendance": frozenset({IN_APP, PUSH, SMS}),
    "results": frozenset({IN_APP, PUSH, EMAIL}),
    "behaviour": frozenset({IN_APP, PUSH}),  # rewards, sanctions, wellbeing (ADR-042)
    "send": frozenset({IN_APP, PUSH}),  # support plans and reviews (ADR-043)
    "system": frozenset({IN_APP, EMAIL}),
    "photos": frozenset({IN_APP, PUSH, EMAIL, SMS}),  # passport photo renewal (ADR-066)
}
# Nobody can turn these off: an emergency reaches everyone by every channel they have.
LOCKED: dict[str, frozenset[str]] = {"emergency": CATEGORIES["emergency"]}

DEFAULT_QUIET = (21 * 60, 7 * 60)  # 21:00 to 07:00
DIGEST_AT = time(18, 0)
SMS_MAX = 306  # two concatenated GSM-7 parts


class PreferenceError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Preferences:
    quiet_start: int | None = DEFAULT_QUIET[0]  # minutes after midnight, WAT; None: no quiet hours
    quiet_end: int | None = DEFAULT_QUIET[1]
    email_digest: bool = False
    channels: Mapping[str, frozenset[str]] = field(default_factory=dict)  # category → chosen

    def check(self) -> None:
        if (self.quiet_start is None) != (self.quiet_end is None):
            raise PreferenceError("give both ends of quiet hours, or neither")
        for m in (self.quiet_start, self.quiet_end):
            if m is not None and not 0 <= m < 24 * 60:
                raise PreferenceError("quiet hours are times of day")
        if self.quiet_start is not None and self.quiet_start == self.quiet_end:
            raise PreferenceError("quiet hours must start and end at different times")
        for cat, chosen in self.channels.items():
            if cat not in CATEGORIES:
                raise PreferenceError(f"unknown category {cat}")
            unknown = set(chosen) - set(CHANNELS)
            if unknown:
                raise PreferenceError(f"unknown channel {sorted(unknown)[0]}")


def channels_for(
    category: str,
    prefs: Preferences,
    *,
    emergency: bool,
    reachable: Iterable[str],
) -> frozenset[str]:
    """The channels to use: the person's choice for the category (or its defaults), always in-app,
    everything for an emergency, and only channels they can be reached on."""
    if category not in CATEGORIES:
        raise ValueError(f"unknown category {category}")
    if emergency:
        wanted = CATEGORIES["emergency"]
    elif category in LOCKED:
        wanted = LOCKED[category]
    else:
        wanted = prefs.channels.get(category, CATEGORIES[category])
    return frozenset(wanted & (set(reachable) | {IN_APP})) | {IN_APP}


def _local(now: datetime) -> datetime:
    """Naive datetimes are UTC, as stored (CEDA §11.2)."""
    return (now if now.tzinfo else now.replace(tzinfo=UTC)).astimezone(WAT)


def _back(at: datetime, like: datetime) -> datetime:
    """``at`` in the same form as ``like``: naive UTC, or aware in its zone."""
    if like.tzinfo is None:
        return at.astimezone(UTC).replace(tzinfo=None)
    return at.astimezone(like.tzinfo)


def _minute(now: datetime) -> int:
    local = _local(now)
    return local.hour * 60 + local.minute


def in_quiet_hours(now: datetime, prefs: Preferences) -> bool:
    start, end = prefs.quiet_start, prefs.quiet_end
    if start is None or end is None:
        return False
    m = _minute(now)
    return start <= m < end if start < end else m >= start or m < end


def release_at(now: datetime, channel: str, prefs: Preferences, *, emergency: bool) -> datetime:
    """When a delivery by this channel may go: now, or when quiet hours end. Emergencies override
    quiet hours (CEDA §26.1)."""
    if emergency or channel not in HELD_BY_QUIET_HOURS or not in_quiet_hours(now, prefs):
        return now
    assert prefs.quiet_end is not None
    local = _local(now)
    end = local.replace(
        hour=prefs.quiet_end // 60, minute=prefs.quiet_end % 60, second=0, microsecond=0
    )
    if end <= local:
        end += timedelta(days=1)
    return _back(end, now)


def next_digest(now: datetime) -> datetime:
    """The next daily digest: 18:00 WAT today, or tomorrow once it has passed."""
    local = _local(now)
    at = local.replace(hour=DIGEST_AT.hour, minute=DIGEST_AT.minute, second=0, microsecond=0)
    if at <= local:
        at += timedelta(days=1)
    return _back(at, now)


def sms_text(title: str, body: str) -> str:
    """One short text: the title, then as much of the body as fits."""
    text = f"{title}: {body}" if body else title
    text = " ".join(text.split())
    return text if len(text) <= SMS_MAX else text[: SMS_MAX - 1] + "…"


def hhmm(minutes: int | None) -> str | None:
    return None if minutes is None else f"{minutes // 60:02d}:{minutes % 60:02d}"


def minutes(value: str | None) -> int | None:
    """ "21:30" → 1290. Raises PreferenceError for anything else."""
    if value is None or value == "":
        return None
    try:
        h, m = value.split(":")
        hh, mm = int(h), int(m)
    except ValueError:
        raise PreferenceError("times are HH:MM") from None
    if not (0 <= hh < 24 and 0 <= mm < 60):
        raise PreferenceError("times are HH:MM")
    return hh * 60 + mm
