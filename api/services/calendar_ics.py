"""Tokenised ICS calendar feed for open bills, paychecks and due dates."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone


def ics_escape(value: str | None) -> str:
    return (
        (value or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def build_ics(
    events: list[dict],
    generated_at: datetime | None = None,
    calendar_name: str = "FinSure Bills",
) -> str:
    stamp = (generated_at or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//FinSure//Bills Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{ics_escape(calendar_name)}",
    ]
    for ev in events:
        raw_date = ev["date"]
        d = raw_date if isinstance(raw_date, date) else date.fromisoformat(str(raw_date))
        date_key = d.strftime("%Y%m%d")
        next_day = (d + timedelta(days=1)).strftime("%Y%m%d")
        ident = ev.get("bill_id") or ev.get("paycheck_id") or ev.get("title")
        uid = f"{ev.get('type', 'event')}-{ident}-{date_key}@finsure"
        desc_parts = [ev.get("title") or "", ev.get("status") or ""]
        if ev.get("installment_total"):
            desc_parts.append(f"installment {ev.get('installment_no')}/{ev.get('installment_total')}")
        description = " · ".join(p for p in desc_parts if p)
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{ics_escape(uid)}",
                f"DTSTAMP:{stamp}",
                f"DTSTART;VALUE=DATE:{date_key}",
                f"DTEND;VALUE=DATE:{next_day}",
                f"SUMMARY:{ics_escape(ev.get('title') or 'Reminder')}",
                f"DESCRIPTION:{ics_escape(description)}",
                "END:VEVENT",
            ]
        )
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
