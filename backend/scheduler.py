from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from db import connect
from services.sync import SYNC_LOCK, load_preferences, refresh


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return ZoneInfo("Asia/Ho_Chi_Minh")


async def daily_scheduler_loop() -> None:
    # A process restart means no prior coroutine can still own these rows.
    now = datetime.now(timezone.utc).isoformat()
    with connect() as conn:
        interrupted = conn.execute("SELECT id,summary_json FROM sync_runs WHERE status='running'").fetchall()
        for row in interrupted:
            summary = json.loads(row["summary_json"] or "{}")
            summary.update({"status": "interrupted", "message": "Application stopped during refresh; work will resume on the next run."})
            conn.execute("UPDATE sync_runs SET status='interrupted',ended_at=?,summary_json=? WHERE id=?", (now, json.dumps(summary), row["id"]))
        row = conn.execute("SELECT started_at FROM sync_runs WHERE trigger_type='scheduled' AND status IN ('success','partial') ORDER BY started_at DESC LIMIT 1").fetchone()
    last_completed_day = datetime.fromisoformat(row["started_at"]) if row else None
    last_failed_attempt: datetime | None = None

    while True:
        try:
            preferences = load_preferences()
            if preferences.get("daily_refresh_enabled"):
                zone = _zone(preferences.get("timezone") or "Asia/Ho_Chi_Minh")
                local_now = datetime.now(zone)
                target = preferences.get("daily_refresh_time", "08:00")
                target_time = datetime.strptime(target, "%H:%M").time()
                completed_local_day = last_completed_day.astimezone(zone).date() if last_completed_day else None
                failed_recently = last_failed_attempt and local_now - last_failed_attempt < timedelta(minutes=30)
                if local_now.time().replace(tzinfo=None) >= target_time and completed_local_day != local_now.date() and not failed_recently and not SYNC_LOCK.locked():
                    try:
                        result = await refresh(trigger_type="scheduled")
                        if result.get("status") in {"success", "partial"}:
                            last_completed_day = datetime.now(timezone.utc)
                            last_failed_attempt = None
                        else:
                            last_failed_attempt = local_now
                    except RuntimeError:
                        # Another refresh acquired the lock between the check and call.
                        pass
        except Exception:
            # A local scheduling error must not terminate the API process.
            pass
        await asyncio.sleep(20)
