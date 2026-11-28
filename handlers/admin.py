"""Админские команды + inline-меню."""
from __future__ import annotations

import asyncio
import csv
import io
import logging

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

import database as db
import keyboards as kb
import texts
from config import (
    ADMIN_CONTACT_URL, ADMIN_IDS, ADMIN_LOG_CHAT_ID,
    MODERATORS_CHAT_ID, ORGANIZERS_CHAT_ID, PHOTOGRAPHER_CHAT_ID,
)
from utils import (
    delete_photographer_messages, esc, finish_voting,
    format_exception, log_event,
    notify_moderators_cancelled, notify_moderators_closed,
    post_photographer_cancelled_notice, send_results_to_organizers,
    split_text,
)

router = Router(name="admin")
logger = logging.getLogger(__name__)


class Broadcast(StatesGroup):
    waiting_text = State()
    confirm = State()


class Reset(StatesGroup):
    confirm = State()


class CloseApps(StatesGroup):
    confirm = State()


class CloseVoting(StatesGroup):
    confirm = State()


class CancelById(StatesGroup):
    waiting_id = State()


def _is_admin_private(message: Message) -> bool:
    return (
        message.chat.type == ChatType.PRIVATE
        and message.from_user is not None
        and message.from_user.id in ADMIN_IDS
    )


# ─────────────── Меню ───────────────

@router.message(Command("admin"), F.chat.type == ChatType.PRIVATE)
async def cmd_admin(message: Message) -> None:
    if not _is_admin_private(message):
        return
    await message.answer(texts.ADMIN_MENU_PROMPT, reply_markup=kb.admin_main_menu())


@router.callback_query(F.data == "admin_main_menu")
async def cb_admin_main_menu(cb: CallbackQuery) -> None:
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer(texts.NO_RIGHTS, show_alert=True)
        return
    await cb.message.edit_text(
        texts.ADMIN_MENU_PROMPT, reply_markup=kb.admin_main_menu(),
    )
    await cb.answer()


# ─────────────── /ping ───────────────

async def _ping_text(bot: Bot) -> str:
    lines = ["🏥 <b>Проверка</b>", ""]
    for name, cid in [
        ("photographer", PHOTOGRAPHER_CHAT_ID),
        ("moderators", MODERATORS_CHAT_ID),
        ("organizers", ORGANIZERS_CHAT_ID),
        ("logs", ADMIN_LOG_CHAT_ID),
    ]:
        try:
            chat = await bot.get_chat(cid)
            title = getattr(chat, "title", None) or str(cid)
            lines.append(f"✅ {name}: {title}")
        except Exception as e:
            lines.append(f"❌ {name} ({cid}): {format_exception(e)}")
    accepting = await db.is_accepting_applications()
    lines.append(f"\nПриём заявок: {'✅ открыт' if accepting else '🔒 закрыт'}")
    return "\n".join(lines)


@router.message(Command("ping"), F.chat.type == ChatType.PRIVATE)
async def cmd_ping(message: Message, bot: Bot) -> None:
    if not _is_admin_private(message):
        return
    await message.answer(await _ping_text(bot))


@router.callback_query(F.data == "admin_ping")
async def cb_admin_ping(cb: CallbackQuery, bot: Bot) -> None:
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer(texts.NO_RIGHTS, show_alert=True)
        return
    await cb.message.edit_text(
        await _ping_text(bot), reply_markup=kb.admin_back_to_menu(),
    )
    await cb.answer()


# ─────────────── /stats ───────────────

async def _stats_text() -> str:
    stats = await db.get_stats()
    lines = ["📊 <b>Статистика</b>", ""]
    for st, cnt in sorted(stats.items()):
        if st == "votes_total":
            continue
        lines.append(f"{texts.STATUS_NAMES.get(st, st)}: {cnt}")
    lines.append(f"\nВсего голосов: {stats.get('votes_total', 0)}")
    accepting = await db.is_accepting_applications()
    lines.append(f"Приём заявок: {'✅ открыт' if accepting else '🔒 закрыт'}")
    return "\n".join(lines)


@router.message(Command("stats"), F.chat.type == ChatType.PRIVATE)
async def cmd_stats(message: Message) -> None:
    if not _is_admin_private(message):
        return
    await message.answer(await _stats_text())


@router.callback_query(F.data == "admin_stats")
async def cb_admin_stats(cb: CallbackQuery) -> None:
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer(texts.NO_RIGHTS, show_alert=True)
        return
    await cb.message.edit_text(
        await _stats_text(), reply_markup=kb.admin_back_to_menu(),
    )
    await cb.answer()


# ─────────────── /list ───────────────

def _format_list(apps: list[dict]) -> str:
    lines = []
    for a in apps[:50]:
        lines.append(
            f"#{a['id']} — {esc(a['name'] or 'участник')} [{a['user_id']}] — "
            f"{esc(a['city'] or '')} — "
            f"{texts.STATUS_NAMES.get(a['status'], a['status'])}"
        )
    if len(apps) > 50:
        lines.append(f"...и ещё {len(apps) - 50}")
    return "\n".join(lines)


@router.message(Command("list"), F.chat.type == ChatType.PRIVATE)
async def cmd_list(message: Message) -> None:
    if not _is_admin_private(message):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer(texts.LIST_USAGE)
        return
    status = parts[1].strip()
    apps = await db.list_by_status(status)
    if not apps:
        await message.answer(f"Нет заявок со статусом <b>{status}</b>.")
        return
    for chunk in split_text(_format_list(apps), 4000):
        await message.answer(chunk)


@router.callback_query(F.data == "admin_list_menu")
async def cb_admin_list_menu(cb: CallbackQuery) -> None:
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer(texts.NO_RIGHTS, show_alert=True)
        return
    await cb.message.edit_text(
        texts.ADMIN_LIST_PROMPT, reply_markup=kb.admin_list_submenu(),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("admin_list_status:"))
async def cb_admin_list_status(cb: CallbackQuery) -> None:
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer(texts.NO_RIGHTS, show_alert=True)
        return
    status = cb.data.split(":", 1)[1]
    apps = await db.list_by_status(status)
    if not apps:
        await cb.message.edit_text(
            f"Нет заявок со статусом <b>{status}</b>.",
            reply_markup=kb.admin_back_to_menu(),
        )
        await cb.answer()
        return
    for chunk in split_text(_format_list(apps), 4000):
        await cb.message.answer(chunk)
    await cb.answer()


# ─────────────── /export ───────────────

def _build_csv(apps: list[dict], all_votes: list[dict]) -> bytes:
    by_app: dict[int, list[dict]] = {}
    for v in all_votes:
        by_app.setdefault(v["application_id"], []).append(v)

    buf = io.StringIO()
    w = csv.writer(buf, quoting=csv.QUOTE_ALL)
    w.writerow([
        "id", "user_id", "username", "name", "age", "city", "links",
        "description", "photo_file_id", "photo_link", "photo_size", "photo_mime",
        "photo_files_json",
        "status", "reject_reason", "final_result", "created_at", "updated_at",
        "votes_yes", "votes_no", "voters",
    ])
    for a in apps:
        vs = by_app.get(a["id"], [])
        yes = sum(1 for v in vs if v["vote"] == "yes")
        no = sum(1 for v in vs if v["vote"] == "no")
        voters = "; ".join(f"{v['moderator_name']}={v['vote']}" for v in vs)
        w.writerow([
            a["id"], a["user_id"], a.get("username", ""),
            a.get("name") or "", a.get("age") or "",
            a.get("city") or "", a.get("links") or "",
            a.get("description") or "",
            a.get("photo_file_id", "") or "",
            a.get("photo_link", "") or "",
            a.get("photo_size", "") or "",
            a.get("photo_mime", "") or "",
            a.get("photo_files_json", "") or "",
            a["status"],
            a.get("reject_reason") or "", a.get("final_result") or "",
            a["created_at"], a["updated_at"],
            yes, no, voters,
        ])
    return buf.getvalue().encode("utf-8-sig")


async def _send_export(target) -> None:
    apps = await db.get_all_applications()
    votes = await db.get_all_votes()
    data = _build_csv(apps, votes)
    try:
        await target.answer_document(
            BufferedInputFile(data, filename="applications.csv"),
            caption=f"Выгрузка: {len(apps)} заявок, {len(votes)} голосов.",
        )
    except Exception as e:
        logger.error(f"export failed: {format_exception(e)}")
        raise


@router.message(Command("export"), F.chat.type == ChatType.PRIVATE)
async def cmd_export(message: Message) -> None:
    if not _is_admin_private(message):
        return
    await _send_export(message)


@router.callback_query(F.data == "admin_export")
async def cb_admin_export(cb: CallbackQuery) -> None:
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer(texts.NO_RIGHTS, show_alert=True)
        return
    await _send_export(cb.message)
    await cb.answer("CSV отправлен")


# ─────────────── /finish <id> ───────────────

@router.message(Command("finish"), F.chat.type == ChatType.PRIVATE)
async def cmd_finish(message: Message, bot: Bot) -> None:
    if not _is_admin_private(message):
        return
    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer(texts.FINISH_USAGE)
        return
    app_id = int(parts[1])
    app = await db.get_application(app_id)
    if not app or app["status"] != "voting":
        await message.answer(texts.FINISH_WRONG_STATUS.format(id=app_id))
        return
    await finish_voting(bot, app_id)
    await message.answer(texts.FINISH_DONE.format(id=app_id))


# ─────────────── /broadcast ───────────────

@router.message(Command("broadcast"), F.chat.type == ChatType.PRIVATE)
async def cmd_broadcast(message: Message, state: FSMContext) -> None:
    if not _is_admin_private(message):
        return
    await state.set_state(Broadcast.waiting_text)
    await message.answer(texts.ASK_BROADCAST)


@router.callback_query(F.data == "admin_broadcast_btn")
async def cb_admin_broadcast_btn(cb: CallbackQuery, state: FSMContext) -> None:
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer(texts.NO_RIGHTS, show_alert=True)
        return
    await state.set_state(Broadcast.waiting_text)
    await cb.message.edit_text(texts.ASK_BROADCAST)
    await cb.answer()


@router.message(Broadcast.waiting_text, F.chat.type == ChatType.PRIVATE)
async def broadcast_text(message: Message, state: FSMContext) -> None:
    if not _is_admin_private(message):
        return
    text = message.text or message.caption or ""
    if not text:
        await message.answer("Пришлите текстовое сообщение.")
        return
    await state.update_data(broadcast_text=text)
    await state.set_state(Broadcast.confirm)
    await message.answer(
        texts.BROADCAST_CONFIRM.format(text=text),
        reply_markup=kb.confirm_broadcast(),
    )


@router.callback_query(Broadcast.confirm, F.data == "bcast_no")
async def bcast_no(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.message.edit_text(texts.BROADCAST_CANCELLED)
    await cb.answer()


@router.callback_query(Broadcast.confirm, F.data == "bcast_yes")
async def bcast_yes(cb: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    text = data.get("broadcast_text", "")
    await state.clear()
    await cb.message.edit_text(texts.BROADCAST_STARTED)
    await cb.answer()

    users = await db.get_all_user_ids()
    ok = fail = 0
    fail_reasons: dict[str, int] = {}
    for uid in users:
        try:
            await bot.send_message(uid, text)
            ok += 1
        except Exception as e:
            fail += 1
            key = type(e).__name__
            fail_reasons[key] = fail_reasons.get(key, 0) + 1
            logger.warning(
                f"broadcast to {uid} failed: {format_exception(e)}"
            )
        await asyncio.sleep(0.05)

    summary = texts.BROADCAST_DONE.format(ok=ok, fail=fail)
    if fail_reasons:
        details = ", ".join(f"{k}={v}" for k, v in fail_reasons.items())
        summary += f"\nПричины: {details}"
    await cb.message.answer(summary)
    logger.info(
        f"broadcast done: ok={ok} fail={fail} reasons={fail_reasons}"
    )


# ─────────────── /reset ───────────────

@router.message(Command("reset"), F.chat.type == ChatType.PRIVATE)
async def cmd_reset(message: Message, state: FSMContext) -> None:
    if not _is_admin_private(message):
        return
    await state.set_state(Reset.confirm)
    await message.answer(texts.RESET_WARN, reply_markup=kb.confirm_reset())


@router.callback_query(F.data == "admin_reset_btn")
async def cb_admin_reset_btn(cb: CallbackQuery, state: FSMContext) -> None:
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer(texts.NO_RIGHTS, show_alert=True)
        return
    await state.set_state(Reset.confirm)
    await cb.message.edit_text(texts.RESET_WARN, reply_markup=kb.confirm_reset())
    await cb.answer()


@router.callback_query(Reset.confirm, F.data == "reset_no")
async def cb_reset_no(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.message.edit_text(texts.RESET_CANCELLED)
    await cb.answer()


@router.callback_query(Reset.confirm, F.data == "reset_yes")
async def cb_reset_yes(cb: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    await state.clear()
    apps, votes = await db.reset_all_data()
    await cb.message.edit_text(texts.RESET_DONE.format(apps=apps, votes=votes))
    await cb.answer("База очищена")
    await log_event(
        bot,
        f"#reset by {cb.from_user.full_name} ({cb.from_user.id}): "
        f"deleted apps={apps}, votes={votes}",
    )


# ─────────────── /cancel ───────────────

_CANCELLABLE = ("pending_photographer", "approved", "voting")


@router.message(Command("cancel"), F.chat.type == ChatType.PRIVATE)
async def cmd_cancel(message: Message) -> None:
    if not _is_admin_private(message):
        await message.answer(texts.FALLBACK)
        return
    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer(texts.CANCEL_USAGE)
        return
    await _ask_cancel(message, int(parts[1]))


@router.callback_query(F.data == "admin_cancel_btn")
async def cb_admin_cancel_btn(cb: CallbackQuery, state: FSMContext) -> None:
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer(texts.NO_RIGHTS, show_alert=True)
        return
    await state.set_state(CancelById.waiting_id)
    await cb.message.edit_text(texts.CANCEL_ADMIN_ASK_ID)
    await cb.answer()


@router.message(CancelById.waiting_id, F.chat.type == ChatType.PRIVATE)
async def cancel_id_input(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    t = (message.text or "").strip()
    if not t.isdigit():
        await message.answer("Введите число (ID заявки) или отправьте /cancel 42.")
        return
    await state.clear()
    await _ask_cancel(message, int(t))


async def _ask_cancel(target, app_id: int) -> None:
    app = await db.get_application(app_id)
    if not app:
        await target.answer(texts.CANCEL_ADMIN_NOT_FOUND.format(id=app_id))
        return
    if app["status"] not in _CANCELLABLE:
        await target.answer(
            texts.CANCEL_ADMIN_WRONG_STATUS.format(id=app_id, status=app["status"]),
        )
        return
    await target.answer(
        texts.CANCEL_ADMIN_ASK.format(id=app_id),
        reply_markup=kb.admin_cancel_confirm(app_id),
    )


@router.callback_query(F.data.startswith("admin_cancel_yes:"))
async def cb_admin_cancel_yes(cb: CallbackQuery, bot: Bot) -> None:
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer(texts.NO_RIGHTS, show_alert=True)
        return
    try:
        app_id = int(cb.data.split(":", 1)[1])
    except (ValueError, IndexError):
        await cb.answer("Некорректная заявка", show_alert=True)
        return

    app = await db.get_application(app_id)
    if not app:
        await cb.answer(
            texts.CANCEL_ADMIN_NOT_FOUND.format(id=app_id), show_alert=True,
        )
        return

    old_status = await db.cancel_application_atomic(app_id, allowed=_CANCELLABLE)
    if not old_status:
        await cb.answer(
            texts.CANCEL_ADMIN_WRONG_STATUS.format(
                id=app_id, status=app["status"],
            ),
            show_alert=True,
        )
        return

    await cb.answer("Отменено")

    if old_status in ("pending_photographer", "approved"):
        await delete_photographer_messages(bot, app)
        await post_photographer_cancelled_notice(bot, app)
    if old_status == "voting":
        await notify_moderators_cancelled(bot, app, by_whom="admin")

    if ADMIN_CONTACT_URL:
        contact = (
            f'Связаться с администратором: '
            f'<a href="{esc(ADMIN_CONTACT_URL)}">написать</a>'
        )
    else:
        contact = "Свяжитесь с администратором конкурса, если нужны подробности."
    try:
        await bot.send_message(
            app["user_id"],
            texts.CANCEL_ADMIN_USER_NOTIFY.format(id=app_id, contact=contact),
        )
    except Exception as e:
        await log_event(
            bot,
            f"#warning не смог уведомить user {app['user_id']} о cancel",
            exc=e,
        )

    try:
        await cb.message.edit_text(texts.CANCEL_ADMIN_DONE.format(id=app_id))
    except Exception:
        pass

    await log_event(
        bot,
        f"#cancelled {app_id} | user={app['user_id']} | "
        f"by admin ({cb.from_user.id}, {esc(cb.from_user.full_name)}) — "
        f"был {old_status}",
    )


@router.callback_query(F.data.startswith("admin_cancel_no:"))
async def cb_admin_cancel_no(cb: CallbackQuery) -> None:
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer(texts.NO_RIGHTS, show_alert=True)
        return
    await cb.message.edit_text(texts.CANCEL_ADMIN_ABORTED)
    await cb.answer()


# ─────────────── /close_applications / /open_applications ───────────────

@router.message(Command("close_applications"), F.chat.type == ChatType.PRIVATE)
async def cmd_close_applications(message: Message, state: FSMContext) -> None:
    if not _is_admin_private(message):
        return
    if not await db.is_accepting_applications():
        await message.answer(texts.CLOSE_APPS_ALREADY)
        return
    await state.set_state(CloseApps.confirm)
    await message.answer(
        texts.CLOSE_APPS_ASK, reply_markup=kb.admin_close_apps_confirm(),
    )


@router.callback_query(F.data == "admin_close_apps_btn")
async def cb_admin_close_apps_btn(
    cb: CallbackQuery, state: FSMContext, bot: Bot,
) -> None:
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer(texts.NO_RIGHTS, show_alert=True)
        return
    if not await db.is_accepting_applications():
        await db.set_accepting_applications(True)
        await cb.message.edit_text(
            texts.OPEN_APPS_DONE, reply_markup=kb.admin_back_to_menu(),
        )
        await cb.answer("Приём заявок открыт")
        await log_event(
            bot,
            f"#applications_opened by {cb.from_user.full_name} ({cb.from_user.id})",
        )
        return
    await state.set_state(CloseApps.confirm)
    await cb.message.edit_text(
        texts.CLOSE_APPS_ASK, reply_markup=kb.admin_close_apps_confirm(),
    )
    await cb.answer()


@router.callback_query(CloseApps.confirm, F.data == "close_apps_no")
async def cb_close_apps_no(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.message.edit_text(texts.CLOSE_VOTING_ABORTED)
    await cb.answer()


@router.callback_query(CloseApps.confirm, F.data == "close_apps_yes")
async def cb_close_apps_yes(
    cb: CallbackQuery, state: FSMContext, bot: Bot,
) -> None:
    await state.clear()
    await db.set_accepting_applications(False)
    await cb.message.edit_text(
        texts.CLOSE_APPS_DONE, reply_markup=kb.admin_back_to_menu(),
    )
    await cb.answer("Приём заявок закрыт")
    await log_event(
        bot,
        f"#applications_closed by {cb.from_user.full_name} ({cb.from_user.id})",
    )


@router.message(Command("open_applications"), F.chat.type == ChatType.PRIVATE)
async def cmd_open_applications(message: Message, bot: Bot) -> None:
    if not _is_admin_private(message):
        return
    if await db.is_accepting_applications():
        await message.answer(texts.OPEN_APPS_ALREADY)
        return
    await db.set_accepting_applications(True)
    await message.answer(texts.OPEN_APPS_DONE)
    await log_event(
        bot,
        f"#applications_opened by {message.from_user.full_name} "
        f"({message.from_user.id})",
    )


# ─────────────── /close_voting ───────────────

@router.message(Command("close_voting"), F.chat.type == ChatType.PRIVATE)
async def cmd_close_voting(message: Message, state: FSMContext) -> None:
    if not _is_admin_private(message):
        return
    voting_apps = await db.list_by_status("voting")
    if not voting_apps:
        await message.answer(texts.CLOSE_VOTING_EMPTY)
        return
    await state.set_state(CloseVoting.confirm)
    await message.answer(
        texts.CLOSE_VOTING_ASK.format(count=len(voting_apps)),
        reply_markup=kb.admin_close_voting_confirm(),
    )


@router.callback_query(F.data == "admin_close_voting_btn")
async def cb_admin_close_voting_btn(
    cb: CallbackQuery, state: FSMContext,
) -> None:
    if cb.from_user.id not in ADMIN_IDS:
        await cb.answer(texts.NO_RIGHTS, show_alert=True)
        return
    voting_apps = await db.list_by_status("voting")
    if not voting_apps:
        await cb.answer(texts.CLOSE_VOTING_EMPTY, show_alert=True)
        return
    await state.set_state(CloseVoting.confirm)
    await cb.message.edit_text(
        texts.CLOSE_VOTING_ASK.format(count=len(voting_apps)),
        reply_markup=kb.admin_close_voting_confirm(),
    )
    await cb.answer()


@router.callback_query(CloseVoting.confirm, F.data == "close_voting_no")
async def cb_close_voting_no(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.message.edit_text(texts.CLOSE_VOTING_ABORTED)
    await cb.answer()


@router.callback_query(CloseVoting.confirm, F.data == "close_voting_yes")
async def cb_close_voting_yes(
    cb: CallbackQuery, state: FSMContext, bot: Bot,
) -> None:
    await state.clear()
    await cb.message.edit_text(texts.CLOSE_VOTING_IN_PROGRESS)
    await cb.answer()

    voting_apps = await db.list_by_status("voting")
    if not voting_apps:
        await cb.message.edit_text(texts.CLOSE_VOTING_EMPTY)
        return

    results = []
    for app in voting_apps:
        votes = await db.get_votes(app["id"])
        yes = sum(1 for v in votes if v["vote"] == "yes")
        no = sum(1 for v in votes if v["vote"] == "no")
        total = yes + no
        score = (yes / total) if total > 0 else 0.0
        final_result = "approved" if yes > no else "rejected"

        await db.update_status(app["id"], "finished", final_result=final_result)
        await notify_moderators_closed(bot, app)

        results.append({
            "app": app, "yes": yes, "no": no,
            "total": total, "score": score, "final_result": final_result,
        })

    results.sort(key=lambda r: (-r["score"], r["app"]["id"]))

    sent = await send_results_to_organizers(bot, results)

    if sent:
        await cb.message.edit_text(
            texts.CLOSE_VOTING_FINISHED.format(count=len(results)),
            reply_markup=kb.admin_back_to_menu(),
        )
    else:
        await cb.message.edit_text(
            texts.CLOSE_VOTING_NO_ORGANIZERS,
            reply_markup=kb.admin_back_to_menu(),
        )

    await log_event(
        bot,
        f"#voting_closed by {cb.from_user.full_name} ({cb.from_user.id}): "
        f"apps={len(results)} sent_to_organizers={sent}",
    )