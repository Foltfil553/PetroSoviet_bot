"""Inline-клавиатуры."""
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton


def start_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📝 Подать заявку", callback_data="new_app")],
    ])


def skip_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Не указывать", callback_data="skip")],
    ])


def preview_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Отправить фотографу", callback_data="app_send")],
        [InlineKeyboardButton(text="📎 Изменить фото", callback_data="app_change_photos")],
        [InlineKeyboardButton(text="✏️ Заполнить заново", callback_data="app_restart")],
        [InlineKeyboardButton(text="❌ Отменить", callback_data="app_cancel")],
    ])


def photographer_keyboard(app_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Одобрить", callback_data=f"approve:{app_id}")],
        [InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject:{app_id}")],
    ])


def voting_keyboard(app_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="👍 За", callback_data=f"vote_yes:{app_id}"),
            InlineKeyboardButton(text="👎 Против", callback_data=f"vote_no:{app_id}"),
        ],
    ])


def confirm_broadcast() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Отправить", callback_data="bcast_yes"),
         InlineKeyboardButton(text="❌ Отмена", callback_data="bcast_no")],
    ])


def confirm_reset() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🗑 Да, удалить всё", callback_data="reset_yes"),
         InlineKeyboardButton(text="❌ Отмена", callback_data="reset_no")],
    ])


def user_cancel_button(app_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="❌ Отозвать заявку",
            callback_data=f"user_cancel:{app_id}",
        )],
    ])


def admin_cancel_confirm(app_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="⚠️ Да, отменить",
                callback_data=f"admin_cancel_yes:{app_id}",
            ),
            InlineKeyboardButton(
                text="❌ Нет",
                callback_data=f"admin_cancel_no:{app_id}",
            ),
        ],
    ])


def admin_close_apps_confirm() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔒 Закрыть приём", callback_data="close_apps_yes"),
         InlineKeyboardButton(text="❌ Отмена", callback_data="close_apps_no")],
    ])


def admin_close_voting_confirm() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏁 Закрыть голосование", callback_data="close_voting_yes"),
         InlineKeyboardButton(text="❌ Отмена", callback_data="close_voting_no")],
    ])


def photo_edit_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Готово (к предпросмотру)", callback_data="photo_done")],
    ])


def admin_main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="📊 Статистика", callback_data="admin_stats"),
            InlineKeyboardButton(text="🏥 Пинг", callback_data="admin_ping"),
        ],
        [
            InlineKeyboardButton(text="📋 Список заявок", callback_data="admin_list_menu"),
            InlineKeyboardButton(text="📤 Экспорт CSV", callback_data="admin_export"),
        ],
        [InlineKeyboardButton(text="📢 Рассылка", callback_data="admin_broadcast_btn")],
        [
            InlineKeyboardButton(text="🔒 Приём заявок", callback_data="admin_close_apps_btn"),
            InlineKeyboardButton(text="🏁 Закрыть голосование", callback_data="admin_close_voting_btn"),
        ],
        [InlineKeyboardButton(text="🚫 Отменить заявку по ID", callback_data="admin_cancel_btn")],
        [InlineKeyboardButton(text="🔄 Сброс БД", callback_data="admin_reset_btn")],
    ])


def admin_list_submenu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🕐 У фотографа", callback_data="admin_list_status:pending_photographer")],
        [InlineKeyboardButton(text="❌ Отклонена", callback_data="admin_list_status:rejected")],
        [InlineKeyboardButton(text="✅ Одобрена фотографом", callback_data="admin_list_status:approved")],
        [InlineKeyboardButton(text="🗳 Голосование", callback_data="admin_list_status:voting")],
        [InlineKeyboardButton(text="🏁 Завершена", callback_data="admin_list_status:finished")],
        [InlineKeyboardButton(text="🚫 Отменена", callback_data="admin_list_status:cancelled")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="admin_main_menu")],
    ])


def admin_back_to_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="◀️ Назад", callback_data="admin_main_menu")],
    ])