import asyncio
import json
import logging
import os
import urllib.parse
from datetime import datetime
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import BotCommand, CallbackQuery, Message, InlineKeyboardMarkup, InlineKeyboardButton
from local_db import init_db, get_user, save_user, get_schedules, delete_schedule
from keyboards import profile_webapp_keyboard, schedule_keyboard
from bmi_calculator import calculate_goal_calories
from ai_manager import generate_response, generate_nudge
from schedule_manager import send_scheduled_messages

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("bot.log", encoding="utf-8"),
    ],
)
log = logging.getLogger(__name__)

bot = Bot(token=os.getenv("TELEGRAM_BOT_TOKEN"))
dp = Dispatcher()

WEBAPP_URL = os.getenv("WEBAPP_URL", "https://itsik190.github.io/ai-diet-bot/")
PHOTOS_DIR = os.path.join(os.path.dirname(__file__), "photos")
os.makedirs(PHOTOS_DIR, exist_ok=True)


def prof(data: dict) -> str:
    if not data:
        return "No profile yet. Tap Edit Profile below to start!"
    lines = []
    if data.get("name"): lines.append(f"Name: {data['name']}")
    if data.get("age"): lines.append(f"Age: {data['age']}")
    if data.get("gender"): lines.append(f"Gender: {data['gender']}")
    if data.get("height_cm"): lines.append(f"Height: {data['height_cm']} cm")
    if data.get("weight_kg"): lines.append(f"Weight: {data['weight_kg']} kg")
    if data.get("goal_kg"): lines.append(f"Goal: {data['goal_kg']} kg")
    if data.get("activity"): lines.append(f"Activity: {data['activity']}")
    if data.get("diet"): lines.append(f"Diet: {data['diet']}")
    if data.get("meals_per_day"): lines.append(f"Meals/day: {data['meals_per_day']}")
    if data.get("fasting"):
        lines.append(f"Eating window: {data.get('fasting_start','')} - {data.get('fasting_stop','')}")
    if data.get("bmi"): lines.append(f"BMI: {data['bmi']:.1f}")
    if data.get("daily_calories"): lines.append(f"Calories: {data['daily_calories']} kcal")

    missing = []
    for k, label in [("name","Name"),("age","Age"),("gender","Gender"),("height_cm","Height"),("weight_kg","Weight"),("goal_kg","Goal"),("activity","Activity"),("diet","Diet"),("meals_per_day","Meals")]:
        if not data.get(k, 0):
            missing.append(label)

    text = "Profile\n\n" + "\n".join(lines) if lines else "Profile\n\n(empty)"
    if missing:
        text += f"\n\nMissing: {', '.join(missing)}"
    return text


async def upd_msg(msg, text, **kw):
    try:
        await msg.edit_text(text, **kw)
    except TelegramBadRequest as e:
        if "not modified" not in str(e).lower():
            try:
                await msg.answer(text, **kw)
            except Exception:
                pass


async def ans(cb, **kw):
    try:
        await cb.answer(**kw)
    except Exception:
        pass


async def go_home(message, uid):
    data = await get_user(uid)
    url = _build_webapp_url(data)
    await message.answer(prof(data), reply_markup=profile_webapp_keyboard(url))


async def go_home_cb(cb, uid):
    data = await get_user(uid)
    url = _build_webapp_url(data)
    await upd_msg(cb.message, prof(data), reply_markup=profile_webapp_keyboard(url))


def _build_webapp_url(data: dict) -> str:
    params = {}
    if data.get("name"): params["name"] = data["name"]
    if data.get("age"): params["age"] = str(data["age"])
    if data.get("gender"): params["gender"] = data["gender"]
    if data.get("height_cm"): params["height"] = str(data["height_cm"])
    if data.get("weight_kg"): params["weight"] = str(data["weight_kg"])
    if data.get("goal_kg"): params["goal"] = str(data["goal_kg"])
    if data.get("activity"): params["activity"] = data["activity"]
    if data.get("diet"): params["diet"] = data["diet"]
    if data.get("meals_per_day"): params["meals"] = str(data["meals_per_day"])
    if data.get("fasting"):
        params["fasting"] = "1"
        params["fasting_start"] = data.get("fasting_start", "12:00")
        params["fasting_stop"] = data.get("fasting_stop", "20:00")
    if params:
        return WEBAPP_URL + "?" + urllib.parse.urlencode(params)
    return WEBAPP_URL


@dp.message(Command("start"))
async def cmd_start(message: Message):
    uid = str(message.from_user.id)
    existing = await get_user(uid)
    if not existing.get("name"):
        await save_user(uid, {"name": message.from_user.first_name or "Friend"})
    await go_home(message, uid)


@dp.message(Command("help"))
async def cmd_help(message: Message):
    text = (
        "I'm your AI diet coach! Here's what I can do:\n\n"
        "Just talk to me naturally:\n"
        "• \"I had a chicken salad\" → I'll log the meal\n"
        "• \"I weigh 78 kg\" → I'll update your biometrics\n"
        "• \"Went for a 30 min run\" → I'll log the activity\n"
        "• \"How am I doing today?\" → I'll show your daily balance\n"
        "• \"Remind me to drink water at 2pm\" → I'll set a reminder\n"
        "• Send a photo of your meal → I'll analyze it\n\n"
        "Commands:\n"
        "/schedule — Manage scheduled nudges\n"
        "/nudge — Get encouragement\n"
        "/today — Today's calorie summary\n"
        "/log [food] — Quick meal log"
    )
    await message.answer(text)


@dp.message(Command("schedule"))
async def cmd_sched(message: Message):
    uid = str(message.from_user.id)
    resp = await generate_response(uid, "Show me my scheduled remind me to list them")
    await message.answer(resp, reply_markup=schedule_keyboard())


@dp.message(Command("nudge"))
async def cmd_nudge(message: Message):
    uid = str(message.from_user.id)
    try:
        resp = await generate_nudge(uid)
        await message.answer(f"💪 {resp}")
    except Exception as e:
        log.error(f"Nudge error: {e}")
        await message.answer("💪 Keep going, you're doing great!")


@dp.message(Command("today"))
async def cmd_today(message: Message):
    uid = str(message.from_user.id)
    resp = await generate_response(uid, "Show me my daily summary")
    await message.answer(resp)


@dp.message(Command("log"))
async def cmd_log(message: Message):
    uid = str(message.from_user.id)
    text = message.text.replace("/log", "", 1).strip()
    if not text:
        await message.answer("Usage: /log [what you ate]\nExample: /log chicken salad with rice")
        return
    resp = await generate_response(uid, f"I just ate: {text}")
    await message.answer(resp)


@dp.message(F.photo)
async def photo_handler(message: Message):
    uid = str(message.from_user.id)
    try:
        photo = message.photo[-1]
        file = await bot.get_file(photo.file_id)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{uid}_{timestamp}.jpg"
        filepath = os.path.join(PHOTOS_DIR, filename)
        await bot.download_file(file.file_path, filepath)

        from local_db import add_pending_image
        await add_pending_image(uid, filepath)

        await message.answer("📸 Got the photo! Analyzing your meal now... Results coming right up!")
        log.info(f"Photo saved for uid={uid}: {filepath}")
    except Exception as e:
        log.error(f"Photo download error: {e}", exc_info=True)
        await message.answer(f"Sorry, couldn't process the photo: {e}")


@dp.message(F.web_app_data)
async def webapp_submit(message: Message):
    try:
        raw = message.web_app_data.data
        log.info(f"WebApp data received: {raw[:200]}")
        data = json.loads(raw)
        uid = str(message.from_user.id)
        await save_user(uid, {
            "name": data.get("name", ""),
            "age": int(data.get("age", 0)),
            "gender": data.get("gender", ""),
            "height_cm": int(data.get("height", 0)),
            "weight_kg": float(data.get("weight", 0)),
            "goal_kg": float(data.get("goal", 0)),
            "activity": data.get("activity", "sedentary"),
            "diet": data.get("diet", ""),
            "meals_per_day": int(data.get("meals", 0)),
            "fasting": 1 if data.get("fasting") else 0,
            "fasting_start": data.get("fasting_start", ""),
            "fasting_stop": data.get("fasting_stop", ""),
        })
        d = await get_user(uid)
        w = d.get("weight_kg", 0)
        h = d.get("height_cm", 0)
        age = d.get("age", 0)
        gender = d.get("gender", "")
        goal = d.get("goal_kg", 0)
        activity = d.get("activity", "sedentary")
        if all([w, h, age, gender, goal]):
            bmi = w / ((h / 100) ** 2)
            cal = calculate_goal_calories(w, h, age, gender, activity, goal)
            await save_user(uid, {"bmi": round(bmi, 2), "daily_calories": cal})
        await go_home(message, uid)
        log.info(f"Profile saved for uid={uid}")
    except Exception as e:
        log.error(f"WebApp save error: {e}", exc_info=True)
        await message.answer(f"Error saving profile: {e}")


@dp.message(F.text)
async def catch_all(message: Message):
    text = message.text.strip()
    if not text:
        return
    if text.lower() in ("nudge me", "nudge", "nudge_me"):
        uid = str(message.from_user.id)
        try:
            resp = await generate_nudge(uid)
            await message.answer(f"💪 {resp}")
        except Exception as e:
            log.error(f"Nudge error: {e}")
            await message.answer("💪 Keep going, you're doing great!")
        return
    if text.startswith('{"name"') or text.startswith('{"age"'):
        log.info(f"Detected WebApp JSON data in text message, treating as profile save")
        try:
            data = json.loads(text)
            uid = str(message.from_user.id)
            await save_user(uid, {
                "name": data.get("name", ""),
                "age": int(data.get("age", 0)),
                "gender": data.get("gender", ""),
                "height_cm": int(data.get("height", 0)),
                "weight_kg": float(data.get("weight", 0)),
                "goal_kg": float(data.get("goal", 0)),
                "activity": data.get("activity", "sedentary"),
                "diet": data.get("diet", ""),
                "meals_per_day": int(data.get("meals", 0)),
                "fasting": 1 if data.get("fasting") else 0,
                "fasting_start": data.get("fasting_start", ""),
                "fasting_stop": data.get("fasting_stop", ""),
            })
            d = await get_user(uid)
            w = d.get("weight_kg", 0)
            h = d.get("height_cm", 0)
            age = d.get("age", 0)
            gender = d.get("gender", "")
            goal = d.get("goal_kg", 0)
            activity = d.get("activity", "sedentary")
            if all([w, h, age, gender, goal]):
                bmi = w / ((h / 100) ** 2)
                cal = calculate_goal_calories(w, h, age, gender, activity, goal)
                await save_user(uid, {"bmi": round(bmi, 2), "daily_calories": cal})
            await go_home(message, uid)
            return
        except Exception as e:
            log.error(f"Error parsing WebApp JSON from text: {e}")
    uid = str(message.from_user.id)
    try:
        await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
        resp = await generate_response(uid, text)
        await message.answer(resp)
    except Exception as e:
        log.error(f"AI error for uid={uid}: {e}", exc_info=True)
        await message.answer("Sorry, something happened. Please try again in a moment.")


@dp.callback_query(F.data == "nudge_me")
async def cb_nudge(callback: CallbackQuery):
    uid = str(callback.from_user.id)
    resp = await generate_nudge(uid)
    await callback.answer()
    await callback.message.answer(f"💪 {resp}")


@dp.callback_query(F.data.startswith("profile_"))
async def profile_cb(callback: CallbackQuery):
    uid = str(callback.from_user.id)
    action = callback.data.split("_", 1)[1]
    if action == "back":
        await go_home_cb(callback, uid)
        await ans(callback)
    elif action == "bmi":
        d = await get_user(uid)
        w = d.get("weight_kg", 0)
        h = d.get("height_cm", 0)
        if w and h:
            bmi = w / ((h / 100) ** 2)
            if bmi < 18.5:
                category = "Underweight"
            elif bmi < 25:
                category = "Normal"
            elif bmi < 30:
                category = "Overweight"
            else:
                category = "Obese"
            await callback.message.answer(f"Your BMI: {bmi:.1f} ({category})\nWeight: {w} kg, Height: {h} cm")
        else:
            await callback.message.answer("Please set your weight and height first. Tap Edit Profile.")
        await ans(callback)
    else:
        await ans(callback)


@dp.callback_query(F.data == "sched_view")
async def s_view(callback: CallbackQuery):
    uid = str(callback.from_user.id)
    ss = await get_schedules(uid)
    if ss:
        lines = [f"{i+1}. {s['time']} - {s['comment']}" for i, s in enumerate(ss)]
        text = "Your Scheduled Nudges\n\n" + "\n".join(lines)
    else:
        text = "No scheduled nudges."
    await upd_msg(callback.message, text, reply_markup=schedule_keyboard())
    await ans(callback)


@dp.callback_query(F.data == "sched_add")
async def s_add(callback: CallbackQuery):
    uid = str(callback.from_user.id)
    await upd_msg(
        callback.message,
        "Just tell me what you'd like to be reminded about and when!\n"
        "For example: \"Remind me to drink water at 14:00 daily\"\n"
        "Or enter time here in HH:MM format:"
    )
    await ans(callback)


@dp.callback_query(F.data == "sched_delete")
async def s_del(callback: CallbackQuery):
    uid = str(callback.from_user.id)
    ss = await get_schedules(uid)
    if not ss:
        await ans(callback, text="No schedules.", show_alert=True)
        return
    lines = [f"{i+1}. {s['time']} - {s['comment']}" for i, s in enumerate(ss)]
    kb = InlineKeyboardMarkup(inline_keyboard=[
        *[[InlineKeyboardButton(text=f"DEL #{i+1} {s['time']}", callback_data=f"sd_{s['id']}")] for i, s in enumerate(ss)],
        [InlineKeyboardButton(text="Back", callback_data="profile_back")],
    ])
    await upd_msg(callback.message, "Select to delete:\n" + "\n".join(lines), reply_markup=kb)
    await ans(callback)


@dp.callback_query(F.data.startswith("sd_"))
async def s_del_confirm(callback: CallbackQuery):
    sid = int(callback.data[3:])
    await delete_schedule(str(callback.from_user.id), sid)
    await upd_msg(callback.message, "Deleted!", reply_markup=schedule_keyboard())
    await ans(callback)


async def set_commands():
    await bot.set_my_commands([
        BotCommand(command="start", description="Profile"),
        BotCommand(command="today", description="Today's summary"),
        BotCommand(command="log", description="Log a meal"),
        BotCommand(command="nudge", description="Get encouragement"),
        BotCommand(command="schedule", description="Scheduled nudges"),
        BotCommand(command="help", description="How to use"),
    ])


async def main():
    await init_db()
    await set_commands()
    asyncio.create_task(send_scheduled_messages(bot))
    from batch_worker import process_pending_images
    asyncio.create_task(process_pending_images(bot))
    log.info("Bot started")
    await dp.start_polling(bot, drop_pending_updates=True)


if __name__ == "__main__":
    asyncio.run(main())
