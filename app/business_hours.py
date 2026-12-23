from __future__ import annotations

import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

RANGE_PATTERN = re.compile(r"([A-Z]{3})(?:-([A-Z]{3}))?\s+(\d{2}:\d{2})-(\d{2}:\d{2})")
DAY_INDEX = {"SEG": 0, "TER": 1, "QUA": 2, "QUI": 3, "SEX": 4, "SAB": 5, "DOM": 6}


def parse_interval(value: str) -> tuple[time, time]:
    start, end = value.split("-", 1)
    return time.fromisoformat(start), time.fromisoformat(end)


def next_opening(now: datetime, business_hours: str, timezone_name: str) -> datetime:
    local = now.astimezone(ZoneInfo(timezone_name))
    for chunk in business_hours.split(";"):
        match = RANGE_PATTERN.match(chunk.strip())
        if not match:
            continue
        start_day, end_day, start_time, end_time = match.groups()
        end_day = end_day or start_day
        days = []
        cursor = DAY_INDEX[start_day]
        last = DAY_INDEX[end_day]
        while True:
            days.append(cursor)
            if cursor == last:
                break
            cursor = (cursor + 1) % 7
        begin, finish = parse_interval(f"{start_time}-{end_time}")
        for offset in range(8):
            day = local.date() + timedelta(days=offset)
            if day.weekday() not in days:
                continue
            opening = datetime.combine(day, begin, tzinfo=local.tzinfo)
            closing = datetime.combine(day, finish, tzinfo=local.tzinfo)
            if local < opening:
                return opening
            if opening <= local < closing:
                return local
    return local + timedelta(hours=1)


def is_open(now: datetime, business_hours: str, timezone_name: str) -> bool:
    return next_opening(now, business_hours, timezone_name) <= now
