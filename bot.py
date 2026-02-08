import logging
import requests
import random
import string
import asyncio
import time
import math
import os

from telegram import (
    Update,
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ---------------- CONFIG ----------------
BOT_TOKEN = os.getenv("8331667464:AAH2hkwR18D-yHNE1OCMNm12MdzUbm7OUpo")  # ✅ FIXED
ADMIN_ID = 6582969543
API_BASE = "https://api.cavira.vip"

if not BOT_TOKEN:
    raise RuntimeError("8331667464:AAH2hkwR18D-yHNE1OCMNm12MdzUbm7OUpo")

ALLOWED_USERS = {ADMIN_ID}

# ---------------- LOGGING ----------------
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# ---------------- GLOBAL DATA ----------------
accounts_queue = []
active_sessions = {}
monitored_numbers = {}

# ---------------- HELPERS ----------------
def generate_uuid(length=17):
    return "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(length))

def get_headers(token=""):
    return {
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0",
        "Origin": "https://cavira.vip",
        "Referer": "https://cavira.vip/",
        "x-token": token or "",
    }

def is_allowed(user_id: int):
    return user_id in ALLOWED_USERS

def format_duration(seconds):
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}h {m}m"

async def http_post(url, **kwargs):
    return await asyncio.to_thread(requests.post, url, **kwargs)

async def http_get(url, **kwargs):
    return await asyncio.to_thread(requests.get, url, **kwargs)

# ---------------- BOT HANDLERS ----------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        await update.message.reply_text("⛔ Access denied.")
        return

    keyboard = [
        [KeyboardButton("📂 Upload Account File"), KeyboardButton("📊 Status")],
        [KeyboardButton("🆔 Add User Access")],
    ]
    await update.message.reply_text(
        "👋 **Welcome Admin**",
        reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True),
        parse_mode="Markdown",
    )

    if not context.bot_data.get("monitor_started"):
        context.bot_data["monitor_started"] = True
        asyncio.create_task(monitor_accounts_loop(context.bot))

# ---------------- STATUS ----------------
async def show_status_page(update: Update, page=0):
    items = list(monitored_numbers.items())
    if not items:
        await update.message.reply_text("📭 No monitored numbers.")
        return

    per_page = 10
    total_pages = math.ceil(len(items) / per_page)
    page_items = items[page * per_page : (page + 1) * per_page]

    now = time.time()
    text = f"📊 **Status Page {page+1}/{total_pages}**\n\n"
    for i, (phone, info) in enumerate(page_items, start=1):
        text += f"{i}. `{phone}` | `{info['email']}` | `{format_duration(now-info['linked_at'])}`\n"

    buttons = []
    if page > 0:
        buttons.append(InlineKeyboardButton("⬅ Prev", callback_data=f"prev_{page}"))
    if page + 1 < total_pages:
        buttons.append(InlineKeyboardButton("Next ➡", callback_data=f"next_{page}"))

    await update.message.reply_text(
        text,
        reply_markup=InlineKeyboardMarkup([buttons]) if buttons else None,
        parse_mode="Markdown",
    )

async def status_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()

    page = int(q.data.split("_")[1])
    if q.data.startswith("next"):
        await show_status_page(update, page + 1)
    else:
        await show_status_page(update, page - 1)

# ---------------- FILE HANDLER ----------------
async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        return

    file = await update.message.document.get_file()
    data = (await file.download_as_bytearray()).decode()

    accounts_queue.clear()
    temp = None
    for line in data.splitlines():
        line = line.strip()
        if not line:
            continue
        if temp is None:
            temp = line
        else:
            accounts_queue.append({"email": temp, "password": line})
            temp = None

    await update.message.reply_text(f"✅ Loaded {len(accounts_queue)} accounts")
    await process_next_account(update, context)

# ---------------- PROCESS ----------------
async def process_next_account(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not accounts_queue:
        await update.message.reply_text("🏁 Done")
        return

    acc = accounts_queue.pop(0)
    msg = await update.message.reply_text(f"🔄 Logging in `{acc['email']}`", parse_mode="Markdown")

    try:
        r = await http_post(
            f"{API_BASE}/h5/taskBase/login",
            json=acc,
            headers=get_headers(),
        )
        data = r.json()
        if data.get("code") != 0:
            await msg.edit_text("❌ Login failed")
            await process_next_account(update, context)
            return

        token = data["data"]["token"]
        active_sessions[acc["email"]] = {
            "password": acc["password"],
            "token": token,
            "start_time": time.time(),
        }
        context.user_data["current_email"] = acc["email"]
        context.user_data["waiting_for_phone"] = True

        await msg.edit_text("📱 Send phone number")

    except Exception as e:
        await msg.edit_text(f"⚠ Error `{e}`")
        await process_next_account(update, context)

# ---------------- MONITOR LOOP ----------------
async def monitor_accounts_loop(bot):
    while True:
        await asyncio.sleep(300)
        for email, session in list(active_sessions.items()):
            try:
                r = await http_post(
                    f"{API_BASE}/h5/taskBase/login",
                    json={"email": email, "password": session["password"]},
                    headers=get_headers(),
                )
                data = r.json()
                if data.get("code") == 0:
                    active_sessions[email]["token"] = data["data"]["token"]
            except Exception as e:
                logger.error(e)

# ---------------- MAIN ----------------
def main():
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.Document.TEXT, handle_document))
    app.add_handler(CallbackQueryHandler(status_callback))
    app.add_handler(MessageHandler(filters.TEXT, lambda u, c: None))

    app.run_polling()

if __name__ == "__main__":
    main()