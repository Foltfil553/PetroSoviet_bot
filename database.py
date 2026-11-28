"""Слой хранения на SQLite через aiosqlite."""
from __future__ import annotations
from datetime import datetime, timezone
import json

import aiosqlite

from config import DB_PATH


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def init_db() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript("""
            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT,
                name TEXT NOT NULL,
                age TEXT,
                city TEXT NOT NULL,
                links TEXT,
                description TEXT,
                photo_file_id TEXT,
                photo_link TEXT,
                photo_size INTEGER,
                photo_mime TEXT,
                photo_files_json TEXT,
                photographer_msg_id INTEGER,
                photographer_anketa_msg_id INTEGER,
                photographer_msg_ids_json TEXT,
                moderators_msg_id INTEGER,
                status TEXT NOT NULL DEFAULT 'pending_photographer',
                reject_reason TEXT,
                final_result TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS votes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                application_id INTEGER NOT NULL,
                moderator_id INTEGER NOT NULL,
                moderator_name TEXT NOT NULL,
                vote TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(application_id, moderator_id)
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
        """)
        await db.commit()

        cur = await db.execute("PRAGMA table_info(applications)")
        cols = {row[1] for row in await cur.fetchall()}
        _migrations = [
            ("photographer_anketa_msg_id", "INTEGER"),
            ("photo_size", "INTEGER"),
            ("photo_mime", "TEXT"),
            ("photo_files_json", "TEXT"),
            ("photographer_msg_ids_json", "TEXT"),
        ]
        changed = False
        for name, typ in _migrations:
            if name not in cols:
                await db.execute(
                    f"ALTER TABLE applications ADD COLUMN {name} {typ}"
                )
                changed = True
        if changed:
            await db.commit()


async def get_setting(key: str, default: str | None = None) -> str | None:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT value FROM settings WHERE key = ?", (key,))
        row = await cur.fetchone()
        return row[0] if row else default


async def set_setting(key: str, value: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        await db.commit()


async def is_accepting_applications() -> bool:
    val = await get_setting("accepting_applications", "true")
    return val == "true"


async def set_accepting_applications(accepting: bool) -> None:
    await set_setting("accepting_applications", "true" if accepting else "false")


async def create_application(data: dict) -> int:
    files = data.get("photo_files") or []
    photo_files_json = json.dumps(files, ensure_ascii=False) if files else None

    first = files[0] if files else {}
    photo_file_id = first.get("file_id") if first else data.get("photo_file_id")
    photo_size = first.get("size") if first else data.get("photo_size")
    photo_mime = first.get("mime") if first else data.get("photo_mime")

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """INSERT INTO applications
               (user_id, username, name, age, city, links, description,
                photo_file_id, photo_link, photo_size, photo_mime,
                photo_files_json,
                status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                       'pending_photographer', ?, ?)""",
            (
                data["user_id"], data.get("username", ""),
                data.get("name") or "",
                data.get("age") or "",
                data.get("city") or "",
                data.get("links") or "",
                data.get("description") or "",
                photo_file_id, data.get("photo_link"),
                photo_size, photo_mime,
                photo_files_json,
                _now(), _now(),
            ),
        )
        await db.commit()
        return int(cur.lastrowid)


async def get_application(app_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM applications WHERE id = ?", (app_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_active_application(
    user_id: int, active_statuses: tuple[str, ...],
) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        ph = ",".join("?" * len(active_statuses))
        cur = await db.execute(
            f"SELECT * FROM applications WHERE user_id = ? AND status IN ({ph}) "
            f"ORDER BY id DESC LIMIT 1",
            (user_id, *active_statuses),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def update_status(
    app_id: int, status: str, *,
    reason: str | None = None, final_result: str | None = None,
) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        fields = ["status = ?", "updated_at = ?"]
        params: list = [status, _now()]
        if reason is not None:
            fields.append("reject_reason = ?")
            params.append(reason)
        if final_result is not None:
            fields.append("final_result = ?")
            params.append(final_result)
        params.append(app_id)
        await db.execute(
            f"UPDATE applications SET {', '.join(fields)} WHERE id = ?", params,
        )
        await db.commit()


async def claim_application_status(
    app_id: int, from_status: str, to_status: str,
    reason: str | None = None,
) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        fields = ["status = ?", "updated_at = ?"]
        params: list = [to_status, _now()]
        if reason is not None:
            fields.append("reject_reason = ?")
            params.append(reason)
        params.extend([app_id, from_status])
        cur = await db.execute(
            f"UPDATE applications SET {', '.join(fields)} "
            f"WHERE id = ? AND status = ?",
            params,
        )
        await db.commit()
        return cur.rowcount > 0


async def cancel_application_atomic(
    app_id: int, allowed: tuple[str, ...],
) -> str | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT status FROM applications WHERE id = ?", (app_id,),
        )
        row = await cur.fetchone()
        if not row or row["status"] not in allowed:
            return None
        old_status = row["status"]
        cur = await db.execute(
            "UPDATE applications SET status = 'cancelled', updated_at = ? "
            "WHERE id = ? AND status = ?",
            (_now(), app_id, old_status),
        )
        await db.commit()
        return old_status if cur.rowcount > 0 else None


async def set_photographer_msg_id(app_id: int, msg_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE applications SET photographer_msg_id = ?, updated_at = ? "
            "WHERE id = ?",
            (msg_id, _now(), app_id),
        )
        await db.commit()


async def set_photographer_anketa_msg_id(app_id: int, msg_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE applications SET photographer_anketa_msg_id = ?, "
            "updated_at = ? WHERE id = ?",
            (msg_id, _now(), app_id),
        )
        await db.commit()


async def set_photographer_msg_ids(app_id: int, ids: list[int]) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE applications SET photographer_msg_ids_json = ?, "
            "updated_at = ? WHERE id = ?",
            (json.dumps(ids), _now(), app_id),
        )
        await db.commit()


async def set_moderators_msg_id(app_id: int, msg_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE applications SET moderators_msg_id = ?, updated_at = ? "
            "WHERE id = ?",
            (msg_id, _now(), app_id),
        )
        await db.commit()


async def upsert_vote(
    app_id: int, mod_id: int, mod_name: str, vote: str,
) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO votes
               (application_id, moderator_id, moderator_name, vote, created_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(application_id, moderator_id) DO UPDATE SET
                   vote = excluded.vote,
                   moderator_name = excluded.moderator_name,
                   created_at = excluded.created_at""",
            (app_id, mod_id, mod_name, vote, _now()),
        )
        await db.commit()


async def get_votes(app_id: int) -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM votes WHERE application_id = ? ORDER BY id", (app_id,),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_stats() -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT status, COUNT(*) FROM applications GROUP BY status"
        )
        stats = {row[0]: row[1] for row in await cur.fetchall()}
        cur = await db.execute("SELECT COUNT(*) FROM votes")
        stats["votes_total"] = (await cur.fetchone())[0]
        return stats


async def list_by_status(status: str) -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM applications WHERE status = ? ORDER BY id DESC",
            (status,),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_all_user_ids() -> list[int]:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT DISTINCT user_id FROM applications")
        return [r[0] for r in await cur.fetchall()]


async def get_all_applications() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM applications ORDER BY id")
        return [dict(r) for r in await cur.fetchall()]


async def get_all_votes() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM votes ORDER BY application_id, moderator_id"
        )
        return [dict(r) for r in await cur.fetchall()]


async def reset_all_data() -> tuple[int, int]:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM applications")
        apps_count = (await cur.fetchone())[0]
        cur = await db.execute("SELECT COUNT(*) FROM votes")
        votes_count = (await cur.fetchone())[0]
        await db.execute("DELETE FROM votes")
        await db.execute("DELETE FROM applications")
        await db.execute(
            "DELETE FROM sqlite_sequence WHERE name IN ('applications', 'votes')"
        )
        await db.execute(
            "INSERT INTO settings (key, value) VALUES ('accepting_applications', 'true') "
            "ON CONFLICT(key) DO UPDATE SET value = 'true'"
        )
        await db.commit()
        return apps_count, votes_count