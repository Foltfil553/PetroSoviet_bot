"""Сценарий чата фотографа."""
from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

import database as db
import keyboards as kb
import texts
from config import (
    NOTIFY_PHOTOGRAPHER_APPROVED, NOTIFY_PHOTOGRAPHER_REJECTED,
    PHOTOGRAPHER_CHAT_ID, PHOTOGRAPHER_IDS,
)
from utils import (
    delete_photographer_messages, esc, format_exception,
    log_event, notify_moderators_cancelled,
    send_application_to_moderators,
)

router = Router(name="photographer")
logger = logging.getLogger(__name__)


class RejectReason(StatesGroup):
    waiting = State()


@router.callback_query(F.data.startswith("approve:"))
async def cb_approve(cb: CallbackQuery, bot: Bot) -> None:
    if cb.from_user.id not in PHOTOGRAPHER_IDS:
        await cb.answer(texts.NO_RIGHTS, show_alert=True)
        return
    try:
        app_id = int(cb.data.split(":", 1)[1])
    except (ValueError, IndexError):
        await cb.answer("Некорректная заявка", show_alert=True)
        return

    claimed = await db.claim_application_status(
        app_id, "pending_photographer", "approved",
    )
    if not claimed:
        await cb.answer(texts.ALREADY_PROCESSED, show_alert=True)
        return

    await cb.answer(texts.APPROVED_OK)

    app = await db.get_application(app_id)
    mod_msg_id = await send_application_to_moderators(bot, app)

    if mod_msg_id and await db.claim_application_status(
        app_id, "approved", "voting",
    ):
        await delete_photographer_messages(bot, app)
        if NOTIFY_PHOTOGRAPHER_APPROVED:
            try:
                await bot.send_message(
                    app["user_id"], texts.APPROVED_USER.format(id=app_id),
                )
            except Exception as e:
                await log_event(
                    bot,
                    f"#warning не смог уведомить user {app['user_id']}",
                    exc=e,
                )
        await log_event(
            bot,
            f"#photo_approved {app_id} | user={app['user_id']} | "
            f"by {esc(cb.from_user.full_name)} ({cb.from_user.id})",
        )
        return

    if mod_msg_id:
        app = await db.get_application(app_id)
        await notify_moderators_cancelled(bot, app, by_whom="admin")
        await log_event(
            bot,
            f"#error approve {app_id}: статус изменился во время approve",
        )
        return

    await db.claim_application_status(
        app_id, "approved", "pending_photographer",
    )
    try:
        await bot.edit_message_reply_markup(
            chat_id=PHOTOGRAPHER_CHAT_ID,
            message_id=app.get("photographer_msg_id"),
            reply_markup=kb.photographer_keyboard(app_id),
        )
    except Exception as e:
        logger.warning(
            f"edit keyboard fallback failed: {format_exception(e)}"
        )
    try:
        await bot.send_message(
            PHOTOGRAPHER_CHAT_ID,
            texts.APPROVE_MOD_FAIL
            + f"\n\nЗаявка #{app_id} снова доступна для решения.",
        )
    except Exception as e:
        logger.warning(f"mod send fail notify: {format_exception(e)}")
    await log_event(
        bot, f"#error approve {app_id}: отправка модераторам не удалась",
    )


@router.callback_query(F.data.startswith("reject:"))
async def cb_reject(cb: CallbackQuery, state: FSMContext) -> None:
    if cb.from_user.id not in PHOTOGRAPHER_IDS:
        await cb.answer(texts.NO_RIGHTS, show_alert=True)
        return
    try:
        app_id = int(cb.data.split(":", 1)[1])
    except (ValueError, IndexError):
        await cb.answer("Некорректная заявка", show_alert=True)
        return

    app = await db.get_application(app_id)
    if not app or app["status"] != "pending_photographer":
        await cb.answer(texts.ALREADY_PROCESSED, show_alert=True)
        return

    await state.set_state(RejectReason.waiting)
    await cb.answer()
    prompt = await cb.message.reply(texts.REJECT_ASKED)
    await state.update_data(
        reject_app_id=app_id,
        reject_msg_id=cb.message.message_id,
        reject_prompt_id=prompt.message_id,
    )


@router.message(RejectReason.waiting, F.chat.id == PHOTOGRAPHER_CHAT_ID)
async def reject_reason(message: Message, state: FSMContext, bot: Bot) -> None:
    if message.from_user.id not in PHOTOGRAPHER_IDS:
        return
    reason = (message.text or "").strip()
    if not reason or len(reason) > 1000:
        await message.reply(texts.BAD_REASON)
        return

    data = await state.get_data()
    app_id = data.get("reject_app_id")
    prompt_id = data.get("reject_prompt_id")
    await state.clear()
    if not app_id:
        return

    claimed = await db.claim_application_status(
        app_id, "pending_photographer", "rejected", reason=reason,
    )
    if not claimed:
        await message.reply(texts.ALREADY_PROCESSED)
        await log_event(
            bot,
            f"#warning reject {app_id}: статус уже сменился "
            f"(by {esc(message.from_user.full_name)})",
        )
        return

    app = await db.get_application(app_id)

    if NOTIFY_PHOTOGRAPHER_REJECTED:
        try:
            await bot.send_message(
                app["user_id"],
                texts.REJECTED_USER.format(id=app_id, reason=esc(reason)),
            )
        except Exception as e:
            await log_event(
                bot,
                f"#warning не смог уведомить user {app['user_id']} о reject",
                exc=e,
            )

    await delete_photographer_messages(bot, app)

    for mid in (prompt_id, message.message_id):
        if not mid:
            continue
        try:
            await bot.delete_message(PHOTOGRAPHER_CHAT_ID, mid)
        except TelegramBadRequest as e:
            logger.warning(
                f"delete reject auxiliary {mid}: {format_exception(e)}"
            )
        except Exception as e:
            logger.warning(
                f"delete reject auxiliary {mid} unexpected: "
                f"{format_exception(e)}"
            )

    await message.answer(texts.REJECT_DONE)
    await log_event(
        bot,
        f"#photo_rejected {app_id} | user={app['user_id']} | "
        f"by {esc(message.from_user.full_name)} ({message.from_user.id}): "
        f"{esc(reason)}",
    )