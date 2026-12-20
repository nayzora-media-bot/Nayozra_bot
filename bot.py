import logging
import os
import sqlite3
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from telegram import Update
from telegram.constants import ChatType
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_USER_ID = int(os.environ.get("ADMIN_USER_ID", "7757970033"))
CHANNEL_ID = os.environ.get("CHANNEL_ID", "@NayzoraNetwork")
TIMEZONE = ZoneInfo(os.environ.get("TIMEZONE", "Asia/Tehran"))
DB_PATH = os.environ.get("DB_PATH", "/var/data/nayzora.sqlite3")

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("nayzora")


def connect_db():
    # Render's persistent disk should be mounted at /var/data.
    parent = os.path.dirname(DB_PATH)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with connect_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                body TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'draft',
                created_at TEXT NOT NULL,
                scheduled_at TEXT,
                published_at TEXT
            )
        """)


def is_admin_private(update: Update) -> bool:
    user = update.effective_user
    chat = update.effective_chat
    return bool(
        user
        and chat
        and user.id == ADMIN_USER_ID
        and chat.type == ChatType.PRIVATE
    )


async def deny(update: Update):
    if update.effective_message:
        await update.effective_message.reply_text("این ربات خصوصی است و فقط مدیر مجاز به استفاده است.")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_private(update):
        return await deny(update)
    await update.effective_message.reply_text(
        "NAYZORA BOT آماده دریافت دستور است.\n\n"
        "/help — راهنما\n"
        "/draft متن پست — ساخت پیش‌نویس\n"
        "/list — فهرست پیش‌نویس‌ها\n"
        "/preview شناسه — پیش‌نمایش\n"
        "/publish شناسه — انتشار فوری\n"
        "/schedule شناسه YYYY-MM-DD HH:MM — زمان‌بندی به وقت تهران\n"
        "/cancel شناسه — لغو زمان‌بندی یا حذف پیش‌نویس"
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_private(update):
        return await deny(update)
    await update.effective_message.reply_text(
        "راهنمای NAYZORA BOT\n\n"
        "ساخت پیش‌نویس:\n/draft متن کامل پست\n\n"
        "دیدن فهرست:\n/list\n\n"
        "پیش‌نمایش:\n/preview 1\n\n"
        "انتشار فوری:\n/publish 1\n\n"
        "زمان‌بندی (به وقت تهران):\n/schedule 1 2026-12-21 18:30\n\n"
        "لغو/حذف پیش‌نویس:\n/cancel 1\n\n"
        "برای انتشار، ربات باید در کانال دسترسی ارسال پیام داشته باشد."
    )


async def draft(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_private(update):
        return await deny(update)
    body = " ".join(context.args).strip()
    if not body:
        return await update.effective_message.reply_text(
            "متن پست را بعد از دستور بنویس.\nمثال:\n/draft سلام به همراهان نایزورا"
        )
    if len(body) > 4000:
        return await update.effective_message.reply_text("متن بیش از حد طولانی است؛ لطفاً زیر ۴۰۰۰ نویسه نگهش دار.")
    with connect_db() as conn:
        cur = conn.execute(
            "INSERT INTO posts(body,status,created_at) VALUES(?,?,?)",
            (body, "draft", datetime.now(timezone.utc).isoformat()),
        )
        post_id = cur.lastrowid
    await update.effective_message.reply_text(f"پیش‌نویس شماره {post_id} ذخیره شد.\nبرای دیدنش: /preview {post_id}")


async def list_posts(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_private(update):
        return await deny(update)
    with connect_db() as conn:
        rows = conn.execute(
            "SELECT id,status,created_at,scheduled_at FROM posts ORDER BY id DESC LIMIT 30"
        ).fetchall()
    if not rows:
        return await update.effective_message.reply_text("هنوز پستی ثبت نشده است.")
    lines = ["فهرست آخرین پست‌ها:"]
    for row in rows:
        when = f" | زمان: {row['scheduled_at']}" if row["scheduled_at"] else ""
        lines.append(f"#{row['id']} — {row['status']}{when}")
    await update.effective_message.reply_text("\n".join(lines))


def get_post(post_id: int):
    with connect_db() as conn:
        return conn.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()


async def preview(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_private(update):
        return await deny(update)
    if len(context.args) != 1 or not context.args[0].isdigit():
        return await update.effective_message.reply_text("فرمت درست: /preview 1")
    row = get_post(int(context.args[0]))
    if not row:
        return await update.effective_message.reply_text("این شناسه پیدا نشد.")
    await update.effective_message.reply_text(
        f"پیش‌نمایش پست #{row['id']} | وضعیت: {row['status']}\n\n{row['body']}"
    )


async def publish_post(post_id: int, context: ContextTypes.DEFAULT_TYPE):
    row = get_post(post_id)
    if not row:
        raise ValueError("پست پیدا نشد")
    if row["status"] == "published":
        raise ValueError("این پست قبلاً منتشر شده است")
    await context.bot.send_message(chat_id=CHANNEL_ID, text=row["body"])
    with connect_db() as conn:
        conn.execute(
            "UPDATE posts SET status='published', published_at=?, scheduled_at=NULL WHERE id=?",
            (datetime.now(timezone.utc).isoformat(), post_id),
        )


async def publish(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_private(update):
        return await deny(update)
    if len(context.args) != 1 or not context.args[0].isdigit():
        return await update.effective_message.reply_text("فرمت درست: /publish 1")
    post_id = int(context.args[0])
    try:
        await publish_post(post_id, context)
    except Exception as exc:
        logger.exception("Publish failed")
        return await update.effective_message.reply_text(f"انتشار انجام نشد: {exc}")
    await update.effective_message.reply_text(f"پست #{post_id} در کانال منتشر شد.")


async def scheduled_publish(context: ContextTypes.DEFAULT_TYPE):
    post_id = context.job.data
    try:
        await publish_post(post_id, context)
        await context.bot.send_message(chat_id=ADMIN_USER_ID, text=f"پست زمان‌بندی‌شده #{post_id} منتشر شد.")
    except Exception:
        logger.exception("Scheduled publish failed for post %s", post_id)
        await context.bot.send_message(chat_id=ADMIN_USER_ID, text=f"انتشار زمان‌بندی‌شده پست #{post_id} ناموفق بود. لطفاً /preview {post_id} را بررسی کن.")


async def schedule(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_private(update):
        return await deny(update)
    if len(context.args) != 3 or not context.args[0].isdigit():
        return await update.effective_message.reply_text(
            "فرمت درست:\n/schedule 1 2026-12-21 18:30\n(ساعت به وقت تهران)"
        )
    post_id = int(context.args[0])
    row = get_post(post_id)
    if not row:
        return await update.effective_message.reply_text("این شناسه پیدا نشد.")
    if row["status"] == "published":
        return await update.effective_message.reply_text("این پست قبلاً منتشر شده است.")
    try:
        scheduled_local = datetime.strptime(
            f"{context.args[1]} {context.args[2]}", "%Y-%m-%d %H:%M"
        ).replace(tzinfo=TIMEZONE)
    except ValueError:
        return await update.effective_message.reply_text("تاریخ یا ساعت معتبر نیست. نمونه: 2026-12-21 18:30")
    now_local = datetime.now(TIMEZONE)
    if scheduled_local <= now_local:
        return await update.effective_message.reply_text("زمان باید در آینده باشد.")
    with connect_db() as conn:
        conn.execute(
            "UPDATE posts SET status='scheduled', scheduled_at=? WHERE id=?",
            (scheduled_local.isoformat(), post_id),
        )
    delay = (scheduled_local - now_local).total_seconds()
    context.job_queue.run_once(scheduled_publish, when=delay, data=post_id, name=f"post-{post_id}")
    await update.effective_message.reply_text(
        f"پست #{post_id} برای {scheduled_local.strftime('%Y-%m-%d %H:%M')} به وقت تهران زمان‌بندی شد."
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_private(update):
        return await deny(update)
    if len(context.args) != 1 or not context.args[0].isdigit():
        return await update.effective_message.reply_text("فرمت درست: /cancel 1")
    post_id = int(context.args[0])
    row = get_post(post_id)
    if not row:
        return await update.effective_message.reply_text("این شناسه پیدا نشد.")
    if row["status"] == "published":
        return await update.effective_message.reply_text("پست منتشرشده از کانال حذف نمی‌شود؛ این دستور فقط پیش‌نویس و زمان‌بندی را لغو می‌کند.")
    for job in context.job_queue.get_jobs_by_name(f"post-{post_id}"):
        job.schedule_removal()
    with connect_db() as conn:
        conn.execute("DELETE FROM posts WHERE id=?", (post_id,))
    await update.effective_message.reply_text(f"پست #{post_id} حذف شد و زمان‌بندی آن لغو شد.")


def restore_scheduled_jobs(app: Application):
    now = datetime.now(TIMEZONE)
    with connect_db() as conn:
        rows = conn.execute(
            "SELECT id, scheduled_at FROM posts WHERE status='scheduled' AND scheduled_at IS NOT NULL"
        ).fetchall()
    for row in rows:
        try:
            run_at = datetime.fromisoformat(row["scheduled_at"])
            if run_at.tzinfo is None:
                run_at = run_at.replace(tzinfo=TIMEZONE)
            if run_at <= now:
                # Avoid silently publishing overdue posts after an outage.
                with connect_db() as conn:
                    conn.execute("UPDATE posts SET status='draft', scheduled_at=NULL WHERE id=?", (row["id"],))
                continue
            app.job_queue.run_once(
                scheduled_publish,
                when=(run_at - now).total_seconds(),
                data=row["id"],
                name=f"post-{row['id']}",
            )
        except Exception:
            logger.exception("Could not restore scheduled post %s", row["id"])


async def post_init(app: Application):
    restore_scheduled_jobs(app)


def main():
    init_db()
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("draft", draft))
    app.add_handler(CommandHandler("list", list_posts))
    app.add_handler(CommandHandler("preview", preview))
    app.add_handler(CommandHandler("publish", publish))
    app.add_handler(CommandHandler("schedule", schedule))
    app.add_handler(CommandHandler("cancel", cancel))
    logger.info("NAYZORA bot starting; admin=%s channel=%s", ADMIN_USER_ID, CHANNEL_ID)
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
