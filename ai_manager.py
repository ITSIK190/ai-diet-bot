import asyncio
import datetime
import json
import logging
import os

import pytz
from dotenv import load_dotenv
from openai import AsyncOpenAI, APIConnectionError, APIStatusError, APITimeoutError, RateLimitError

from local_db import (
    get_user, save_user, get_conversation_history, add_conversation,
    add_meal_log, add_activity_log, add_schedule, get_daily_calories,
    get_daily_activity_calories, get_meal_logs_today, get_activity_logs_today,
)
from bmi_calculator import calculate_goal_calories

load_dotenv()

log = logging.getLogger(__name__)

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")

# Free OpenRouter models (all support tool calling). NVIDIA Nemotron is primary
# because it is fast/reliable; Gemma 4 free is often rate-limited upstream.
MODEL = os.getenv("OPENROUTER_MODEL", "nvidia/nemotron-3.5-lightning:free")
FALLBACK_MODELS = [
    m.strip()
    for m in os.getenv(
        "OPENROUTER_FALLBACK_MODELS",
        "nvidia/nemotron-3.5-super-vl:free,"
        "nvidia/nemotron-3-ultra-550b-a55b:free,"
        "google/gemma-4-31b-it:free,"
        "google/gemma-4-26b-a4b-it:free,"
        "openrouter/free",
    ).split(",")
    if m.strip()
]

client = AsyncOpenAI(
    api_key=OPENROUTER_API_KEY,
    base_url="https://openrouter.ai/api/v1",
    timeout=40,
    max_retries=0,
)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "update_biometrics",
            "description": "Update user biometrics (weight, height, age, gender, activity level, goal weight) and recalculate BMI and daily calorie target.",
            "parameters": {
                "type": "object",
                "properties": {
                    "weight": {"type": "number", "description": "Current weight in kg"},
                    "height": {"type": "integer", "description": "Height in cm"},
                    "age": {"type": "integer", "description": "Age in years"},
                    "gender": {"type": "string", "description": "male or female"},
                    "activity": {"type": "string", "description": "Activity level: sedentary, light, moderate, active, very_active"},
                    "goal_kg": {"type": "number", "description": "Goal weight in kg"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "log_activity",
            "description": "Log a physical exercise or activity with duration and estimated calories burned.",
            "parameters": {
                "type": "object",
                "properties": {
                    "activity_description": {"type": "string", "description": "What the user did, e.g. '30 min run', 'swimming', 'walking the dog'"},
                    "duration_minutes": {"type": "integer", "description": "Duration in minutes"},
                    "estimated_calories_burned": {"type": "number", "description": "Estimated calories burned during the activity"},
                },
                "required": ["activity_description", "duration_minutes", "estimated_calories_burned"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "schedule_reminder",
            "description": "Schedule a recurring reminder/nudge for the user at a specific time.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reminder_type": {"type": "string", "description": "Type of reminder, e.g. water, meal, reflection, exercise"},
                    "time_string": {"type": "string", "description": "Time in HH:MM format (24h) Israel time"},
                    "frequency": {"type": "string", "description": "How often: daily, hourly, weekly, or once"},
                },
                "required": ["reminder_type", "time_string"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "initiate_meal_log",
            "description": "Log a food/meal entry. Use when the user describes what they ate or drank. Always estimate calories.",
            "parameters": {
                "type": "object",
                "properties": {
                    "description": {"type": "string", "description": "Description of the food/drink consumed"},
                    "explicit_calories": {"type": "number", "description": "Calorie estimate for the described food/drink. Use the user's number if provided, otherwise give your best estimate."},
                },
                "required": ["description", "explicit_calories"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_daily_summary",
            "description": "Get today's summary: calories consumed from meals, calories burned from activity, and remaining budget.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
]


def _opt_float(value):
    """Parse a tool argument as float; treat None/null/empty strings as missing."""
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value or value.lower() in ("none", "null", "n/a"):
            return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _clean_str(value):
    """Return a trimmed string, treating None/null/empty as missing."""
    if value is None:
        return None
    value = str(value).strip()
    if not value or value.lower() in ("none", "null", "n/a"):
        return None
    return value


def _build_system_prompt(user_data: dict) -> str:
    name = user_data.get("name", "Friend") or "Friend"
    diet = user_data.get("diet", "") or "unspecified"
    weight = user_data.get("weight_kg", 0) or "unknown"
    goal = user_data.get("goal_kg", 0) or "not set"
    meals = user_data.get("meals_per_day", 0) or "unknown"
    activity = user_data.get("activity", "") or "unspecified"
    gender = user_data.get("gender", "") or "unspecified"
    age = user_data.get("age", 0) or "unknown"
    height = user_data.get("height_cm", 0) or "unknown"
    bmi = user_data.get("bmi", 0)
    calories = user_data.get("daily_calories", 0)
    fasting = user_data.get("fasting", 0)
    fasting_start = user_data.get("fasting_start", "")
    fasting_end = user_data.get("fasting_stop", "")

    tz = pytz.timezone("Asia/Jerusalem")
    now = datetime.datetime.now(tz).strftime("%H:%M")

    prompt = f"You are {name}'s personal dietitian and coach. "
    prompt += f"Profile: {age} years old, {gender}, {height}cm, {weight}kg, goal {goal}kg. "
    prompt += f"Activity: {activity}. Diet: {diet}. Meals/day: {meals}. "
    if bmi:
        prompt += f"BMI: {bmi:.1f}. "
    if calories and calories > 0:
        prompt += f"Daily calorie target: {int(calories)}. "
    if fasting and fasting_start and fasting_end:
        prompt += f"Eating window: {fasting_start}-{fasting_end}. "
    prompt += f"Current time in Israel: {now}. "
    prompt += "Be conversational, warm, and motivating. Keep responses under 80 words. "
    prompt += "Use the available tools when appropriate: log food, update biometrics, log exercise, schedule reminders, or get daily summary. "
    prompt += "If the user just wants to chat, respond naturally without tools."
    return prompt


async def _call_api(messages: list, tools: list = None, max_tokens: int = 250, temperature: float = 0.7) -> dict:
    models_to_try = [MODEL] + [m for m in FALLBACK_MODELS if m != MODEL]
    last_error = None

    kwargs = {
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        # Free reasoning-capable models: disable thinking so replies stay short and fast.
        "extra_body": {"reasoning": {"enabled": False}},
    }
    if tools:
        kwargs["tools"] = tools
        kwargs["tool_choice"] = "auto"

    for model in models_to_try:
        try:
            resp = await client.chat.completions.create(model=model, **kwargs)
            message = resp.choices[0].message
            content = (message.content or "").strip()
            if not content and not message.tool_calls:
                last_error = "empty"
                log.warning(f"Model {model} returned an empty response, trying next model")
                continue
            return {
                "content": content,
                "tool_calls": message.tool_calls,
            }
        except RateLimitError:
            last_error = "rate_limit"
            log.warning(f"Model {model} rate limited, trying next model")
            await asyncio.sleep(1)
        except APITimeoutError:
            last_error = "timeout"
            log.warning(f"Model {model} timed out, trying next model")
        except APIConnectionError as e:
            last_error = "connection"
            log.warning(f"Model {model} connection error: {e}")
        except APIStatusError as e:
            log.warning(f"Model {model} API error {e.status_code}: {e}")
            if e.status_code == 429:
                last_error = "rate_limit"
                await asyncio.sleep(1)
            elif e.status_code >= 500:
                last_error = "server"
            else:
                last_error = f"api_{e.status_code}"
        except Exception as e:
            last_error = str(e)
            log.warning(f"Model {model} failed: {e}")

    friendly = {
        "rate_limit": "I'm getting a lot of requests right now. Try again in a minute.",
        "timeout": "That took too long. Try again?",
        "connection": "Having trouble connecting. Check your internet and try again.",
        "server": "The AI service is temporarily down. Try again shortly.",
        "empty": "I couldn't come up with a reply. Please try again.",
    }
    return {"content": friendly.get(last_error, "Something unexpected happened. Please try again."), "tool_calls": None}


async def _execute_tool(user_id: str, tool_name: str, arguments: dict) -> str:
    try:
        if tool_name == "update_biometrics":
            fields = {}
            weight = _opt_float(arguments.get("weight"))
            height = _opt_float(arguments.get("height"))
            age = _opt_float(arguments.get("age"))
            gender = _clean_str(arguments.get("gender"))
            activity = _clean_str(arguments.get("activity"))
            goal_kg = _opt_float(arguments.get("goal_kg"))
            if weight:
                fields["weight_kg"] = weight
            if height:
                fields["height_cm"] = int(height)
            if age:
                fields["age"] = int(age)
            if gender:
                fields["gender"] = gender.lower()
            if activity:
                fields["activity"] = activity.lower()
            if goal_kg:
                fields["goal_kg"] = goal_kg
            if fields:
                await save_user(user_id, fields)
            d = await get_user(user_id)
            w = d.get("weight_kg", 0)
            h = d.get("height_cm", 0)
            age = d.get("age", 0)
            gender = d.get("gender", "")
            goal = d.get("goal_kg", 0)
            act = d.get("activity", "sedentary")
            if all([w, h, age, gender, goal]):
                bmi = w / ((h / 100) ** 2)
                cal = calculate_goal_calories(w, h, age, gender, act, goal)
                await save_user(user_id, {"bmi": round(bmi, 2), "daily_calories": cal})
                d = await get_user(user_id)
            parts = []
            if d.get("weight_kg"): parts.append(f"Weight: {d['weight_kg']}kg")
            if d.get("height_cm"): parts.append(f"Height: {d['height_cm']}cm")
            if d.get("age"): parts.append(f"Age: {d['age']}")
            if d.get("gender"): parts.append(f"Gender: {d['gender']}")
            if d.get("activity"): parts.append(f"Activity: {d['activity']}")
            if d.get("goal_kg"): parts.append(f"Goal: {d['goal_kg']}kg")
            if d.get("bmi"): parts.append(f"BMI: {d['bmi']:.1f}")
            if d.get("daily_calories"): parts.append(f"Daily target: {int(d['daily_calories'])} kcal")
            return "Profile updated. " + " | ".join(parts) if parts else "Profile updated."

        elif tool_name == "log_activity":
            desc = _clean_str(arguments.get("activity_description")) or "activity"
            duration = int(_opt_float(arguments.get("duration_minutes")) or 0)
            calories_burned = _opt_float(arguments.get("estimated_calories_burned")) or 0.0
            await add_activity_log(user_id, desc, duration, calories_burned)
            activities = await get_activity_logs_today(user_id)
            total_burned = sum(a["estimated_calories_burned"] for a in activities)
            return f"Logged: {desc} ({duration} min, ~{int(calories_burned)} kcal). Total burned today: ~{int(total_burned)} kcal."

        elif tool_name == "schedule_reminder":
            reminder_type = _clean_str(arguments.get("reminder_type")) or "reminder"
            time_str = _clean_str(arguments.get("time_string")) or "12:00"
            comment = f"{reminder_type} reminder"
            await add_schedule(user_id, time_str, comment)
            return f"Reminder set: {comment} at {time_str}."

        elif tool_name == "initiate_meal_log":
            desc = _clean_str(arguments.get("description")) or "food"
            explicit_cals = _opt_float(arguments.get("explicit_calories"))
            if explicit_cals is not None:
                cals = explicit_cals
                await add_meal_log(user_id, desc, calories=cals)
            else:
                cals = 0.0
                await add_meal_log(user_id, desc, calories=0)
            total_today = await get_daily_calories(user_id)
            target = (await get_user(user_id)).get("daily_calories", 0)
            parts = [f"Logged: {desc}"]
            if cals > 0:
                parts.append(f"({int(cals)} kcal)")
            parts.append(f"Total today: {int(total_today)} kcal")
            if target > 0:
                remaining = int(target - total_today)
                parts.append(f"| {remaining} remaining")
            return ". ".join(parts)

        elif tool_name == "get_daily_summary":
            target_cal = (await get_user(user_id)).get("daily_calories", 0)
            meals = await get_meal_logs_today(user_id)
            activities = await get_activity_logs_today(user_id)
            consumed = sum(m["calories"] for m in meals)
            burned = sum(a["estimated_calories_burned"] for a in activities)
            net = consumed - burned
            lines = [f"Today's summary:"]
            if meals:
                for m in meals:
                    lines.append(f"  Meal: {m['description']} ({int(m['calories'])} kcal)")
            else:
                lines.append("  No meals logged yet.")
            if activities:
                for a in activities:
                    lines.append(f"  Activity: {a['activity_description']} ({a['duration_minutes']} min, ~{int(a['estimated_calories_burned'])} kcal)")
            else:
                lines.append("  No activities logged.")
            lines.append(f"Consumed: {int(consumed)} kcal | Burned: {int(burned)} kcal | Net: {int(net)} kcal")
            if target_cal > 0:
                remaining = int(target_cal - net)
                lines.append(f"Target: {int(target_cal)} kcal | Remaining: {remaining} kcal")
            return "\n".join(lines)

        else:
            return f"Unknown tool: {tool_name}"

    except Exception as e:
        log.error(f"Tool execution error ({tool_name}): {e}", exc_info=True)
        return f"Error running {tool_name}: {str(e)}"


async def generate_response(user_id: str, user_message: str) -> str:
    user_data = await get_user(user_id) or {}
    system_prompt = _build_system_prompt(user_data)

    await add_conversation(user_id, "user", user_message)
    history = await get_conversation_history(user_id, limit=40)

    messages = [{"role": "system", "content": system_prompt}]
    for entry in history:
        role = entry["role"]
        content = entry["content"]
        if role == "tool":
            continue
        if content:
            messages.append({"role": role, "content": content})

    result = await _call_api(messages, tools=TOOLS, max_tokens=250, temperature=0.7)

    max_tool_rounds = 2
    tool_rounds = 0

    while result.get("tool_calls") and tool_rounds < max_tool_rounds:
        tool_rounds += 1
        assistant_msg = {"role": "assistant", "content": result["content"]}
        tc_list = []
        for tc in result["tool_calls"]:
            tc_list.append({
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                },
            })
        assistant_msg["tool_calls"] = tc_list
        messages.append(assistant_msg)

        for tc in result["tool_calls"]:
            tool_name = tc.function.name
            try:
                arguments = json.loads(tc.function.arguments)
            except json.JSONDecodeError:
                arguments = {}
            tool_result = await _execute_tool(user_id, tool_name, arguments)
            await add_conversation(user_id, "assistant", f"[Tool: {tool_name}] {tool_result}")
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": tool_result,
            })

        result = await _call_api(messages, tools=TOOLS, max_tokens=250, temperature=0.7)

    final_text = (result.get("content") or "").strip() or "I'm not sure how to respond to that. Could you rephrase?"
    await add_conversation(user_id, "assistant", final_text)
    return final_text


async def generate_nudge(user_id: str) -> str:
    user_data = await get_user(user_id) or {}
    system_prompt = _build_system_prompt(user_data)
    system_prompt += " Give a short personalized encouragement (2-3 sentences). "
    system_prompt += "Be warm and specific to the user's situation. No questions, just motivation."

    consumed = await get_daily_calories(user_id)
    burned = await get_daily_activity_calories(user_id)
    target = user_data.get("daily_calories", 0)
    name = user_data.get("name", "Friend")

    stats_line = ""
    if target > 0:
        net = consumed - burned
        remaining = int(target - net)
        stats_line = f" Today: {int(consumed)} kcal eaten, {int(burned)} kcal burned, {remaining} remaining of {int(target)} target."

    messages = [
        {"role": "system", "content": system_prompt + stats_line},
        {"role": "user", "content": "Give me a quick encouragement boost!"},
    ]

    result = await _call_api(messages, max_tokens=150, temperature=0.8)
    return (result.get("content") or "").strip() or f"Keep going, {name}! You're doing great!"
