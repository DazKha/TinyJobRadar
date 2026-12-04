import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from db import connect
from services.sync import SYNC_LOCK, load_preferences, refresh


async def daily_scheduler_loop() -> None:
    last_local_date = None
    with connect() as conn:
        row = conn.execute("SELECT started_at FROM sync_runs WHERE trigger_type='scheduled' ORDER BY started_at DESC LIMIT 1").fetchone()
    last_started = datetime.fromisoformat(row["started_at"]) if row else None
    while True:
        try:
            preferences = load_preferences()
            if preferences.get("daily_refresh_enabled"):
                zone_name = preferences.get("timezone") or "Asia/Ho_Chi_Minh"
                try:
                    zone = ZoneInfo(zone_name)
                except ZoneInfoNotFoundError:
                    zone = ZoneInfo("Asia/Ho_Chi_Minh")
                local_now = datetime.now(zone)
                if last_started and last_local_date is None:
                    last_local_date = last_started.astimezone(zone).date()
                target = preferences.get("daily_refresh_time", "08:00")
                if local_now.strftime("%H:%M") == target and last_local_date != local_now.date() and not SYNC_LOCK.locked():
                    last_local_date = local_now.date()
                    try:
                        await refresh(trigger_type="scheduled")
                        last_started = datetime.now(zone)
                    except RuntimeError:
                        pass
        except Exception:
            # A transient local error must not terminate the API process.
            pass
        await asyncio.sleep(20)
