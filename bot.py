#!/usr/bin/env python3
"""
Telegram Bot – Decompile APK → ZIP  |  Recompile ZIP (decompiled folder) → APK
Supports files up to 500 MB (Telegram's practical limit is 50 MB – use with caution)
"""

import os
import shutil
import subprocess
import zipfile
from pathlib import Path
from threading import Thread

import requests
from flask import Flask, jsonify
from telegram import Update
from telegram.ext import (
    Application, CommandHandler, MessageHandler, filters, ContextTypes
)

# ==================== CONFIG ====================
TOKEN = "8597722147:AAFCoswkWL6ViGwlR-OcskkPM7Yv_XI3rgM"

APKTOOL_JAR = Path("apktool.jar")
TIMEOUT = 1800                     # 30 minutes for large APKs (500 MB)
MAX_FILE_SIZE = 500 * 1024 * 1024  # 500 MB

# ==================== UTILITIES ====================
def download_apktool():
    if APKTOOL_JAR.exists():
        return
    print("Downloading apktool.jar...")
    url = "https://github.com/iBotPeaches/Apktool/releases/download/v2.9.3/apktool_2.9.3.jar"
    resp = requests.get(url, stream=True)
    with open(APKTOOL_JAR, "wb") as f:
        for chunk in resp.iter_content(chunk_size=8192):
            f.write(chunk)
    print("apktool.jar downloaded.")

def decompile_apk(apk_path: Path, out_dir: Path) -> bool:
    cmd = ["java", "-jar", str(APKTOOL_JAR), "d", str(apk_path), "-o", str(out_dir), "-f"]
    try:
        subprocess.run(cmd, check=True, timeout=TIMEOUT, capture_output=True)
        return True
    except Exception as e:
        print(f"Decompile error: {e}")
        return False

def recompile_apk(decompiled_dir: Path, out_apk: Path) -> bool:
    cmd = ["java", "-jar", str(APKTOOL_JAR), "b", str(decompiled_dir), "-o", str(out_apk)]
    try:
        subprocess.run(cmd, check=True, timeout=TIMEOUT, capture_output=True)
        return True
    except Exception as e:
        print(f"Recompile error: {e}")
        return False

def create_zip(source_dir: Path, zip_path: Path):
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(source_dir):
            for file in files:
                full_path = Path(root) / file
                arcname = full_path.relative_to(source_dir)
                zf.write(full_path, arcname)

def extract_zip(zip_path: Path, target_dir: Path):
    with zipfile.ZipFile(zip_path, 'r') as zf:
        zf.extractall(target_dir)

def cleanup_temp(*paths):
    for p in paths:
        if p and p.exists():
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink(missing_ok=True)

def is_decompiled_folder(folder: Path) -> bool:
    return (folder / "AndroidManifest.xml").exists() and (
        (folder / "smali").exists() or (folder / "res").exists()
    )

# ==================== BOT HANDLERS ====================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🤖 *APK Tool Bot*\n\n"
        "📌 *How to use:*\n"
        "• Send me an `.apk` file → I will decompile it and send you a ZIP of the source.\n"
        "• Send me a ZIP file (previously decompiled folder) → I will recompile it into a new APK.\n\n"
        "⚠️ *Limitations:*\n"
        f"- Maximum file size: {MAX_FILE_SIZE // (1024*1024)} MB (Telegram's practical limit is 50 MB).\n"
        "- Decompilation/recompilation may take up to 30 minutes for very large files.\n"
        "- The bot runs on free hosting; extremely large APKs may cause timeouts.\n\n"
        "🚀 Ready! Just send a file.",
        parse_mode="Markdown"
    )

async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    document = update.message.document
    if not document:
        return

    file_name = document.file_name
    file_size = document.file_size

    if file_size > MAX_FILE_SIZE:
        await update.message.reply_text(f"❌ File too large (max {MAX_FILE_SIZE // (1024*1024)} MB).")
        return

    # Warn if file > 50 MB (Telegram's real limit)
    if file_size > 50 * 1024 * 1024:
        await update.message.reply_text(
            "⚠️ Telegram Bot API officially limits files to 50 MB.\n"
            "Your file is larger; the download/upload may fail.\n"
            "Attempting anyway..."
        )

    file = await context.bot.get_file(document.file_id)
    temp_file = Path(f"temp_{update.effective_user.id}_{file_name}")
    await file.download_to_drive(temp_file)

    if file_name.lower().endswith('.apk'):
        await update.message.reply_text("🔧 Decompiling APK... (may take up to 30 minutes)")
        user_dir = Path(f"decompiled_{update.effective_user.id}")
        if user_dir.exists():
            shutil.rmtree(user_dir)
        success = decompile_apk(temp_file, user_dir)
        if not success:
            await update.message.reply_text("❌ Decompilation failed. APK might be corrupted or protected.")
            cleanup_temp(temp_file, user_dir)
            return

        zip_path = Path(f"decompiled_{update.effective_user.id}.zip")
        create_zip(user_dir, zip_path)
        await update.message.reply_text("✅ Decompilation complete. Sending ZIP...")
        try:
            with open(zip_path, 'rb') as f:
                await context.bot.send_document(
                    chat_id=update.effective_chat.id,
                    document=f,
                    filename=f"{Path(file_name).stem}_decompiled.zip"
                )
        except Exception as e:
            await update.message.reply_text(f"❌ Failed to send ZIP: {str(e)[:100]}")
        cleanup_temp(zip_path, user_dir, temp_file)

    elif file_name.lower().endswith('.zip'):
        await update.message.reply_text("🔧 Recompiling APK from ZIP... (may take up to 30 minutes)")
        extract_dir = Path(f"recompile_{update.effective_user.id}")
        if extract_dir.exists():
            shutil.rmtree(extract_dir)
        extract_dir.mkdir()
        try:
            extract_zip(temp_file, extract_dir)
        except Exception:
            await update.message.reply_text("❌ Failed to extract ZIP. Invalid archive.")
            cleanup_temp(temp_file, extract_dir)
            return

        root_folder = None
        for item in extract_dir.iterdir():
            if item.is_dir() and is_decompiled_folder(item):
                root_folder = item
                break
        if not root_folder and is_decompiled_folder(extract_dir):
            root_folder = extract_dir

        if not root_folder:
            await update.message.reply_text(
                "❌ Invalid decompiled folder. Missing `AndroidManifest.xml` or `smali`/`res` folder."
            )
            cleanup_temp(temp_file, extract_dir)
            return

        out_apk = Path(f"recompiled_{update.effective_user.id}.apk")
        success = recompile_apk(root_folder, out_apk)
        if not success:
            await update.message.reply_text("❌ Recompilation failed. The folder might be incomplete or corrupted.")
            cleanup_temp(temp_file, extract_dir, out_apk)
            return

        await update.message.reply_text("✅ Recompilation successful. Sending APK...")
        try:
            with open(out_apk, 'rb') as f:
                await context.bot.send_document(
                    chat_id=update.effective_chat.id,
                    document=f,
                    filename=f"{Path(file_name).stem}_recompiled.apk"
                )
        except Exception as e:
            await update.message.reply_text(f"❌ Failed to send APK: {str(e)[:100]}")
        cleanup_temp(temp_file, extract_dir, out_apk)

    else:
        await update.message.reply_text("❌ Please send an `.apk` file (to decompile) or a `.zip` file (to recompile).")

# ==================== KEEP-ALIVE HTTP SERVER ====================
app = Flask(__name__)

@app.route('/health')
def health():
    return jsonify(status="alive"), 200

def run_http_server():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

# ==================== MAIN ====================
def main():
    download_apktool()
    http_thread = Thread(target=run_http_server, daemon=True)
    http_thread.start()

    application = Application.builder().token(TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(MessageHandler(filters.Document.ALL, handle_document))

    print("Bot started. Waiting for messages...")
    application.run_polling()

if __name__ == "__main__":
    main()