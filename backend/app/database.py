from datetime import datetime, timezone

import aiosqlite

from app.config import DATABASE_URL


async def init_db():
    async with aiosqlite.connect(DATABASE_URL) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS charging_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                start_time TEXT NOT NULL,
                end_time TEXT,
                start_energy_kwh REAL NOT NULL,
                end_energy_kwh REAL,
                total_wh REAL DEFAULT 0,
                estimated_cost REAL DEFAULT 0,
                status TEXT NOT NULL
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS fault_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                fault_type TEXT NOT NULL,
                description TEXT,
                resolved INTEGER DEFAULT 0
            )
        """)

        await db.commit()


def current_timestamp():
    return datetime.now(timezone.utc).isoformat()


async def start_session(energy):
    async with aiosqlite.connect(DATABASE_URL) as db:
        cursor = await db.execute("""
            INSERT INTO charging_sessions
            (start_time, start_energy_kwh, status)
            VALUES (?, ?, ?)
        """, (current_timestamp(), energy, "ACTIVE"))
        await db.commit()
        return cursor.lastrowid


async def end_session(session_id, energy, tariff_per_kwh=10.0):
    async with aiosqlite.connect(DATABASE_URL) as db:
        cursor = await db.execute("""
            SELECT start_energy_kwh
            FROM charging_sessions
            WHERE id = ?
        """, (session_id,))
        row = await cursor.fetchone()

        if row is None:
            return

        start_energy = row[0]
        total_wh = max(0.0, (energy - start_energy) * 1000)
        total_kwh = total_wh / 1000
        cost = total_kwh * tariff_per_kwh

        await db.execute("""
            UPDATE charging_sessions
            SET end_time = ?,
                end_energy_kwh = ?,
                total_wh = ?,
                estimated_cost = ?,
                status = 'COMPLETED'
            WHERE id = ?
        """, (current_timestamp(), energy, total_wh, cost, session_id))
        await db.commit()


async def record_fault(fault_type, description):
    async with aiosqlite.connect(DATABASE_URL) as db:
        cursor = await db.execute("""
            INSERT INTO fault_events (timestamp, fault_type, description)
            VALUES (?, ?, ?)
        """, (current_timestamp(), fault_type, description))
        await db.commit()
        return cursor.lastrowid


async def resolve_fault(fault_id):
    async with aiosqlite.connect(DATABASE_URL) as db:
        await db.execute("""
            UPDATE fault_events SET resolved = 1 WHERE id = ?
        """, (fault_id,))
        await db.commit()


async def get_sessions():
    async with aiosqlite.connect(DATABASE_URL) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("""
            SELECT * FROM charging_sessions ORDER BY id DESC
        """)
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]


async def get_faults():
    async with aiosqlite.connect(DATABASE_URL) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("""
            SELECT * FROM fault_events ORDER BY id DESC
        """)
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]
