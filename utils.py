"""Утилиты: форматирование, безопасная отправка, логирование."""
from __future__ import annotations

import html
import json
import logging
from urllib.parse import urlparse

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest

import database as db
from config import (
    ADMIN_LOG_CHAT_ID, ALLOWED_LINK_DOMAINS,
    MODERATORS_CHAT_ID, NOTIFY_RESULTS,
    ORGANIZERS_CHAT_ID, PHOTOGRAPHER_CHAT_ID,
)
import keyboards as kb
import texts

logger = logging.getLogger(__name__)


# ─────────────── базовые хелперы ───────────────

def esc(s) -> str:
    return html.escape(str(s or ""))


def split_text(text: str, max_len: int = 4000) -> list[str]:
    parts = []
    while len(text) > max_len:
        cut = text.rfind("\n", 0, max_len)
        if cut == -1:
            cut = max_len
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    if text:
        parts.append(text)
    return parts


def format_exception(e: BaseException | None) -> str:
    """Тип исключения + код + человекочитаемая причина."""
    if e is None:
        return "unknown"

    type_name = type(e).__name__
    tags: list[str] = []

    try:
        from aiogram.exceptions import (
            TelegramAPIError, TelegramBadRequest, TelegramConflictError,
            TelegramForbiddenError, TelegramNetworkError,
            TelegramRetryAfter, TelegramServerError, TelegramUnauthorizedError,
        )

        if isinstance(e, TelegramRetryAfter):
            tags.append(f"429 retry_after={e.retry_after}s")
        elif isinstance(e, TelegramForbiddenError):
            tags.append("403 forbidden")
        elif isinstance(e, TelegramUnauthorizedError):
            tags.append("401 unauthorized")
        elif isinstance(e, TelegramConflictError):
            tags.append("409 conflict")
        elif isinstance(e, TelegramServerError):
            tags.append("500 server")
        elif isinstance(e, TelegramBadRequest):
            code = getattr(e, "code", None) or 400
            tags.append(f"{code} bad_request")
        elif isinstance(e, TelegramAPIError):
            code = getattr(e, "code", None)
            tags.append(str(code) if code else "api")
        elif isinstance(e, TelegramNetworkError):
            tags.append("network")
    except ImportError:
        pass

    msg = getattr(e, "message", None) or str(e)
    tag_str = f" [{' '.join(tags)}]" if tags else ""
    return f"{type_name}{tag_str}: {msg}" if msg else f"{type_name}{tag_str}"


def _human_size(n: int | None) -> str:
    if not n:
        return ""
    n = int(n)
    if n < 1024:
        return f"{n} Б"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} КБ"
    return f"{n / (1024 * 1024):.1f} МБ"


def _user_tag(app: dict) -> str:
    name = esc(app.get("name") or "участник")
    uid = app["user_id"]
    return f'<a href="tg://user?id={uid}">{name}</a> [{uid}]'


def get_photo_files(app: dict) -> list[dict]:
    """Список файлов заявки. Фоллбэк — одиночный photo_file_id."""
    raw = app.get("photo_files_json")
    if raw:
        try:
            files = json.loads(raw)
            if isinstance(files, list):
                return files
        except Exception:
            pass
    if app.get("photo_file_id"):
        return [{
            "file_id": app["photo_file_id"],
            "size": app.get("photo_size") or 0,
            "mime": app.get("photo_mime") or "",
            "name": "",
        }]
    return []


async def log_event(
    bot: Bot, text: str, exc: BaseException | None = None,
) -> None:
    if exc is not None:
        text = f"{text}\n<code>{esc(format_exception(exc))}</code>"
    try:
        await bot.send_message(ADMIN_LOG_CHAT_ID, text)
    except Exception as e:
        logger.error(
            f"Не удалось отправить событие в чат логов: "
            f"{format_exception(e)} | исходное: {text}"
        )


def is_allowed_link(url: str, allowed: list[str] | None = None) -> bool:
    allowed = ALLOWED_LINK_DOMAINS if allowed is None else allowed
    if not allowed:
        return False
    try:
        p = urlparse(url.strip())
        if p.scheme not in ("http", "https"):
            return False
        host = (p.hostname or "").lower()
        return any(host == d or host.endswith("." + d) for d in allowed)
    except Exception:
        return False


# ─────────────── форматирование ───────────────

def _build_photographer_caption(app: dict) -> str:
    files = get_photo_files(app)
    lines = [f"<b>Заявка #{app['id']}</b>  |  👤 {_user_tag(app)}"]

    if files:
        if len(files) == 1:
            parts = []
            mime = (files[0].get("mime") or "").strip()
            if mime:
                parts.append(mime.split("/")[-1].upper())
            size = _human_size(files[0].get("size"))
            if size:
                parts.append(size)
            lines.append("📷 " + (", ".join(parts) if parts else "файл приложен"))
        else:
            total = sum(f.get("size") or 0 for f in files)
            lines.append(
                f"📷 Файлов: {len(files)} (всего {_human_size(total)})"
            )
    elif app.get("photo_link"):
        link = app["photo_link"]
        host = (urlparse(link).hostname or "").lower()
        lines.append(
            f'🔗 <a href="{esc(link)}">Ссылка на фото</a>'
            + (f" ({esc(host)})" if host else "")
        )
    else:
        lines.append("📷 без фото")
    return "\n".join(lines)


def format_application(app: dict) -> str:
    lines = [f"<b>Заявка #{app['id']}</b>", ""]
    if app.get("name"):
        lines.append(f"👤 Имя: {esc(app['name'])}")
    if app.get("age"):
        lines.append(f"🎂 Возраст: {esc(app['age'])}")
    if app.get("city"):
        lines.append(f"🏙 Город: {esc(app['city'])}")
    lines.append(f"🆔 User ID: <code>{app['user_id']}</code>")
    if app.get("links"):
        lines.append(f"🔗 Ссылки: {esc(app['links'])}")
    if app.get("description"):
        lines.append("")
        lines.append(f"📝 {esc(app['description'])}")

    files = get_photo_files(app)
    if files:
        lines.append("")
        if len(files) == 1:
            parts = []
            mime = (files[0].get("mime") or "").strip()
            if mime:
                parts.append(mime.split("/")[-1].upper())
            size = _human_size(files[0].get("size"))
            if size:
                parts.append(size)
            lines.append("📷 Фото: " + (", ".join(parts) if parts else "файл приложен"))
        else:
            total = sum(f.get("size") or 0 for f in files)
            lines.append(f"📷 Файлов: {len(files)} (всего {_human_size(total)})")
    elif app.get("photo_link"):
        lines.append("")
        lines.append(f"📷 Ссылка на фото: {esc(app['photo_link'])}")
    return "\n".join(lines)


def _format_application_short(app: dict, max_desc: int = 500) -> str:
    lines = [f"<b>Заявка #{app['id']}</b>", ""]

    header = []
    if app.get("name"):
        header.append(esc(app["name"]))
    header.append(f"🆔 <code>{app['user_id']}</code>")
    lines.append("👤 " + "  ".join(header))

    if app.get("age"):
        lines.append(f"🎂 {esc(app['age'])}")
    if app.get("city"):
        lines.append(f"🏙 {esc(app['city'])}")
    if app.get("links"):
        links = esc(app["links"])
        if len(links) > 200:
            links = links[:197] + "…"
        lines.append(f"🔗 {links}")
    if app.get("description"):
        desc = app["description"]
        if max_desc and len(desc) > max_desc:
            desc = desc[:max_desc] + "…"
        elif max_desc == 0:
            desc = ""
        if desc:
            lines.append("")
            lines.append(f"📝 {esc(desc)}")

    files = get_photo_files(app)
    if files:
        lines.append("")
        if len(files) == 1:
            parts = []
            mime = (files[0].get("mime") or "").strip()
            if mime:
                parts.append(mime.split("/")[-1].upper())
            size = _human_size(files[0].get("size"))
            if size:
                parts.append(size)
            lines.append("📷 " + (", ".join(parts) if parts else "файл приложен"))
        else:
            total = sum(f.get("size") or 0 for f in files)
            lines.append(f"📷 Файлов: {len(files)} (всего {_human_size(total)})")
    elif app.get("photo_link"):
        lines.append("")
        lines.append(f'📷 <a href="{esc(app["photo_link"])}">Ссылка на фото</a>')
    return "\n".join(lines)


def format_application_from_dict(d: dict) -> str:
    lines = []
    if d.get("name"):
        lines.append(f"👤 Имя: {esc(d.get('name'))}")
    if d.get("age"):
        lines.append(f"🎂 Возраст: {esc(d.get('age'))}")
    if d.get("city"):
        lines.append(f"🏙 Город: {esc(d.get('city'))}")
    if d.get("links"):
        lines.append(f"🔗 Ссылки: {esc(d.get('links'))}")
    if d.get("description"):
        lines.append("")
        lines.append(f"📝 {esc(d.get('description'))}")

    files = d.get("photo_files") or []
    if files:
        lines.append("")
        if len(files) == 1:
            parts = []
            mime = (files[0].get("mime") or "").strip()
            if mime:
                parts.append(mime.split("/")[-1].upper())
            size = _human_size(files[0].get("size"))
            if size:
                parts.append(size)
            lines.append("📷 Фото: " + (", ".join(parts) if parts else "файл приложен"))
        else:
            total = sum(f.get("size") or 0 for f in files)
            lines.append(f"📷 Файлы ({len(files)}, всего {_human_size(total)}):")
            for i, f in enumerate(files, 1):
                name = f.get("name") or f"файл {i}"
                sz = _human_size(f.get("size"))
                lines.append(f"  {i}. {esc(name)}" + (f" — {sz}" if sz else ""))
    elif d.get("photo_link"):
        lines.append("")
        lines.append(f"📷 Ссылка на фото: {esc(d.get('photo_link'))}")
    return "\n".join(lines)


def format_vote_panel(app: dict, votes: list[dict]) -> str:
    yes = [v for v in votes if v["vote"] == "yes"]
    no = [v for v in votes if v["vote"] == "no"]

    def names(lst):
        return ", ".join(v["moderator_name"] for v in lst) if lst else ""

    lines = [
        f"🗳 <b>Голосование по заявке #{app['id']}</b>",
        "",
        f"👍 За — {len(yes)}" + (f" ({esc(names(yes))})" if yes else ""),
        f"👎 Против — {len(no)}" + (f" ({esc(names(no))})" if no else ""),
        "",
        f"Проголосовало: {len(yes) + len(no)}",
    ]
    return "\n".join(lines)


def format_moderators_message(
    app: dict, votes: list[dict], for_caption: bool = True,
) -> str:
    max_len = 1000 if for_caption else 3900
    panel = format_vote_panel(app, votes)

    for max_desc in (500, 400, 300, 200, 100, 50, 0):
        app_text = _format_application_short(app, max_desc=max_desc)
        combined = app_text + "\n\n" + panel
        if len(combined) <= max_len:
            return combined
    return combined[: max_len - 1] + "…"


# ─────────────── отправка фотографу ───────────────

async def send_application_to_photographer(bot: Bot, app: dict) -> int | None:
    files = get_photo_files(app)
    caption = _build_photographer_caption(app)
    markup = kb.photographer_keyboard(app["id"])

    sent_ids: list[int] = []
    main_msg_id: int | None = None

    try:
        if files:
            for i, f in enumerate(files):
                cap = caption if i == 0 else (
                    f"Заявка #{app['id']} — файл {i + 1} из {len(files)}"
                )
                try:
                    if i == 0:
                        msg = await bot.send_document(
                            PHOTOGRAPHER_CHAT_ID, f["file_id"],
                            caption=cap, reply_markup=markup,
                        )
                        main_msg_id = msg.message_id
                    else:
                        msg = await bot.send_document(
                            PHOTOGRAPHER_CHAT_ID, f["file_id"],
                            caption=cap,
                        )
                    sent_ids.append(msg.message_id)
                except TelegramAPIError as e:
                    logger.warning(
                        f"send file {i + 1} to photographer failed "
                        f"#{app['id']}: {format_exception(e)}"
                    )
                    try:
                        fallback = await bot.send_message(
                            PHOTOGRAPHER_CHAT_ID,
                            f"⚠️ Не удалось приложить файл {i + 1}",
                            reply_markup=markup if i == 0 else None,
                        )
                        if i == 0:
                            main_msg_id = fallback.message_id
                        sent_ids.append(fallback.message_id)
                    except Exception as e2:
                        logger.error(
                            f"photographer fallback {i + 1} failed: "
                            f"{format_exception(e2)}"
                        )
        else:
            msg = await bot.send_message(
                PHOTOGRAPHER_CHAT_ID, caption, reply_markup=markup,
            )
            main_msg_id = msg.message_id
            sent_ids.append(msg.message_id)
    except Exception as e:
        logger.exception("send to photographer failed")
        await log_event(
            bot, f"#error send_application_to_photographer {app['id']}", exc=e,
        )
        return None

    if main_msg_id is not None:
        await db.set_photographer_msg_id(app["id"], main_msg_id)
        await db.set_photographer_anketa_msg_id(app["id"], main_msg_id)
        await db.set_photographer_msg_ids(app["id"], sent_ids)
        return main_msg_id
    return None


# ─────────────── отправка модераторам ───────────────

async def send_application_to_moderators(bot: Bot, app: dict) -> int | None:
    files = get_photo_files(app)
    text = format_moderators_message(app, [], for_caption=True)
    markup = kb.voting_keyboard(app["id"])
    msg = None

    try:
        if files:
            try:
                msg = await bot.send_photo(
                    MODERATORS_CHAT_ID, files[0]["file_id"],
                    caption=text, reply_markup=markup,
                )
            except TelegramAPIError as e:
                logger.warning(
                    f"send_photo to mods failed #{app['id']}: "
                    f"{format_exception(e)}"
                )
                msg = await bot.send_document(
                    MODERATORS_CHAT_ID, files[0]["file_id"],
                    caption=text, reply_markup=markup,
                )
            for i, f in enumerate(files[1:], 2):
                try:
                    await bot.send_document(
                        MODERATORS_CHAT_ID, f["file_id"],
                        caption=f"Заявка #{app['id']} — файл {i} из {len(files)}",
                    )
                except Exception as e:
                    logger.warning(
                        f"send extra moderator file {i} failed "
                        f"#{app['id']}: {format_exception(e)}"
                    )
        else:
            msg = await bot.send_message(
                MODERATORS_CHAT_ID, text, reply_markup=markup,
            )
    except Exception as e:
        logger.exception("send to moderators failed")
        await log_event(
            bot, f"#error send_application_to_moderators {app['id']}", exc=e,
        )
        return None

    if msg is not None:
        await db.set_moderators_msg_id(app["id"], msg.message_id)
        return msg.message_id
    return None


# ─────────────── редактирование сообщений модераторов ───────────────

async def _edit_moderators_message(
    bot: Bot, app: dict, text: str, markup,
) -> None:
    msg_id = app.get("moderators_msg_id")
    if not msg_id:
        return

    if get_photo_files(app):
        try:
            await bot.edit_message_caption(
                chat_id=MODERATORS_CHAT_ID, message_id=msg_id,
                caption=text, reply_markup=markup,
            )
            return
        except TelegramBadRequest as e:
            err = str(e).lower()
            if "message is not modified" in err:
                return
            if "there is no caption" not in err:
                logger.warning(
                    f"edit_caption #{app['id']} failed: {format_exception(e)}"
                )

    try:
        await bot.edit_message_text(
            chat_id=MODERATORS_CHAT_ID, message_id=msg_id,
            text=text, reply_markup=markup,
        )
    except TelegramBadRequest as e:
        if "message is not modified" not in str(e):
            logger.warning(
                f"edit_message #{app['id']} failed: {format_exception(e)}"
            )


async def refresh_vote_panel(bot: Bot, app_id: int) -> None:
    app = await db.get_application(app_id)
    if not app or not app.get("moderators_msg_id"):
        return
    votes = await db.get_votes(app_id)
    text = format_moderators_message(app, votes, for_caption=True)
    await _edit_moderators_message(bot, app, text, kb.voting_keyboard(app_id))


async def notify_moderators_cancelled(
    bot: Bot, app: dict, by_whom: str,
) -> None:
    who = "участником" if by_whom == "user" else "администратором"
    await _edit_moderators_message(
        bot, app,
        texts.CANCEL_MODERATORS_PANEL.format(id=app["id"], who=who),
        None,
    )


async def notify_moderators_closed(bot: Bot, app: dict) -> None:
    await _edit_moderators_message(
        bot, app,
        texts.CLOSE_VOTING_PANEL.format(id=app["id"]),
        None,
    )


# ─────────────── удаление сообщений фотографа ───────────────

async def delete_photographer_messages(bot: Bot, app: dict) -> None:
    ids: set[int] = set()

    raw = app.get("photographer_msg_ids_json")
    if raw:
        try:
            for mid in json.loads(raw):
                if mid:
                    ids.add(int(mid))
        except Exception:
            pass

    ids.add(app.get("photographer_anketa_msg_id"))
    ids.add(app.get("photographer_msg_id"))
    ids.discard(None)

    for msg_id in ids:
        try:
            await bot.delete_message(PHOTOGRAPHER_CHAT_ID, msg_id)
        except TelegramBadRequest as e:
            logger.warning(
                f"delete photographer msg={msg_id}: {format_exception(e)}"
            )
        except Exception as e:
            logger.warning(
                f"delete photographer msg={msg_id} unexpected: "
                f"{format_exception(e)}"
            )


async def post_photographer_cancelled_notice(bot: Bot, app: dict) -> None:
    try:
        await bot.send_message(
            PHOTOGRAPHER_CHAT_ID,
            texts.CANCEL_PHOTOGRAPHER_NOTICE.format(
                id=app["id"], name=esc(app["name"] or "участник"),
            ),
        )
    except Exception as e:
        logger.warning(
            f"photographer cancel notice failed: {format_exception(e)}"
        )


# ─────────────── финализация одной заявки ───────────────

async def finish_voting(bot: Bot, app_id: int) -> None:
    app = await db.get_application(app_id)
    if not app or app["status"] != "voting":
        return
    votes = await db.get_votes(app_id)
    yes = [v for v in votes if v["vote"] == "yes"]
    no = [v for v in votes if v["vote"] == "no"]

    if len(yes) > len(no):
        final_result = "approved"
        verdict = "✅ Заявка получает большинство голосов «За»."
    elif len(no) > len(yes):
        final_result = "rejected"
        verdict = "❌ Заявка отклонена большинством «Против»."
    else:
        final_result = "rejected"
        verdict = "⚖️ Равенство голосов — заявка отклонена (принятое допущение)."

    await db.update_status(app_id, "finished", final_result=final_result)

    def names(lst):
        return ", ".join(v["moderator_name"] for v in lst) if lst else ""

    final_text = (
        f"🏁 <b>Итоги голосования #{app_id}</b>\n\n"
        f"👍 За — {len(yes)}"
        + (f": {esc(names(yes))}" if yes else "") + "\n"
        + f"👎 Против — {len(no)}"
        + (f": {esc(names(no))}" if no else "") + "\n\n"
        + verdict
    )
    await _edit_moderators_message(bot, app, final_text, None)

    await log_event(
        bot,
        f"#finished {app_id} | user={app['user_id']} | "
        f"yes={len(yes)} no={len(no)} | {final_result}",
    )

    if NOTIFY_RESULTS:
        try:
            await bot.send_message(
                app["user_id"],
                texts.RESULT_USER.format(id=app_id, text=verdict),
            )
        except Exception as e:
            await log_event(
                bot,
                f"#warning не смог уведомить user {app['user_id']}",
                exc=e,
            )


# ─────────────── итоги в чат организаторов ───────────────

def _build_organizer_item(place: int, r: dict) -> str:
    app = r["app"]
    body_lines = []
    name_line = f"👤 {esc(app['name'] or 'участник')}"
    if app.get("age"):
        name_line += f", {esc(app['age'])} лет"
    body_lines.append(name_line)
    if app.get("city"):
        body_lines.append(f"🏙 {esc(app['city'])}")
    if app.get("links"):
        links = esc(app["links"])
        if len(links) > 200:
            links = links[:197] + "…"
        body_lines.append(f"🔗 {links}")
    if app.get("description"):
        desc = app["description"]
        if len(desc) > 300:
            desc = desc[:297] + "…"
        body_lines.append("")
        body_lines.append(f"📝 {esc(desc)}")
    if app.get("photo_link"):
        body_lines.append("")
        body_lines.append(
            f'📷 <a href="{esc(app["photo_link"])}">Ссылка на фото</a>'
        )
    body = "\n".join(body_lines)

    mark = (
        texts.ORGANIZERS_MARK_APPROVED
        if r["final_result"] == "approved"
        else texts.ORGANIZERS_MARK_REJECTED
    )

    if r["total"] > 0:
        pct = f"{r['score'] * 100:.0f}%"
        return texts.ORGANIZERS_ITEM.format(
            place=place, id=app["id"], user_id=app["user_id"],
            body=body, pct=pct, yes=r["yes"], no=r["no"],
            total=r["total"], mark=mark,
        )
    return texts.ORGANIZERS_ITEM_NO_VOTES.format(
        place=place, id=app["id"], user_id=app["user_id"],
        body=body, mark=mark,
    )


async def send_results_to_organizers(bot: Bot, results: list[dict]) -> bool:
    if not ORGANIZERS_CHAT_ID:
        logger.warning("ORGANIZERS_CHAT_ID не задан — итоги не отправлены")
        return False

    try:
        await bot.send_message(
            ORGANIZERS_CHAT_ID,
            texts.ORGANIZERS_HEADER.format(count=len(results)),
        )
    except Exception as e:
        logger.error(
            f"send organizers header failed: {format_exception(e)}"
        )
        await log_event(bot, "#error organizers_header", exc=e)

    for place, r in enumerate(results, 1):
        app = r["app"]
        text = _build_organizer_item(place, r)
        files = get_photo_files(app)

        try:
            if files:
                caption = text
                if len(caption) > 1000:
                    caption = caption[:997] + "…"
                try:
                    await bot.send_photo(
                        ORGANIZERS_CHAT_ID, files[0]["file_id"],
                        caption=caption,
                    )
                except TelegramAPIError:
                    await bot.send_document(
                        ORGANIZERS_CHAT_ID, files[0]["file_id"],
                        caption=caption,
                    )
                for i, f in enumerate(files[1:], 2):
                    try:
                        await bot.send_document(
                            ORGANIZERS_CHAT_ID, f["file_id"],
                            caption=(
                                f"Заявка #{app['id']} — файл {i} из {len(files)}"
                            ),
                        )
                    except Exception as e:
                        logger.warning(
                            f"send organizer extra file {i} "
                            f"#{app['id']}: {format_exception(e)}"
                        )
            else:
                for chunk in split_text(text, 4000):
                    await bot.send_message(ORGANIZERS_CHAT_ID, chunk)
        except Exception as e:
            logger.error(
                f"send organizer item #{app['id']} failed: "
                f"{format_exception(e)}"
            )
            await log_event(
                bot, f"#error organizer_item {app['id']}", exc=e,
            )

    return True