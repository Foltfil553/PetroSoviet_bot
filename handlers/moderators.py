"""Голосование: любой участник чата модераторов."""
from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery

import database as db
import texts
from config import MODERATORS_CHAT_ID
from utils import log_event, refresh_vote_panel

router = Router(name="moderators")
logger = logging.getLogger(__name__)

_VOTE_MAP = {
    "vote_yes": ("yes", "За"),
    "vote_no": ("no", "Против"),
}


@router.callback_query(F.data.regexp(r"^vote_(yes|no):\d+$"))
async def cb_vote(cb: CallbackQuery, bot: Bot) -> None:
    if cb.message is None or cb.message.chat.id != MODERATORS_CHAT_ID:
        await cb.answer(texts.VOTE_NO_RIGHTS, show_alert=True)
        return

    prefix, app_id_str = cb.data.split(":", 1)
    app_id = int(app_id_str)
    vote, label = _VOTE_MAP[prefix]

    app = await db.get_application(app_id)
    if not app or app["status"] != "voting":
        await cb.answer(texts.VOTE_CLOSED, show_alert=True)
        return

    await db.upsert_vote(app_id, cb.from_user.id, cb.from_user.full_name, vote)
    await cb.answer(f"Голос учтён: {label}")

    await refresh_vote_panel(bot, app_id)
    await log_event(
        bot,
        f"#vote {app_id} | {cb.from_user.full_name} ({cb.from_user.id}) → {vote}",
    )


@router.callback_query(F.data.startswith("vote_abstain:"))
async def cb_vote_abstain_removed(cb: CallbackQuery) -> None:
    await cb.answer(texts.VOTE_ABSTAIN_REMOVED, show_alert=True)