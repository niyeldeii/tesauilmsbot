"""Academic File Bank — a Telegram bot that serves course materials.

Files are described by file_index.json, a 4-level tree:

    level -> semester -> course -> category -> [ {title, link}, ... ]

The index is re-read from disk whenever it changes, so materials can be
added without restarting the bot.
"""

import hashlib
import html
import json
import logging
import os
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import MessageLimit
from telegram.error import BadRequest
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
)

# ================= CONFIGURATION =================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
INDEX_PATH = Path(os.environ.get("FILE_INDEX_PATH", "file_index.json"))

# Telegram rejects callback_data over 64 bytes, so buttons carry a short
# hash of the path instead of the path itself.
TOKEN_LENGTH = 12

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# Cache of the parsed index, keyed by the file's mtime/size signature.
_cache: dict = {"signature": None, "index": {}, "paths": {}}


def _path_token(path: tuple) -> str:
    """Returns a stable short token identifying a position in the tree."""
    raw = json.dumps(path, ensure_ascii=False).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:TOKEN_LENGTH]


def _build_path_map(index: dict) -> dict:
    """Maps every token in the tree back to its full path tuple."""
    paths = {}

    def walk(node, prefix):
        if not isinstance(node, dict):
            return
        for key in node:
            path = prefix + (key,)
            paths[_path_token(path)] = path
            walk(node[key], path)

    walk(index, ())
    return paths


def load_file_index() -> tuple:
    """Reads the file index from disk, re-parsing only when it changes."""
    try:
        stat = INDEX_PATH.stat()
        signature = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        _cache.update(signature=None, index={}, paths={})
        return {}, {}

    if signature != _cache["signature"]:
        try:
            with INDEX_PATH.open("r", encoding="utf-8") as f:
                index = json.load(f)
            if not isinstance(index, dict):
                raise ValueError("file index must be a JSON object")
        except (json.JSONDecodeError, ValueError, OSError) as exc:
            logger.error("Could not read %s: %s", INDEX_PATH, exc)
            return _cache["index"], _cache["paths"]

        _cache.update(
            signature=signature, index=index, paths=_build_path_map(index)
        )
        logger.info("Reloaded file index (%d levels)", len(index))

    return _cache["index"], _cache["paths"]


def resolve(index: dict, path: tuple):
    """Walks the index down to `path`, returning None if it no longer exists."""
    node = index
    for key in path:
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def pretty(name: str) -> str:
    return name.replace("_", " ")


def build_menu(node: dict, path: tuple, icon: str) -> InlineKeyboardMarkup:
    """Builds one button per child, plus a button back up the tree."""
    keyboard = [
        [
            InlineKeyboardButton(
                f"{icon} {pretty(key)}",
                callback_data=f"nav|{_path_token(path + (key,))}",
            )
        ]
        for key in node
    ]

    if path:
        parent = path[:-1]
        label = ["🔙 Back to Levels", "🔙 Back to Semesters", "🔙 Back to Courses"]
        target = f"nav|{_path_token(parent)}" if parent else "home"
        keyboard.append([InlineKeyboardButton(label[len(parent)], callback_data=target)])

    return InlineKeyboardMarkup(keyboard)


def render_level(node, path: tuple) -> tuple:
    """Returns (text, keyboard) for whatever sits at `path` in the tree."""
    depth = len(path)

    if depth == 0:
        return (
            "Welcome to the Academic File Bank! Select your level:",
            build_menu(node, path, "🎓"),
        )
    if depth == 1:
        return (
            f"Selected: {pretty(path[0])}\nSelect semester:",
            build_menu(node, path, "📁"),
        )
    if depth == 2:
        return (
            f"Selected: {pretty(path[1])}\nSelect course:",
            build_menu(node, path, "📖"),
        )
    if depth == 3:
        return (
            f"Selected: {pretty(path[2])}\nSelect material category:",
            build_menu(node, path, "📂"),
        )

    return render_files(node, path)


def render_files(files, path: tuple) -> tuple:
    """Renders the leaf listing of downloadable materials."""
    course, category = pretty(path[2]), pretty(path[3])
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "🔙 Back to Categories",
                    callback_data=f"nav|{_path_token(path[:-1])}",
                )
            ]
        ]
    )

    if not isinstance(files, list) or not files:
        return "No files found in this section.", keyboard

    lines = [f"<b>{html.escape(course)} — {html.escape(category)}</b>", ""]
    for entry in files:
        if not isinstance(entry, dict):
            continue
        title = html.escape(str(entry.get("title", "Untitled")))
        link = entry.get("link")
        if link:
            lines.append(f"• <a href=\"{html.escape(str(link), quote=True)}\">{title}</a>")
        else:
            lines.append(f"• {title} (link missing)")

    return "\n".join(lines), keyboard


async def show(message, text: str, keyboard, edit: bool):
    """Sends or edits a message, splitting anything past Telegram's size cap."""
    chunks = split_text(text)

    try:
        if edit:
            await message.edit_text(
                chunks[0],
                parse_mode="HTML",
                disable_web_page_preview=True,
                reply_markup=keyboard if len(chunks) == 1 else None,
            )
        else:
            await message.reply_text(
                chunks[0],
                parse_mode="HTML",
                disable_web_page_preview=True,
                reply_markup=keyboard if len(chunks) == 1 else None,
            )
    except BadRequest as exc:
        # Re-tapping the same button produces an identical message.
        if "not modified" not in str(exc).lower():
            raise
        return

    for i, chunk in enumerate(chunks[1:], start=1):
        await message.reply_text(
            chunk,
            parse_mode="HTML",
            disable_web_page_preview=True,
            reply_markup=keyboard if i == len(chunks) - 1 else None,
        )


def split_text(text: str) -> list:
    """Splits on line boundaries so HTML tags are never cut in half."""
    limit = MessageLimit.MAX_TEXT_LENGTH
    if len(text) <= limit:
        return [text]

    chunks, current = [], ""
    for line in text.split("\n"):
        if len(current) + len(line) + 1 > limit:
            chunks.append(current.rstrip("\n"))
            current = ""
        current += line + "\n"
    if current.strip():
        chunks.append(current.rstrip("\n"))
    return chunks


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Sends the main menu level options."""
    index, _ = load_file_index()
    if not index:
        await update.message.reply_text(
            "📁 File repository is currently empty or updating."
        )
        return

    text, keyboard = render_level(index, ())
    await show(update.message, text, keyboard, edit=False)


async def handle_navigation(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles inline button clicks through the 4-layer hierarchy."""
    query = update.callback_query
    await query.answer()

    index, paths = load_file_index()
    if not index:
        await query.edit_message_text(
            "📁 File repository is currently empty or updating."
        )
        return

    action, _, token = query.data.partition("|")
    path = () if action == "home" else paths.get(token)

    if path is None:
        # The index changed underneath a stale keyboard.
        await query.edit_message_text(
            "This menu is out of date — the file index has changed.\n"
            "Send /start to browse the latest materials."
        )
        return

    node = resolve(index, path)
    if node is None:
        await query.edit_message_text("That section no longer exists. Send /start.")
        return

    text, keyboard = render_level(node, path)
    await show(query.message, text, keyboard, edit=True)


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.error("Error while handling update", exc_info=context.error)


def main():
    if not BOT_TOKEN:
        raise SystemExit(
            "BOT_TOKEN is not set. Export it before starting the bot:\n"
            "    export BOT_TOKEN='123456:ABC-your-token-here'"
        )

    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(handle_navigation))
    app.add_error_handler(on_error)

    logger.info("Navigator Bot is running...")
    app.run_polling()


if __name__ == "__main__":
    main()
