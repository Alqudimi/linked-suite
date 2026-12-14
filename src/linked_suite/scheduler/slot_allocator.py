"""Collision-free timezone-aware publishing slot allocator."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable, Optional
from zoneinfo import ZoneInfo


def _parse_hhmm(value: str) -> time:
    parts = value.strip().split(":")
    hour = int(parts[0])
    minute = int(parts[1]) if len(parts) > 1 else 0
    return time(hour=hour, minute=minute)


def parse_iso_utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class SlotAllocator:
    """Computes the next optimal future publishing timestamps without collisions."""

    def __init__(
        self,
        posting_times: list[str],
        timezone_name: str = "Asia/Riyadh",
        min_gap_minutes: int = 180,
        max_posts_per_day: int = 3,
    ) -> None:
        self.tz = ZoneInfo(timezone_name)
        self.posting_times = sorted(_parse_hhmm(t) for t in (posting_times or ["09:00", "14:00", "19:30"]))
        self.min_gap = timedelta(minutes=max(1, min_gap_minutes))
        self.max_posts_per_day = max(1, max_posts_per_day)

    def allocate_next_slots(
        self,
        count: int,
        existing_utc_isos: Iterable[str] = (),
        now: Optional[datetime] = None,
        lead_minutes: int = 10,
    ) -> list[str]:
        """Allocate `count` future UTC ISO-8601 publishing timestamps."""
        if count <= 0:
            return []

        now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        earliest_utc = now_utc + timedelta(minutes=max(0, lead_minutes))

        occupied: list[datetime] = []
        day_counts: dict[date, int] = {}

        for raw in existing_utc_isos:
            try:
                dt_utc = parse_iso_utc(raw)
                occupied.append(dt_utc)
                local_day = dt_utc.astimezone(self.tz).date()
                day_counts[local_day] = day_counts.get(local_day, 0) + 1
            except Exception:
                continue

        allocated: list[str] = []
        cursor_day = earliest_utc.astimezone(self.tz).date()
        max_days_search = max(365, count * 3)

        for day_offset in range(max_days_search):
            if len(allocated) >= count:
                break
            current_day = cursor_day + timedelta(days=day_offset)
            if day_counts.get(current_day, 0) >= self.max_posts_per_day:
                continue

            for slot_time in self.posting_times:
                if len(allocated) >= count:
                    break
                if day_counts.get(current_day, 0) >= self.max_posts_per_day:
                    break

                candidate_local = datetime.combine(current_day, slot_time, tzinfo=self.tz)
                candidate_utc = candidate_local.astimezone(timezone.utc)

                if candidate_utc < earliest_utc:
                    continue

                if any(abs(candidate_utc - occ) < self.min_gap for occ in occupied):
                    continue

                occupied.append(candidate_utc)
                day_counts[current_day] = day_counts.get(current_day, 0) + 1
                allocated.append(candidate_utc.isoformat())

        return allocated
