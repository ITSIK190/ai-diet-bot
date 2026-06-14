import asyncio
import base64
import json
import logging
import os

from openai import AsyncOpenAI, APIConnectionError, APIStatusError, APITimeoutError, RateLimitError

log = logging.getLogger(__name__)

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
VISION_MODEL = "google/gemini-2.0-flash-lite-001"

client = AsyncOpenAI(
    api_key=OPENROUTER_API_KEY,
    base_url="https://openrouter.ai/api/v1",
    timeout=120,
    max_retries=0,
)

VISION_PROMPT = (
    "You are a food analysis expert. Analyze this meal photo and return ONLY a valid JSON object "
    "with this exact structure (no markdown, no code fences, no extra text):\n"
    "{\n"
    "  \"food_items\": [{\"name\": \"item name\", \"estimated_grams\": number, \"calories\": number, \"protein_g\": number, \"carbs_g\": number, \"fat_g\": number}],\n"
    "  \"total_calories\": number,\n"
    "  \"total_protein_g\": number,\n"
    "  \"total_carbs_g\": number,\n"
    "  \"total_fat_g\": number,\n"
    "  \"meal_description\": \"brief description of the meal\"\n"
    "}\n"
    "Estimate portion sizes and nutritional values as accurately as possible. "
    "If the image is not food, return: {\"food_items\": [], \"total_calories\": 0, \"error\": \"not food\"}"
)


async def _analyze_image(filepath: str) -> dict:
    if not os.path.exists(filepath):
        return {"error": "file not found", "food_items": [], "total_calories": 0}

    with open(filepath, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("utf-8")

    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": VISION_PROMPT},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
            ],
        }
    ]

    for attempt in range(3):
        try:
            resp = await client.chat.completions.create(
                model=VISION_MODEL,
                messages=messages,
                max_tokens=1000,
                temperature=0.3,
            )
            raw = resp.choices[0].message.content or ""
            raw = raw.strip()
            if raw.startswith("```"):
                lines = raw.split("\n")
                raw = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
            return json.loads(raw)
        except json.JSONDecodeError as e:
            log.warning(f"Vision JSON parse error (attempt {attempt+1}): {e}, raw: {raw[:200]}")
            if attempt == 2:
                return {"error": f"parse error: {e}", "food_items": [], "total_calories": 0}
        except RateLimitError:
            await asyncio.sleep(5 * (attempt + 1))
        except APITimeoutError:
            await asyncio.sleep(3)
        except APIConnectionError:
            await asyncio.sleep(3)
        except APIStatusError as e:
            if e.status_code == 429:
                await asyncio.sleep(5 * (attempt + 1))
            else:
                return {"error": f"api error {e.status_code}", "food_items": [], "total_calories": 0}
        except Exception as e:
            log.error(f"Vision API error: {e}", exc_info=True)
            return {"error": str(e), "food_items": [], "total_calories": 0}

    return {"error": "max retries", "food_items": [], "total_calories": 0}


async def process_pending_images(bot):
    from local_db import (
        get_pending_images, update_pending_image, add_meal_log,
        get_daily_calories, get_user,
    )

    log.info("Batch worker started")

    while True:
        try:
            pending = await get_pending_images()
            for img in pending:
                img_id = img["id"]
                user_id = img["user_id"]
                filepath = img["file_path"]

                log.info(f"Processing image {img_id} for user {user_id}: {filepath}")
                await update_pending_image(img_id, "processing")

                result = await _analyze_image(filepath)

                if "error" in result and result.get("error") != "not food":
                    log.error(f"Vision error for image {img_id}: {result['error']}")
                    await update_pending_image(img_id, "error", json.dumps(result))
                    try:
                        await bot.send_message(user_id, f"❌ Couldn't analyze the photo: {result['error']}. Try again?")
                    except Exception:
                        log.error(f"Failed to notify user {user_id} of vision error")
                    continue

                if result.get("error") == "not food" or not result.get("food_items"):
                    await update_pending_image(img_id, "done", json.dumps(result))
                    try:
                        await bot.send_message(user_id, "I couldn't identify any food in that photo. Try a clearer shot of your meal?")
                    except Exception:
                        log.error(f"Failed to notify user {user_id} of no-food result")
                    continue

                total_cal = result.get("total_calories", 0)
                total_protein = result.get("total_protein_g", 0)
                total_carbs = result.get("total_carbs_g", 0)
                total_fat = result.get("total_fat_g", 0)
                description = result.get("meal_description", "meal from photo")

                await add_meal_log(
                    user_id, description,
                    calories=total_cal,
                    protein=total_protein,
                    carbs=total_carbs,
                    fat=total_fat,
                    source="photo",
                )

                await update_pending_image(img_id, "done", json.dumps(result))

                daily_total = await get_daily_calories(user_id)
                user_data = await get_user(user_id)
                target = user_data.get("daily_calories", 0)

                items_lines = []
                for item in result.get("food_items", []):
                    name = item.get("name", "unknown")
                    cals = int(item.get("calories", 0))
                    items_lines.append(f"  • {name} (~{cals} kcal)")

                msg = f"🍽 Meal analyzed!\n\n"
                msg += f"What's on the plate:\n" + "\n".join(items_lines) + "\n\n"
                msg += f"📊 Totals: {int(total_cal)} kcal"
                if total_protein:
                    msg += f" | P:{int(total_protein)}g C:{int(total_carbs)}g F:{int(total_fat)}g"
                msg += f"\n\n📈 Today: {int(daily_total)} kcal consumed"
                if target > 0:
                    remaining = int(target - daily_total)
                    msg += f" | {remaining} remaining of {int(target)} target"

                try:
                    await bot.send_message(user_id, msg)
                except Exception:
                    log.error(f"Failed to send analysis to user {user_id}")

                log.info(f"Image {img_id} processed: {int(total_cal)} kcal")

        except Exception as e:
            log.error(f"Batch worker error: {e}", exc_info=True)

        await asyncio.sleep(30)
