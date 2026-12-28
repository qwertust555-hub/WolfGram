
import os
import logging

import httpx
from telegram import (
    Update,
    ReplyKeyboardMarkup,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    PreCheckoutQueryHandler,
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

STORE_PRODUCTS = {
    "888_long": ("📱 Длинный номер +888", 25),
    "888_short": ("📱 Короткий номер +888", 40),
    "number_1": ("🇺🇸 Номер +1 (США)", 8),
    "skam": ("🚨 Метка SKAM", 15),
    "major": ("👑 Метка MAJOR", 25),
    "custom_7": ("✨ Свой номер +7", 25),
    "custom_380": ("✨ Свой номер +380", 25),
}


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


def store_keyboard():
    buttons = []
    for code, (name, price) in STORE_PRODUCTS.items():
        buttons.append([
            InlineKeyboardButton(
                f"{name} — {price} ⭐",
                callback_data=f"store:{code}"
            )
        ])
    return InlineKeyboardMarkup(buttons)


async def api_get(path, telegram_id):
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(
            f"{API_URL}{path}",
            headers={"X-Wolfgram-Secret": INTERNAL_SECRET},
            params={"telegram_id": telegram_id},
        )
    response.raise_for_status()
    return response.json()


async def api_post(path, data):
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            f"{API_URL}{path}",
            headers={"X-Wolfgram-Secret": INTERNAL_SECRET},
            json=data,
        )
    response.raise_for_status()
    return response.json()


async def api_my_number(telegram_id):
    return await api_get(
        "/internal/numbers/my",
        telegram_id,
    )


async def api_issue_number(telegram_id, country):
    return await api_post(
        "/internal/numbers/issue",
        {
            "telegram_id": telegram_id,
            "country": country,
        },
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("waiting_custom_product", None)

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
                "📱 Твой номер WolfGram:\n\n"
                f"{result['phone']}\n\n"
                "Новый номер получить нельзя.",
                reply_markup=make_menu(True),
            )
            return

        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("🇷🇺 +7", callback_data="country:+7"),
                InlineKeyboardButton("🇺🇦 +380", callback_data="country:+380"),
            ]
        ])

        await update.message.reply_text(
            "Выбери префикс своего номера WolfGram:",
            reply_markup=keyboard,
        )

    except Exception:
        logger.exception("Could not check number")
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
        logger.exception("Could not retrieve number")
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

    except Exception:
        logger.exception("Could not issue number")
        await query.message.reply_text(
            "⚠️ Не удалось получить номер. Попробуй позже."
        )


async def open_store(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("waiting_custom_product", None)

    await update.message.reply_text(
        "🐺 МАГАЗИН WOLFGRAM\n\n"
        "Выбери товар:\n\n"
        "⭐ Оплата через Telegram Stars.",
        reply_markup=store_keyboard(),
    )


async def create_invoice(
    chat_id,
    telegram_id,
    product_code,
    context,
    custom_phone=None,
):
    name, price = STORE_PRODUCTS[product_code]

    order_data = {
        "telegram_id": telegram_id,
        "product_code": product_code,
    }

    if custom_phone:
        order_data["custom_phone"] = custom_phone

    order = await api_post(
        "/internal/store/orders",
        order_data,
    )

    order_id = order["order_id"]

    payload = f"wg:{order_id}:{telegram_id}:{product_code}"

    await context.bot.send_invoice(
        chat_id=chat_id,
        title=name[:32],
        description=(
            "Покупка внутреннего товара WolfGram. "
            "Оплата Telegram Stars."
        ),
        payload=payload,
        provider_token="",
        currency="XTR",
        prices=[
            LabeledPrice(
                label=name,
                amount=price,
            )
        ],
    )


async def store_item(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    query = update.callback_query
    await query.answer()

    code = query.data.split(":", 1)[1]
    product = STORE_PRODUCTS.get(code)

    if not product:
        await query.edit_message_text("❌ Товар не найден.")
        return

    name, price = product

    if code in ("custom_7", "custom_380"):
        context.user_data["waiting_custom_product"] = code

        prefix = "+7" if code == "custom_7" else "+380"

        await query.edit_message_text(
            f"{name}\n\n"
            f"Введи желаемый номер, начиная с {prefix}.\n\n"
            "Это будет внутренний идентификатор WolfGram."
        )
        return

    try:
        await query.edit_message_text(
            f"{name}\n\n"
            f"Цена: {price} ⭐\n\n"
            "Сейчас создаю счёт на оплату..."
        )

        await create_invoice(
            query.message.chat_id,
            query.from_user.id,
            code,
            context,
        )

    except Exception:
        logger.exception("Could not create store invoice")
        await query.message.reply_text(
            "⚠️ Не удалось создать счёт. Попробуй позже."
        )


async def custom_number_message(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    code = context.user_data.get("waiting_custom_product")

    if not code:
        return False

    phone = update.message.text.strip()
    prefix = "+7" if code == "custom_7" else "+380"
    expected_length = 12 if prefix == "+7" else 13

    if (
        not phone.startswith(prefix)
        or not phone[1:].isdigit()
        or len(phone) != expected_length
    ):
        await update.message.reply_text(
            f"❌ Неверный формат.\n"
            f"Введи номер с префиксом {prefix} и нужным количеством цифр."
        )
        return True

    context.user_data.pop("waiting_custom_product", None)

    try:
        await create_invoice(
            update.effective_chat.id,
            update.effective_user.id,
            code,
            context,
            custom_phone=phone,
        )

    except httpx.HTTPStatusError as error:
        if error.response.status_code == 409:
            await update.message.reply_text(
                "❌ Этот номер уже занят в WolfGram. "
                "Попробуй другой."
            )
        else:
            logger.exception("Custom number order failed")
            await update.message.reply_text(
                "⚠️ Не удалось создать заказ. Попробуй позже."
            )

    except Exception:
        logger.exception("Custom number invoice failed")
        await update.message.reply_text(
            "⚠️ Не удалось создать счёт. Попробуй позже."
        )

    return True


async def precheckout(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    query = update.pre_checkout_query

    try:
        parts = query.invoice_payload.split(":")

        if len(parts) != 4 or parts[0] != "wg":
            await query.answer(
                ok=False,
                error_message="Неверный заказ. Создай новый счёт.",
            )
            return

        order_id = int(parts[1])
        owner_id = int(parts[2])
        product_code = parts[3]

        product = STORE_PRODUCTS.get(product_code)

        valid = (
            product is not None
            and owner_id == query.from_user.id
            and query.currency == "XTR"
            and query.total_amount == product[1]
            and order_id > 0
        )

        if not valid:
            await query.answer(
                ok=False,
                error_message="Данные оплаты не совпадают с заказом.",
            )
            return

        await query.answer(ok=True)

    except Exception:
        logger.exception("Pre-checkout validation failed")
        await query.answer(
            ok=False,
            error_message="Не удалось проверить заказ. Попробуй снова.",
        )


async def successful_payment(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    payment = update.message.successful_payment
    telegram_id = update.effective_user.id

    try:
        parts = payment.invoice_payload.split(":")

        if len(parts) != 4 or parts[0] != "wg":
            raise ValueError("Invalid payment payload")

        order_id = int(parts[1])
        owner_id = int(parts[2])
        product_code = parts[3]

        product = STORE_PRODUCTS.get(product_code)

        if (
            owner_id != telegram_id
            or product is None
            or payment.currency != "XTR"
            or payment.total_amount != product[1]
        ):
            raise ValueError("Payment data mismatch")

        result = await api_post(
            "/internal/store/confirm-payment",
            {
                "order_id": order_id,
                "telegram_id": telegram_id,
                "currency": payment.currency,
                "total_amount": payment.total_amount,
                "telegram_payment_charge_id":
                    payment.telegram_payment_charge_id,
            },
        )

        name = product[0]
        phone = result.get("phone")

        if phone:
            message = (
                "🎉 ОПЛАТА УСПЕШНА!\n\n"
                f"Товар: {name}\n\n"
                f"📱 Твой номер WolfGram:\n{phone}\n\n"
                "Номер закреплён за твоим аккаунтом."
            )
        else:
            message = (
                "🎉 ОПЛАТА УСПЕШНА!\n\n"
                f"Товар: {name}\n\n"
                "Покупка закреплена за твоим Telegram ID."
            )

        await update.message.reply_text(message)

    except Exception:
        logger.exception("Payment delivery failed")

        await update.message.reply_text(
            "✅ Telegram подтвердил оплату.\n\n"
            "⚠️ Автоматическая выдача временно задерживается. "
            "Не оплачивай заказ повторно. "
            "Сохрани это сообщение — покупку нужно будет восстановить."
        )


async def handle_menu(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    if await custom_number_message(update, context):
        return

    message = update.message.text

    if message == "📱 Получить номер":
        await get_number(update, context)

    elif message == "📱 Мои номера":
        await my_numbers(update, context)

    elif message == "🛒 Магазин":
        await open_store(update, context)

    elif message == "⚙️ Настройки":
        await update.message.reply_text(
            "⚙️ Настройки WolfGram скоро появятся."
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
        CallbackQueryHandler(
            store_item,
            pattern=r"^store:(888_long|888_short|number_1|skam|major|custom_7|custom_380)$"
        )
    )

    app.add_handler(
        PreCheckoutQueryHandler(precheckout)
    )

    app.add_handler(
        MessageHandler(
            filters.SUCCESSFUL_PAYMENT,
            successful_payment,
        )
    )

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            handle_menu,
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
