
import os
import logging

import httpx
from telegram import (
    Update,
    ReplyKeyboardMarkup,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
logger = logging.getLogger("wolfgram-bot")

BOT_TOKEN = os.getenv("WOLFGRAM_BOT_TOKEN")
WEBHOOK_PATH = os.getenv("WOLFGRAM_WEBHOOK_PATH")
WEBHOOK_SECRET = os.getenv("WOLFGRAM_WEBHOOK_SECRET")
API_URL = os.getenv("WOLFGRAM_API_URL", "").rstrip("/")
INTERNAL_SECRET = os.getenv("WOLFGRAM_INTERNAL_SECRET")

PORT = int(os.getenv("PORT", "10000"))
EXTERNAL_URL = os.getenv("RENDER_EXTERNAL_URL")


def make_menu(has_number=False):
    number_button = (
        "📱 Мои номера" if has_number
        else "📱 Получить номер"
    )

    return ReplyKeyboardMarkup(
        [
            [number_button],
            ["🛒 Магазин", "⚙️ Настройки"],
        ],
        resize_keyboard=True,
    )


async def api_my_number(telegram_id):
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(
            f"{API_URL}/internal/numbers/my",
            headers={
                "X-Wolfgram-Secret": INTERNAL_SECRET
            },
            params={
                "telegram_id": telegram_id
            },
        )

    response.raise_for_status()
    return response.json()


async def api_issue_number(telegram_id, country):
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.post(
            f"{API_URL}/internal/numbers/issue",
            headers={
                "X-Wolfgram-Secret": INTERNAL_SECRET
            },
            json={
                "telegram_id": telegram_id,
                "country": country,
            },
        )

    response.raise_for_status()
    return response.json()


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        result = await api_my_number(update.effective_user.id)
        has_number = result.get("status") == "found"

        await update.message.reply_text(
            "🐺 Добро пожаловать в WolfGram!\n\n"
            "Выбери нужный раздел:",
            reply_markup=make_menu(has_number),
        )

    except Exception:
        logger.exception("Could not check user's number")

        await update.message.reply_text(
            "🐺 Добро пожаловать в WolfGram!\n\n"
            "Сервер временно недоступен. Попробуй позже.",
            reply_markup=make_menu(False),
        )


async def get_number(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        result = await api_my_number(update.effective_user.id)

        if result.get("status") == "found":
            await update.message.reply_text(
                f"📱 Твой номер WolfGram:\n\n"
                f"{result['phone']}\n\n"
                "Новый номер получить нельзя.",
                reply_markup=make_menu(True),
            )
            return

        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "🇷🇺 +7",
                    callback_data="country:+7"
                ),
                InlineKeyboardButton(
                    "🇺🇦 +380",
                    callback_data="country:+380"
                ),
            ]
        ])

        await update.message.reply_text(
            "Выбери префикс своего номера WolfGram:",
            reply_markup=keyboard,
        )

    except Exception:
        logger.exception("Could not check number before issuing")

        await update.message.reply_text(
            "⚠️ Сервер временно недоступен. Попробуй позже."
        )


async def my_numbers(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        result = await api_my_number(update.effective_user.id)

        if result.get("status") != "found":
            await update.message.reply_text(
                "У тебя пока нет номера WolfGram.",
                reply_markup=make_menu(False),
            )
            return

        await update.message.reply_text(
            "🐺 Твой номер WolfGram:\n\n"
            f"📱 {result['phone']}\n\n"
            "Это твой постоянный внутренний номер.",
            reply_markup=make_menu(True),
        )

    except Exception:
        logger.exception("Could not retrieve user's number")

        await update.message.reply_text(
            "⚠️ Не удалось загрузить номер. Попробуй позже."
        )


async def country_selected(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    query = update.callback_query
    await query.answer()

    country = query.data.split(":", 1)[1]
    telegram_id = query.from_user.id

    if country not in ["+7", "+380"]:
        await query.edit_message_text("❌ Неверный префикс.")
        return

    try:
        result = await api_issue_number(telegram_id, country)

        phone = result["phone"]

        await query.edit_message_text(
            "🐺 Твой номер WolfGram:\n\n"
            f"📱 {phone}\n\n"
            "Это внутренний идентификатор WolfGram, "
            "а не настоящий телефонный номер."
        )

        await query.message.reply_text(
            "Теперь твой номер сохранён. Повторно получать его нельзя.",
            reply_markup=make_menu(True),
        )

    except httpx.HTTPStatusError as error:
        logger.error(
            "WolfGram API error: HTTP %s",
            error.response.status_code
        )

        await query.message.reply_text(
            "⚠️ Не удалось получить номер. Попробуй позже."
        )

    except Exception:
        logger.exception("Could not issue WolfGram number")

        await query.message.reply_text(
            "⚠️ Сервер временно недоступен. Попробуй позже."
        )


async def handle_menu(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    message = update.message.text

    if message == "📱 Получить номер":
        await get_number(update, context)

    elif message == "📱 Мои номера":
        await my_numbers(update, context)

    elif message == "🛒 Магазин":
        await update.message.reply_text(
            "🛒 Магазин WolfGram скоро откроется!",
        )

    elif message == "⚙️ Настройки":
        await update.message.reply_text(
            "⚙️ Настройки WolfGram скоро появятся.",
        )


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"Твой Telegram ID: {update.effective_user.id}"
    )


def main():
    required = [
        BOT_TOKEN,
        WEBHOOK_PATH,
        WEBHOOK_SECRET,
        EXTERNAL_URL,
        API_URL,
        INTERNAL_SECRET,
    ]

    if not all(required):
        raise RuntimeError(
            "Не заданы обязательные переменные окружения"
        )

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("myid", myid))

    app.add_handler(
        CallbackQueryHandler(
            country_selected,
            pattern=r"^country:\+(7|380)$"
        )
    )

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            handle_menu
        )
    )

    logger.info("Запуск WolfGram через webhook")

    app.run_webhook(
        listen="0.0.0.0",
        port=PORT,
        url_path=WEBHOOK_PATH,
        webhook_url=f"{EXTERNAL_URL}/{WEBHOOK_PATH}",
        secret_token=WEBHOOK_SECRET,
        drop_pending_updates=True,
    )


if __name__ == "__main__":
    main()
