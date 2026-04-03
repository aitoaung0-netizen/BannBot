import sqlite3
import datetime
import logging
import pytz
import re
import asyncio
from telegram import Update, ChatPermissions, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.helpers import mention_markdown
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes, CallbackQueryHandler

# Logging setup
logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)

TOKEN = '8428359915:AAH_JfD4QW_PJvfyKBGEkVz0PhZwfLpWeyY'

# --- Database Setup ---
def init_db():
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute('CREATE TABLE IF NOT EXISTS banned_items (chat_id INTEGER, item TEXT, PRIMARY KEY (chat_id, item))')
    c.execute('CREATE TABLE IF NOT EXISTS warns (user_id INTEGER, chat_id INTEGER, count INTEGER, PRIMARY KEY (user_id, chat_id))')
    conn.commit()
    conn.close()

# --- Helper Functions ---
async def is_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not update.effective_user: return False
    if update.effective_chat.type == "private": return True
    user = await context.bot.get_chat_member(update.effective_chat.id, update.effective_user.id)
    return user.status in ['creator', 'administrator']

async def delete_message_later(context: ContextTypes.DEFAULT_TYPE, chat_id: int, message_id: int, delay: int = 30):
    await asyncio.sleep(delay)
    try:
        await context.bot.delete_message(chat_id=chat_id, message_id=message_id)
    except: pass

# --- Rules & Welcome ---
RULES_TEXT = (
    "📜 **Group Rules | အုပ်စုစည်းကမ်းချက်များ**\n\n"
    "✅ **Languages:** All languages allowed.\n"
    "🚫 **No Forwards:** Manual forwarding is blocked.\n"
    "🚫 **No Spam:** Banned links/words are not allowed.\n"
    "🤝 **Respect:** Be kind to all members."
)

async def welcome_member(update: Update, context: ContextTypes.DEFAULT_TYPE):
    for member in update.message.new_chat_members:
        if member.id == context.bot.id: continue
        name = member.first_name
        mention = mention_markdown(member.id, name)
        keyboard = [[InlineKeyboardButton("📜 View Rules", callback_data='show_rules')]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        welcome_msg = await update.message.reply_text(
            f"👋 Welcome {mention}!\nPlease read the rules before chatting.",
            reply_markup=reply_markup, parse_mode='Markdown'
        )
        context.application.create_task(delete_message_later(context, update.effective_chat.id, welcome_msg.message_id, 60))

async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query.data == 'show_rules':
        await query.answer()
        rule_msg = await query.message.reply_text(RULES_TEXT, parse_mode='Markdown')
        context.application.create_task(delete_message_later(context, update.effective_chat.id, rule_msg.message_id, 45))

# --- Admin Commands ---
async def add_item(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update, context): return
    if not context.args: return
    item, cid = context.args[0].lower(), update.effective_chat.id
    conn = sqlite3.connect('bot_data.db'); c = conn.cursor()
    try:
        c.execute('INSERT INTO banned_items VALUES (?, ?)', (cid, item))
        conn.commit(); await update.message.reply_text(f"✅ Added '{item}' to blacklist.")
    except: await update.message.reply_text("Already exists.")
    conn.close()

async def del_item(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update, context): return
    if not context.args: return
    item, cid = context.args[0].lower(), update.effective_chat.id
    conn = sqlite3.connect('bot_data.db'); c = conn.cursor()
    c.execute('DELETE FROM banned_items WHERE chat_id=? AND item=?', (cid, item))
    conn.commit(); conn.close()
    await update.message.reply_text(f"🗑 Removed '{item}'.")

async def list_items(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update, context): return
    conn = sqlite3.connect('bot_data.db'); c = conn.cursor()
    c.execute('SELECT item FROM banned_items WHERE chat_id=?', (update.effective_chat.id,))
    items = [r[0] for r in c.fetchall()]; conn.close()
    await update.message.reply_text(f"🚫 **Banned:**\n" + "\n".join(items) if items else "List empty.")

async def unmute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update, context): return
    target = update.message.reply_to_message
    if not target: return
    uid, cid = target.from_user.id, update.effective_chat.id
    if uid == context.bot.id: return
    try:
        await context.bot.restrict_chat_member(cid, uid, permissions=ChatPermissions(can_send_messages=True, can_send_other_messages=True, can_add_web_page_previews=True))
        conn = sqlite3.connect('bot_data.db'); c = conn.cursor()
        c.execute('DELETE FROM warns WHERE user_id=? AND chat_id=?', (uid, cid))
        conn.commit(); conn.close()
        await update.message.reply_text(f"✅ Unmuted {target.from_user.first_name}.")
    except: pass

# --- Monitoring ---
async def monitor_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if not msg or not update.effective_user or msg.is_automatic_forward: return
    if await is_admin(update, context): return

    cid, uid, name = update.effective_chat.id, update.effective_user.id, update.effective_user.first_name
    should_delete, reason = False, ""

    if any([getattr(msg, a, None) for a in ['forward_date', 'forward_origin']]):
        should_delete, reason = True, "❌ Manual Forwarding (လက်ဆင့်ကမ်းစာ)"
    elif msg.text:
        conn = sqlite3.connect('bot_data.db'); c = conn.cursor()
        c.execute('SELECT item FROM banned_items WHERE chat_id=?', (cid,))
        banned = [r[0] for r in c.fetchall()]; conn.close()
        if any(i in msg.text.lower() for i in banned):
            should_delete, reason = True, "🚫 Banned Content (တားမြစ်စာသား)"

    if should_delete:
        try:
            await msg.delete()
            conn = sqlite3.connect('bot_data.db'); c = conn.cursor()
            c.execute('SELECT count FROM warns WHERE user_id=? AND chat_id=?', (uid, cid))
            row = c.fetchone(); count = (row[0] + 1) if row else 1
            mention = mention_markdown(uid, name)
            header = f"Hey {mention}, message removed.\nReason: {reason}\n\n"
            
            if count == 1:
                txt = header + "⚠️ **[1st Warning]**\n🛑 Next: **10 Mins Mute**."
                c.execute('INSERT OR REPLACE INTO warns VALUES (?, ?, ?)', (uid, cid, count))
            elif count == 2:
                until = (datetime.datetime.now(pytz.UTC) + datetime.timedelta(minutes=10))
                await context.bot.restrict_chat_member(cid, uid, permissions=ChatPermissions(can_send_messages=False), until_date=until)
                txt = header + "🔇 **[2nd Warning]**\nPenalty: **10 Mins Mute**.\n🛑 Next: **1 Hour Mute**."
                c.execute('INSERT OR REPLACE INTO warns VALUES (?, ?, ?)', (uid, cid, count))
            else:
                until = (datetime.datetime.now(pytz.UTC) + datetime.timedelta(hours=1))
                await context.bot.restrict_chat_member(cid, uid, permissions=ChatPermissions(can_send_messages=False), until_date=until)
                txt = header + "🚫 **[Final Warning]**\nPenalty: **1 Hour Mute**.\n🔄 History Reset."
                c.execute('DELETE FROM warns WHERE user_id=? AND chat_id=?', (uid, cid))
            
            warn_msg = await context.bot.send_message(cid, txt, parse_mode='Markdown')
            conn.commit(); conn.close()
            context.application.create_task(delete_message_later(context, cid, warn_msg.message_id, 30))
        except: pass

def main():
    init_db()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", lambda u, c: u.message.reply_text("🛡 Security Bot Final Online!")))
    app.add_handler(CommandHandler(["rule", "rules"], lambda u, c: u.message.reply_text(RULES_TEXT, parse_mode='Markdown')))
    app.add_handler(CommandHandler("add", add_item))
    app.add_handler(CommandHandler("del", del_item))
    app.add_handler(CommandHandler("list", list_items))
    app.add_handler(CommandHandler("unmute", unmute))
    app.add_handler(CallbackQueryHandler(button_callback))
    app.add_handler(MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, welcome_member))
    app.add_handler(MessageHandler(filters.ALL & (~filters.COMMAND), monitor_messages))
    print("Security Bot Ultimate Online...")
    app.run_polling()

if __name__ == '__main__': main()
