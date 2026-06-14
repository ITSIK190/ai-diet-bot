import asyncio
import datetime
import logging

import pytz

from ai_manager import generate_nudge
from local_db import get_users_with_schedules, get_schedules, get_user, get_daily_calories, get_daily_activity_calories

log = logging.getLogger(__name__)

_daily_summary_sent: set = set()


async def send_scheduled_messages(bot):
    tz = pytz.timezone("Asia/Jerusalem")

    while True:
        now = datetime.datetime.now(tz)
        current_time = now.strftime("%H:%M")
        today = now.strftime("%Y-%m-%d")

        try:
            users = await get_users_with_schedules()
            for user in users:
                uid = user["user_id"]
                for s in await get_schedules(uid):
                    if s.get("time", "").strip() == current_time:
                        try:
                            consumed = await get_daily_calories(uid)
                            burned = await get_daily_activity_calories(uid)
                            user_data = await get_user(uid)
                            target = user_data.get("daily_calories", 0)

                            nudge = await generate_nudge(uid)

                            msg = f"⏰ {s['time']} — {s['comment']}\n\n💪 {nudge}"

                            if target > 0:
                                net = consumed - burned
                                remaining = int(target - net)
                                msg += f"\n\n📊 Today: {int(consumed)} eaten • {int(burned)} burned • {remaining} remaining of {int(target)} target"

                            await bot.send_message(uid, msg)
                            log.info(f"Nudge sent to {uid} at {current_time}")
                        except Exception as e:
                            log.error(f"Schedule error for {uid}: {e}")

        except Exception as e:
            log.error(f"Scheduler error: {e}")

        try:
            if current_time == "21:00" and today not in _daily_summary_sent:
                _daily_summary_sent.add(today)
                all_users_data = await get_users_with_schedules()
                seen_uids = {u["user_id"] for u in all_users_data}
                for uid in seen_uids:
                    try:
                        user_data = await get_user(uid)
                        target = user_data.get("daily_calories", 0)
                        if target <= 0:
                            continue
                        consumed = await get_daily_calories(uid)
                        burned = await get_daily_activity_calories(uid)
                        net = consumed - burned
                        remaining = int(target - net)

                        msg = (
                            f"🌙 End-of-day summary\n\n"
                            f"Consumed: {int(consumed)} kcal\n"
                            f"Burned: {int(burned)} kcal\n"
                            f"Net: {int(net)} kcal\n"
                            f"Target: {int(target)} kcal\n"
                            f"Remaining: {remaining} kcal\n"
                        )
                        if remaining > 0:
                            msg += f"\n✅ Under target by {remaining} kcal. Great job!"
                        else:
                            msg += f"\n⚠️ Over target by {abs(remaining)} kcal. Tomorrow is a new day!"

                        await bot.send_message(uid, msg)
                    except Exception as e:
                        log.error(f"Daily summary error for {uid}: {e}")

            if current_time == "00:01":
                yesterday = (now - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
                _daily_summary_sent.discard(yesterday)

        except Exception as e:
            log.error(f"Daily summary scheduler error: {e}")

        await asyncio.sleep(60)
