import os
import aiosqlite
from datetime import datetime, date

DB_PATH = os.path.join(os.path.dirname(__file__), "diet_bot.db")


async def get_db():
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row
    return db


async def init_db():
    db = await get_db()
    await db.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            name TEXT DEFAULT '',
            age INTEGER DEFAULT 0,
            gender TEXT DEFAULT '',
            height_cm INTEGER DEFAULT 0,
            weight_kg REAL DEFAULT 0,
            goal_kg REAL DEFAULT 0,
            activity TEXT DEFAULT 'sedentary',
            diet TEXT DEFAULT '',
            meals_per_day INTEGER DEFAULT 0,
            fasting INTEGER DEFAULT 0,
            fasting_start TEXT DEFAULT '',
            fasting_stop TEXT DEFAULT '',
            bmi REAL DEFAULT 0,
            daily_calories REAL DEFAULT 0
        )
    """)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS schedules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            time TEXT NOT NULL,
            comment TEXT DEFAULT ''
        )
    """)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS meal_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            date TEXT NOT NULL,
            description TEXT DEFAULT '',
            calories REAL DEFAULT 0,
            protein REAL DEFAULT 0,
            carbs REAL DEFAULT 0,
            fat REAL DEFAULT 0,
            source TEXT DEFAULT 'text',
            created_at TEXT DEFAULT ''
        )
    """)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS activity_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            date TEXT NOT NULL,
            activity_description TEXT DEFAULT '',
            duration_minutes INTEGER DEFAULT 0,
            estimated_calories_burned REAL DEFAULT 0,
            created_at TEXT DEFAULT ''
        )
    """)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS pending_images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            file_path TEXT NOT NULL,
            status TEXT DEFAULT 'pending',
            result_json TEXT DEFAULT '',
            created_at TEXT DEFAULT '',
            processed_at TEXT DEFAULT ''
        )
    """)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS conversation_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT DEFAULT '',
            created_at TEXT DEFAULT ''
        )
    """)
    await db.commit()
    await db.close()


async def get_user(user_id: str) -> dict:
    db = await get_db()
    async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as cursor:
        row = await cursor.fetchone()
    await db.close()
    return dict(row) if row else {}


async def save_user(user_id: str, data: dict):
    db = await get_db()
    keys = list(data.keys())
    values = list(data.values())
    placeholders = ", ".join("?" for _ in keys)
    set_clause = ", ".join(f"{k} = excluded.{k}" for k in keys)
    await db.execute(
        f"INSERT INTO users (user_id, {', '.join(keys)}) VALUES (?, {placeholders}) "
        f"ON CONFLICT(user_id) DO UPDATE SET {set_clause}",
        [user_id] + values,
    )
    await db.commit()
    await db.close()


async def get_users_with_schedules() -> list:
    db = await get_db()
    async with db.execute(
        "SELECT DISTINCT u.* FROM users u INNER JOIN schedules s ON u.user_id = s.user_id"
    ) as cursor:
        rows = await cursor.fetchall()
    await db.close()
    return [dict(r) for r in rows]


async def get_schedules(user_id: str) -> list:
    db = await get_db()
    async with db.execute("SELECT * FROM schedules WHERE user_id = ?", (user_id,)) as cursor:
        rows = await cursor.fetchall()
    await db.close()
    return [dict(r) for r in rows]


async def add_schedule(user_id: str, time: str, comment: str):
    db = await get_db()
    await db.execute("INSERT INTO schedules (user_id, time, comment) VALUES (?, ?, ?)", (user_id, time, comment))
    await db.commit()
    await db.close()


async def delete_schedule(user_id: str, schedule_id: int):
    db = await get_db()
    await db.execute("DELETE FROM schedules WHERE user_id = ? AND id = ?", (user_id, schedule_id))
    await db.commit()
    await db.close()


async def update_schedule(user_id: str, schedule_id: int, time: str, comment: str):
    db = await get_db()
    await db.execute("UPDATE schedules SET time = ?, comment = ? WHERE user_id = ? AND id = ?", (time, comment, user_id, schedule_id))
    await db.commit()
    await db.close()


async def add_meal_log(user_id: str, description: str, calories: float = 0,
                       protein: float = 0, carbs: float = 0, fat: float = 0,
                       source: str = 'text'):
    db = await get_db()
    now = datetime.now().isoformat()
    today = date.today().isoformat()
    await db.execute(
        "INSERT INTO meal_logs (user_id, date, description, calories, protein, carbs, fat, source, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (user_id, today, description, calories, protein, carbs, fat, source, now),
    )
    await db.commit()
    await db.close()


async def get_meal_logs_today(user_id: str) -> list:
    db = await get_db()
    today = date.today().isoformat()
    async with db.execute(
        "SELECT * FROM meal_logs WHERE user_id = ? AND date = ? ORDER BY created_at",
        (user_id, today),
    ) as cursor:
        rows = await cursor.fetchall()
    await db.close()
    return [dict(r) for r in rows]


async def get_daily_calories(user_id: str) -> float:
    db = await get_db()
    today = date.today().isoformat()
    async with db.execute(
        "SELECT COALESCE(SUM(calories), 0) as total FROM meal_logs WHERE user_id = ? AND date = ?",
        (user_id, today),
    ) as cursor:
        row = await cursor.fetchone()
    await db.close()
    return float(row["total"]) if row else 0.0


async def add_activity_log(user_id: str, activity_description: str,
                           duration_minutes: int, estimated_calories_burned: float):
    db = await get_db()
    now = datetime.now().isoformat()
    today = date.today().isoformat()
    await db.execute(
        "INSERT INTO activity_logs (user_id, date, activity_description, duration_minutes, estimated_calories_burned, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, today, activity_description, duration_minutes, estimated_calories_burned, now),
    )
    await db.commit()
    await db.close()


async def get_activity_logs_today(user_id: str) -> list:
    db = await get_db()
    today = date.today().isoformat()
    async with db.execute(
        "SELECT * FROM activity_logs WHERE user_id = ? AND date = ? ORDER BY created_at",
        (user_id, today),
    ) as cursor:
        rows = await cursor.fetchall()
    await db.close()
    return [dict(r) for r in rows]


async def get_daily_activity_calories(user_id: str) -> float:
    db = await get_db()
    today = date.today().isoformat()
    async with db.execute(
        "SELECT COALESCE(SUM(estimated_calories_burned), 0) as total FROM activity_logs WHERE user_id = ? AND date = ?",
        (user_id, today),
    ) as cursor:
        row = await cursor.fetchone()
    await db.close()
    return float(row["total"]) if row else 0.0


async def add_pending_image(user_id: str, file_path: str) -> int:
    db = await get_db()
    now = datetime.now().isoformat()
    cursor = await db.execute(
        "INSERT INTO pending_images (user_id, file_path, status, created_at) VALUES (?, ?, 'pending', ?)",
        (user_id, file_path, now),
    )
    await db.commit()
    row_id = cursor.lastrowid
    await db.close()
    return row_id


async def get_pending_images() -> list:
    db = await get_db()
    async with db.execute(
        "SELECT * FROM pending_images WHERE status = 'pending' ORDER BY created_at"
    ) as cursor:
        rows = await cursor.fetchall()
    await db.close()
    return [dict(r) for r in rows]


async def update_pending_image(image_id: int, status: str, result_json: str = ""):
    db = await get_db()
    now = datetime.now().isoformat()
    await db.execute(
        "UPDATE pending_images SET status = ?, result_json = ?, processed_at = ? WHERE id = ?",
        (status, result_json, now, image_id),
    )
    await db.commit()
    await db.close()


async def add_conversation(user_id: str, role: str, content: str):
    db = await get_db()
    now = datetime.now().isoformat()
    await db.execute(
        "INSERT INTO conversation_history (user_id, role, content, created_at) VALUES (?, ?, ?, ?)",
        (user_id, role, content, now),
    )
    await db.commit()
    await db.close()


async def get_conversation_history(user_id: str, limit: int = 40) -> list:
    db = await get_db()
    async with db.execute(
        "SELECT role, content FROM conversation_history WHERE user_id = ? ORDER BY id DESC LIMIT ?",
        (user_id, limit),
    ) as cursor:
        rows = await cursor.fetchall()
    await db.close()
    rows = [dict(r) for r in rows]
    rows.reverse()
    return rows
