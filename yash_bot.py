#!/usr/bin/env python3
"""
YASH Telegram Bot - Remote file and script runner via Telegram.
"""
import os
import sys
import asyncio
import subprocess
from pathlib import Path
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes

TOKEN = os.environ.get("BOT_TOKEN", "").strip()
DATA_DIR = Path(os.environ.get("YASH_DATA_DIR", Path.home() / "yash_data"))
FILES_DIR = DATA_DIR / "yash_files"
FILES_DIR.mkdir(parents=True, exist_ok=True)

OWNER_ID = None

def is_owner(update: Update) -> bool:
    global OWNER_ID
    user_id = update.effective_user.id
    if OWNER_ID is None:
        OWNER_ID = user_id
    return user_id == OWNER_ID

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global OWNER_ID
    if OWNER_ID is None:
        OWNER_ID = update.effective_user.id
    
    if not is_owner(update):
        await update.message.reply_text("Unauthorized.")
        return

    await update.message.reply_text(
        "🤖 YASH Bot Connected!\n\n"
        "Commands:\n"
        "/ls - List files\n"
        "/cat <file> - View file\n"
        "/run <file.py> - Run python script\n"
        "/rm <file> - Delete file"
    )

async def ls_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update): return
    files = [f.name for f in FILES_DIR.iterdir() if f.is_file()]
    if not files:
        await update.message.reply_text("Files folder is empty.")
        return
    await update.message.reply_text("📁 Files:\n" + "\n".join(files))

async def cat_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update): return
    if not context.args:
        await update.message.reply_text("Usage: /cat <filename>")
        return
    filename = context.args[0]
    file_path = FILES_DIR / filename
    if not file_path.is_file():
        await update.message.reply_text("File not found.")
        return
    try:
        content = file_path.read_text(encoding="utf-8")
        if len(content) > 4000:
            content = content[:4000] + "\n...[Truncated]"
        await update.message.reply_text(f"📄 {filename}:\n\n{content}")
    except Exception as e:
        await update.message.reply_text(f"Error reading file: {e}")

async def run_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update): return
    if not context.args:
        await update.message.reply_text("Usage: /run <file.py>")
        return
    filename = context.args[0]
    file_path = FILES_DIR / filename
    if not file_path.is_file():
        await update.message.reply_text("Python file not found.")
        return
    
    await update.message.reply_text(f"▶ Running {filename}...")
    try:
        result = subprocess.run(
            [sys.executable, str(file_path)],
            cwd=str(FILES_DIR),
            capture_output=True,
            text=True,
            timeout=15
        )
        output = result.stdout + result.stderr
        if not output.strip():
            output = "[Script executed with no output]"
        if len(output) > 4000:
            output = output[:4000] + "\n...[Truncated]"
        await update.message.reply_text(f"Output:\n{output}")
    except subprocess.TimeoutExpired:
        await update.message.reply_text("❌ Execution timed out (limit 15s).")
    except Exception as e:
        await update.message.reply_text(f"❌ Error: {e}")

async def rm_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update): return
    if not context.args:
        await update.message.reply_text("Usage: /rm <filename>")
        return
    filename = context.args[0]
    file_path = FILES_DIR / filename
    if not file_path.is_file():
        await update.message.reply_text("File not found.")
        return
    file_path.unlink()
    await update.message.reply_text(f"🗑 Deleted: {filename}")

def main():
    if not TOKEN:
        print("Error: BOT_TOKEN environment variable is missing.")
        return
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("ls", ls_command))
    app.add_handler(CommandHandler("cat", cat_command))
    app.add_handler(CommandHandler("run", run_command))
    app.add_handler(CommandHandler("rm", rm_command))
    
    print("Telegram bot polling started...")
    
    # Event loop fix for Python 3.10+ / 3.14
    try:
        asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
    app.run_polling()

if __name__ == "__main__":
    main()
