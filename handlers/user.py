"""Сценарий участника."""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

import database as db
import keyboards as kb
import texts
from config import (
    ALLOWED_LINK_DOMAINS, ASK_AGE, ASK_CITY, ASK_DESCRIPTION,
    ASK_LINKS, ASK_NAME, MAX_AGE, MAX_DESCRIPTION_LEN,
    MAX_FILE_SIZE, MAX_PHOTO_FILES, MIN_AGE,
)
from utils import (
    delete_photographer_messages, esc, format_application_from_dict,
    is_allowed_link, log_event, post_photographer_cancelled_notice,
    send_application_to_photographer,
)

router = Router(name="user")
logger = logging.getLogger(__name__)

ACTIVE_STATUSES = ("pending_photographer", "approved", "voting")
PHOTO_DEBOUNCE_SEC = 1.5


# ─────────────── конфигурация шагов анкеты ───────────────

FIELD_FLAGS = {
    "name": ASK_NAME,
    "age": ASK_AGE,
    "city": ASK_CITY,
    "links": ASK_LINKS,
    "description": ASK_DESCRIPTION,
}

FIELD_ORDER = ["name", "age", "city", "links", "description"]


class AppForm(StatesGroup):
    name = State()
    age = State()
    city = State()
    links = State()
    description = State()
    photo = State()
    preview = State()


FIELD_STATE = {
    "name": AppForm.name,
    "age": AppForm.age,
    "city": AppForm.city,
    "links": AppForm.links,
    "description": AppForm.description,
}

FIELD_ASK = {
    "name": texts.ASK_NAME,
    "age": texts.ASK_AGE,
    "city": texts.ASK_CITY,
    "links": texts.ASK_LINKS,
    "description": texts.ASK_DESCRIPTION,
}

FIELD_SKIP_KEYBOARD = {"age", "links"}


def first_field() -> str | None:
    """Первый включённый шаг или None, если все отключены."""
    for f in FIELD_ORDER:
        if FIELD_FLAGS[f]:
            return f
    return None


def next_field(after: str) -> str | None:
    """Следующий включённый шаг после `after` или None."""
    try:
        idx = FIELD_ORDER.index(after)
    except ValueError:
        idx = -1
    for f in FIELD_ORDER[idx + 1:]:
        if FIELD_FLAGS[f]:
            return f
    return None


async def _go_to_field(message: Message, state: FSMContext, field: str | None) -> None:
    """Переключает FSM на указанный шаг (или сразу к фото, если None)."""
    if field is None:
        await _go_to_photo(message, state)
        return
    await state.set_state(FIELD_STATE[field])
    kb_skip = kb.skip_keyboard() if field in FIELD_SKIP_KEYBOARD else None
    await message.answer(FIELD_ASK[field], reply_markup=kb_skip)


async def _go_to_photo(message: Message, state: FSMContext) -> None:
    await state.set_state(AppForm.photo)
    await message.answer(texts.ASK_PHOTO)


# ─────────────── debounce для фото ───────────────

_photo_locks: dict[int, asyncio.Lock] = {}


def _lock_for(user_id: int) -> asyncio.Lock:
    lock = _photo_locks.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        _photo_locks[user_id] = lock
    return lock


# ─────────────── /start ───────────────

@router.message(CommandStart(), F.chat.type == ChatType.PRIVATE)
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    if not await db.is_accepting_applications():
        await message.answer(texts.APPLICATIONS_CLOSED)
        return
    active = await db.get_active_application(message.from_user.id, ACTIVE_STATUSES)
    if active:
        if active["status"] == "pending_photographer":
            await message.answer(
                texts.HAS_ACTIVE_APP.format(id=active["id"]),
                reply_markup=kb.user_cancel_button(active["id"]),
            )
        else:
            await message.answer(texts.HAS_ACTIVE_APP.format(id=active["id"]))
        return
    await message.answer(texts.GREETING, reply_markup=kb.start_keyboard())


@router.callback_query(F.data == "new_app", F.message.chat.type == ChatType.PRIVATE)
async def cb_new_app(cb: CallbackQuery, state: FSMContext) -> None:
    if not await db.is_accepting_applications():
        await cb.answer(texts.APPLICATIONS_CLOSED, show_alert=True)
        return
    active = await db.get_active_application(cb.from_user.id, ACTIVE_STATUSES)
    if active:
        await cb.answer(texts.HAS_ACTIVE_APP_SHORT, show_alert=True)
        return
    await state.clear()
    await state.update_data(
        user_id=cb.from_user.id,
        username=cb.from_user.username or "",
    )
    await cb.answer()
    await _go_to_field(cb.message, state, first_field())


# ─────────────── Шаг: имя ───────────────

@router.message(StateFilter(AppForm.name), F.chat.type == ChatType.PRIVATE)
async def step_name(message: Message, state: FSMContext) -> None:
    t = (message.text or "").strip()
    if not t or len(t) > 100:
        await message.answer(texts.BAD_NAME)
        return
    await state.update_data(name=t)
    await _go_to_field(message, state, next_field("name"))


# ─────────────── Шаг: возраст ───────────────

@router.callback_query(StateFilter(AppForm.age), F.data == "skip")
async def step_age_skip(cb: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(age="")
    await cb.answer()
    await _go_to_field(cb.message, state, next_field("age"))


@router.message(StateFilter(AppForm.age), F.chat.type == ChatType.PRIVATE)
async def step_age(message: Message, state: FSMContext) -> None:
    t = (message.text or "").strip()
    if not t.isdigit():
        await message.answer(texts.BAD_AGE)
        return
    age = int(t)
    if age < MIN_AGE or age > MAX_AGE:
        await message.answer(texts.BAD_AGE)
        return
    await state.update_data(age=str(age))
    await _go_to_field(message, state, next_field("age"))


# ─────────────── Шаг: город ───────────────

@router.message(StateFilter(AppForm.city), F.chat.type == ChatType.PRIVATE)
async def step_city(message: Message, state: FSMContext) -> None:
    t = (message.text or "").strip()
    if not t or len(t) > 100:
        await message.answer(texts.BAD_CITY)
        return
    await state.update_data(city=t)
    await _go_to_field(message, state, next_field("city"))


# ─────────────── Шаг: ссылки ───────────────

@router.callback_query(StateFilter(AppForm.links), F.data == "skip")
async def step_links_skip(cb: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(links="")
    await cb.answer()
    await _go_to_field(cb.message, state, next_field("links"))


@router.message(StateFilter(AppForm.links), F.chat.type == ChatType.PRIVATE)
async def step_links(message: Message, state: FSMContext) -> None:
    t = (message.text or "").strip()
    if len(t) > 500:
        await message.answer("Слишком много ссылок. До 500 символов.")
        return
    await state.update_data(links=t)
    await _go_to_field(message, state, next_field("links"))


# ─────────────── Шаг: описание ───────────────

@router.message(StateFilter(AppForm.description), F.chat.type == ChatType.PRIVATE)
async def step_description(message: Message, state: FSMContext) -> None:
    t = (message.text or "").strip()
    if not (3 <= len(t) <= MAX_DESCRIPTION_LEN):
        await message.answer(texts.BAD_DESCRIPTION)
        return
    await state.update_data(description=t)
    await _go_to_field(message, state, next_field("description"))


# ─────────────── Предпросмотр ───────────────

async def _finish_form(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    text = texts.PREVIEW_HEADER + "\n\n" + format_application_from_dict(data)
    await state.set_state(AppForm.preview)
    await message.answer(text, reply_markup=kb.preview_keyboard())


# ─────────────── Шаг: фото ───────────────

@router.message(StateFilter(AppForm.photo), F.chat.type == ChatType.PRIVATE, F.photo)
async def step_photo_photo(message: Message) -> None:
    await message.answer(texts.PHOTO_AS_PHOTO_HINT)


@router.message(StateFilter(AppForm.photo), F.chat.type == ChatType.PRIVATE, F.document)
async def step_photo_document(message: Message, state: FSMContext) -> None:
    doc = message.document
    if (doc.file_size or 0) > MAX_FILE_SIZE:
        await message.answer(texts.PHOTO_TOO_BIG)
        return

    lock = _lock_for(message.from_user.id)

    async with lock:
        if await state.get_state() != AppForm.photo.state:
            return
        data = await state.get_data()
        files = list(data.get("photo_files") or [])
        if len(files) >= MAX_PHOTO_FILES:
            too_many = True
        else:
            files.append({
                "file_id": doc.file_id,
                "size": doc.file_size or 0,
                "mime": doc.mime_type or "",
                "name": doc.file_name or "",
            })
            await state.update_data(photo_files=files, photo_link=None)
            too_many = False
            my_count = len(files)

    if too_many:
        await message.answer(texts.PHOTO_TOO_MANY_FILES)
        return

    await asyncio.sleep(PHOTO_DEBOUNCE_SEC)

    async with lock:
        if await state.get_state() != AppForm.photo.state:
            return
        data = await state.get_data()
        if len(data.get("photo_files") or []) != my_count:
            return

    await _finish_form(message, state)


@router.message(StateFilter(AppForm.photo), F.chat.type == ChatType.PRIVATE, F.text)
async def step_photo_link(message: Message, state: FSMContext) -> None:
    url = (message.text or "").strip()
    if not is_allowed_link(url, ALLOWED_LINK_DOMAINS):
        await message.answer(texts.BAD_LINK)
        return
    await state.update_data(photo_files=[], photo_link=url)
    await _finish_form(message, state)


@router.message(StateFilter(AppForm.photo), F.chat.type == ChatType.PRIVATE)
async def step_photo_other(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    count = len(data.get("photo_files") or [])
    if count:
        await message.answer(
            texts.PHOTO_EDIT_PROMPT.format(count=count),
            reply_markup=kb.photo_edit_keyboard(),
        )
    else:
        await message.answer(texts.PHOTO_HINT)


# ─────────────── Кнопки предпросмотра ───────────────

@router.callback_query(StateFilter(AppForm.preview), F.data == "app_send")
async def cb_send(cb: CallbackQuery, state: FSMContext) -> None:
    if not await db.is_accepting_applications():
        await cb.answer(texts.APPLICATIONS_CLOSED, show_alert=True)
        await state.clear()
        return
    data = await state.get_data()

    # Проверяем только активные поля
    required = [f for f in ("name", "city") if FIELD_FLAGS[f]]
    for f in required:
        if not data.get(f):
            await cb.answer("Данные потеряны, начните заново.", show_alert=True)
            await state.clear()
            return

    if not (data.get("photo_files") or data.get("photo_link")):
        await cb.answer("Не приложено фото", show_alert=True)
        return

    app_id = await db.create_application(data)
    await state.clear()

    await cb.message.edit_text(
        texts.SENT, reply_markup=kb.user_cancel_button(app_id),
    )
    await cb.answer()

    app = await db.get_application(app_id)
    await send_application_to_photographer(cb.bot, app)
    await log_event(
        cb.bot,
        f"#new_application {app_id} | {esc(app.get('name') or '')} | "
        f"{esc(app.get('city') or '')} | user={app['user_id']}",
    )


@router.callback_query(StateFilter(AppForm.preview), F.data == "app_cancel")
async def cb_cancel(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.message.edit_text(texts.CANCELLED)
    await cb.answer()


@router.callback_query(StateFilter(AppForm.preview), F.data == "app_restart")
async def cb_restart(cb: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(
        name=None, age=None, city=None, links=None,
        description=None,
        photo_files=[], photo_link=None,
    )
    await cb.answer()
    await _go_to_field(cb.message, state, first_field())


@router.callback_query(F.data == "app_change_photos")
async def cb_change_photos(cb: CallbackQuery, state: FSMContext) -> None:
    if await state.get_state() != AppForm.preview.state:
        await cb.answer("Уже не на шаге предпросмотра", show_alert=False)
        return
    await state.set_state(AppForm.photo)
    data = await state.get_data()
    count = len(data.get("photo_files") or [])
    if count:
        await cb.message.edit_text(
            texts.PHOTO_EDIT_PROMPT.format(count=count),
            reply_markup=kb.photo_edit_keyboard(),
        )
    else:
        await cb.message.edit_text(texts.ASK_PHOTO)
    await cb.answer()


@router.callback_query(F.data == "photo_done")
async def cb_photo_done(cb: CallbackQuery, state: FSMContext) -> None:
    if await state.get_state() != AppForm.photo.state:
        await cb.answer("Уже показан предпросмотр", show_alert=False)
        return
    data = await state.get_data()
    if not (data.get("photo_files") or data.get("photo_link")):
        await cb.answer(
            "Приложите хотя бы один файл или ссылку", show_alert=True,
        )
        return
    await cb.answer()
    await _finish_form(cb.message, state)


# ─────────────── Отзыв заявки ───────────────

@router.callback_query(F.data.startswith("user_cancel:"))
async def cb_user_cancel(cb: CallbackQuery, bot: Bot) -> None:
    try:
        app_id = int(cb.data.split(":", 1)[1])
    except (ValueError, IndexError):
        await cb.answer("Некорректная заявка", show_alert=True)
        return

    app = await db.get_application(app_id)
    if not app or app["user_id"] != cb.from_user.id:
        await cb.answer("Заявка не найдена", show_alert=True)
        return

    if app["status"] != "pending_photographer":
        await cb.answer(texts.CANCEL_USER_NOT_ALLOWED, show_alert=True)
        return

    old_status = await db.cancel_application_atomic(
        app_id, allowed=("pending_photographer",),
    )
    if not old_status:
        await cb.answer(texts.CANCEL_USER_NOT_ALLOWED, show_alert=True)
        return

    await cb.answer("Заявка отозвана")
    await delete_photographer_messages(bot, app)
    await post_photographer_cancelled_notice(bot, app)

    try:
        await cb.message.edit_text(texts.CANCEL_USER_OK.format(id=app_id))
    except Exception:
        try:
            await bot.send_message(
                cb.from_user.id, texts.CANCEL_USER_OK.format(id=app_id),
            )
        except Exception:
            pass

    await log_event(
        bot,
        f"#cancelled {app_id} by user ({cb.from_user.id}, "
        f"{esc(cb.from_user.full_name)})",
    )


@router.message(F.chat.type == ChatType.PRIVATE)
async def fallback(message: Message) -> None:
    await message.answer(texts.FALLBACK)