"""
Google Sheets Legacy Timetable Parser & Two-Way Master View Synchronizer.

Understands the academy's existing cell conventions:
- "4:00–5:00 PM" or "5:15-6:15 PM"  -> Regular 60m slot
- "2:30 PM"                         -> Regular 60m slot (inferred 2:30-3:30 PM)
- "Comp 7 PM" or "Comp 4:00-5:00 PM"-> Compensation session
- "Online" or "4:00 PM Online"      -> Online modality
- "Holiday"                         -> Cancelled Holiday marker
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import time
import re
from typing import Dict, List, Optional

from engine.models import SessionType

WEEKDAY_COLUMNS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

RANGE_REGEX = re.compile(
    r"(?P<comp>comp\s*)?(?P<sh>\d{1,2})(?::(?P<sm>\d{2}))?\s*[-\u2013\u2014to]+\s*"
    r"(?P<eh>\d{1,2})(?::(?P<em>\d{2}))?\s*(?P<meridiem>am|pm)?(?P<online>\s*online)?",
    re.IGNORECASE,
)
SINGLE_TIME_REGEX = re.compile(
    r"(?P<comp>comp\s*)?(?P<sh>\d{1,2})(?::(?P<sm>\d{2}))?\s*(?P<meridiem>am|pm)(?P<online>\s*online)?",
    re.IGNORECASE,
)


@dataclass
class ParsedSheetCell:
    raw_value: str
    is_empty: bool = False
    is_holiday: bool = False
    is_online_flag_only: bool = False
    is_online: bool = False
    session_type: SessionType = SessionType.REGULAR
    start_time: Optional[time] = None
    end_time: Optional[time] = None
    parse_warning: Optional[str] = None


def _to_24h(hour: int, minute: int, meridiem: Optional[str], fallback_pm: bool = True) -> time:
    m = (meridiem or ("pm" if fallback_pm and hour < 11 else "am")).lower()
    if m == "pm" and hour != 12:
        hour += 12
    elif m == "am" and hour == 12:
        hour = 0
    return time(hour=hour % 24, minute=minute)


def parse_timetable_cell(cell_text: str, default_duration_mins: int = 60) -> ParsedSheetCell:
    cleaned = (cell_text or "").strip()
    if not cleaned or cleaned in ("-", "--", "N/A"):
        return ParsedSheetCell(raw_value=cleaned, is_empty=True)

    lowered = cleaned.lower()
    if lowered == "holiday":
        return ParsedSheetCell(raw_value=cleaned, is_holiday=True)
    if lowered == "online":
        return ParsedSheetCell(raw_value=cleaned, is_online_flag_only=True, is_online=True)

    m_range = RANGE_REGEX.search(cleaned)
    if m_range:
        meridiem = m_range.group("meridiem")
        sh = int(m_range.group("sh"))
        sm = int(m_range.group("sm") or 0)
        eh = int(m_range.group("eh"))
        em = int(m_range.group("em") or 0)

        end_t = _to_24h(eh, em, meridiem)
        # Handle e.g. "11:30-12:30 PM" where start is AM and end is PM
        start_meridiem = "am" if (meridiem and meridiem.lower() == "pm" and sh == 11 and eh == 12) else meridiem
        start_t = _to_24h(sh, sm, start_meridiem)
        is_comp = bool(m_range.group("comp"))
        is_online = bool(m_range.group("online")) or ("online" in lowered)
        return ParsedSheetCell(
            raw_value=cleaned,
            is_online=is_online,
            session_type=SessionType.COMPENSATION if is_comp else SessionType.REGULAR,
            start_time=start_t,
            end_time=end_t,
        )

    m_single = SINGLE_TIME_REGEX.search(cleaned)
    if m_single:
        sh = int(m_single.group("sh"))
        sm = int(m_single.group("sm") or 0)
        start_t = _to_24h(sh, sm, m_single.group("meridiem"))
        total_end_mins = (start_t.hour * 60 + start_t.minute + default_duration_mins) % (24 * 60)
        end_t = time(hour=total_end_mins // 60, minute=total_end_mins % 60)
        is_comp = bool(m_single.group("comp"))
        is_online = bool(m_single.group("online")) or ("online" in lowered)
        return ParsedSheetCell(
            raw_value=cleaned,
            is_online=is_online,
            session_type=SessionType.COMPENSATION if is_comp else SessionType.REGULAR,
            start_time=start_t,
            end_time=end_t,
        )

    return ParsedSheetCell(
        raw_value=cleaned,
        parse_warning=f"Unrecognized cell format '{cleaned}' — flagged for human audit in Phase 1.",
    )


def format_timetable_row_for_sheets(
    trainer_name: str,
    batch_code: str,
    location_name: str,
    weekday_slots: Dict[int, str],
    updated_iso: str,
) -> List[str]:
    """Formats a database recurring/weekly state back into the familiar 11-column Google Sheet view."""
    return [
        trainer_name,
        batch_code,
        location_name,
        weekday_slots.get(0, ""),
        weekday_slots.get(1, ""),
        weekday_slots.get(2, ""),
        weekday_slots.get(3, ""),
        weekday_slots.get(4, ""),
        weekday_slots.get(5, ""),
        weekday_slots.get(6, ""),
        updated_iso,
    ]
