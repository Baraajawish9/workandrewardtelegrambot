import csv
import hashlib
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv
from telegram import (
    BotCommand,
    BotCommandScopeAllPrivateChats,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonCommands,
    Update,
)
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)


load_dotenv()

DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
TASKS_CSV = DATA_DIR / "tasks.csv"
REQUESTS_CSV = DATA_DIR / "requests.csv"
WORKERS_CSV = DATA_DIR / "workers.csv"

TASK_RESET_DAYS = int(os.getenv("TASK_RESET_DAYS", "7"))
BOT_TOKEN = os.getenv("WORK_REWARD_BOT_TOKEN", "")
ADMIN_IDS = [
    int(admin_id.strip())
    for admin_id in os.getenv("ADMIN_IDS", "").split(",")
    if admin_id.strip().isdigit()
]

USERNAME, PASSWORD, MAIN_MENU, TASK_SELECTION = range(4)


def ensure_files_exist() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if not TASKS_CSV.exists():
        with TASKS_CSV.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(
                file,
                fieldnames=["id", "title", "points", "limit", "category"],
            )
            writer.writeheader()

    if not REQUESTS_CSV.exists():
        with REQUESTS_CSV.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(
                file,
                fieldnames=[
                    "worker_name",
                    "task_id",
                    "status",
                    "points",
                    "telegram_id",
                    "timestamp",
                ],
            )
            writer.writeheader()

    if not WORKERS_CSV.exists():
        with WORKERS_CSV.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=["name", "password_hash"])
            writer.writeheader()


async def set_bot_commands(application: Application) -> None:
    commands = [BotCommand("start", "Start the bot")]
    await application.bot.set_my_commands(
        commands=commands,
        scope=BotCommandScopeAllPrivateChats(),
    )
    await application.bot.set_chat_menu_button(menu_button=MenuButtonCommands())


async def post_init(application: Application) -> None:
    await set_bot_commands(application)


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def load_workers() -> dict[str, str]:
    workers: dict[str, str] = {}
    if WORKERS_CSV.exists():
        with WORKERS_CSV.open(encoding="utf-8", newline="") as file:
            for row in csv.DictReader(file):
                name = row.get("name", "").strip()
                if name:
                    workers[name] = row.get("password_hash", "").strip()
    return workers


def load_tasks() -> list[dict]:
    tasks: list[dict] = []
    if TASKS_CSV.exists():
        with TASKS_CSV.open(encoding="utf-8", newline="") as file:
            for row in csv.DictReader(file):
                try:
                    row["points"] = int(row.get("points") or 0)
                    row["limit"] = int(row.get("limit") or 1)
                except ValueError:
                    continue
                row["category"] = row.get("category") or "General"
                tasks.append(row)
    return tasks


def load_requests() -> list[dict]:
    if not REQUESTS_CSV.exists():
        return []
    with REQUESTS_CSV.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def save_requests(requests: list[dict]) -> None:
    with REQUESTS_CSV.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[
                "worker_name",
                "task_id",
                "status",
                "points",
                "telegram_id",
                "timestamp",
            ],
        )
        writer.writeheader()
        writer.writerows(requests)


def save_request(
    worker_name: str,
    task_id: str,
    status: str = "pending",
    points: str = "0",
    telegram_id: int | None = None,
) -> None:
    with REQUESTS_CSV.open("a", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[
                "worker_name",
                "task_id",
                "status",
                "points",
                "telegram_id",
                "timestamp",
            ],
        )
        writer.writerow(
            {
                "worker_name": worker_name,
                "task_id": task_id,
                "status": status,
                "points": points,
                "telegram_id": telegram_id,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )


def is_done_expired(entry: dict) -> bool:
    if entry.get("status") != "done":
        return False
    timestamp = entry.get("timestamp", "")
    if not timestamp:
        return False
    try:
        done_time = datetime.fromisoformat(timestamp)
        if done_time.tzinfo is None:
            done_time = done_time.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - done_time > timedelta(days=TASK_RESET_DAYS)
    except ValueError:
        return False


def task_taken_by(task_id: str, requests: list[dict]) -> list[str]:
    return [
        request["worker_name"]
        for request in requests
        if request.get("task_id") == task_id
        and request.get("status") in {"pending", "approved", "waiting_reward", "done"}
        and not is_done_expired(request)
    ]


def get_main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Claim work", callback_data="select_task")],
            [InlineKeyboardButton("My pending work", callback_data="my_pending_tasks")],
            [InlineKeyboardButton("My rewards", callback_data="my_rewards")],
        ]
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    context.user_data["telegram_id"] = update.effective_chat.id
    message = "Enter your worker name:"

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(message)
    else:
        await update.message.reply_text(message)
    return USERNAME


async def get_username(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    username = update.message.text.strip()
    workers = load_workers()

    if username not in workers:
        await update.message.reply_text(
            "That worker name is not registered. Try again or ask an admin to add you:"
        )
        return USERNAME

    context.user_data["username"] = username
    if workers[username]:
        await update.message.reply_text("Enter your password:")
        return PASSWORD

    await update.message.reply_text(
        f"Welcome, {username}. Choose an option:",
        reply_markup=get_main_keyboard(),
    )
    return MAIN_MENU


async def get_password(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    username = context.user_data.get("username")
    password = update.message.text.strip()
    workers = load_workers()

    if workers.get(username) != hash_password(password):
        await update.message.reply_text("Wrong password. Try again:")
        return PASSWORD

    await update.message.reply_text(
        f"Welcome, {username}. Choose an option:",
        reply_markup=get_main_keyboard(),
    )
    return MAIN_MENU


async def main_menu_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    if query.data == "back_to_menu":
        await query.edit_message_text("Main menu:", reply_markup=get_main_keyboard())
        return MAIN_MENU

    if query.data == "select_task":
        return await show_task_categories(update, context)
    if query.data == "my_pending_tasks":
        return await my_pending_tasks_handler(update, context)
    if query.data == "my_rewards":
        return await my_rewards_handler(update, context)

    await query.edit_message_text("Unknown option.", reply_markup=get_main_keyboard())
    return MAIN_MENU


async def show_task_categories(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    tasks = load_tasks()
    categories = sorted({task["category"] for task in tasks})
    keyboard = [
        [InlineKeyboardButton(category, callback_data=f"category_{category}")]
        for category in categories
    ]
    keyboard.append([InlineKeyboardButton("Back", callback_data="back_to_menu")])

    await query.edit_message_text(
        "Choose a work category:",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )
    return TASK_SELECTION


async def show_category_tasks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    category = query.data.split("_", 1)[1]
    context.user_data["selected_category"] = category
    username = context.user_data["username"]
    requests = load_requests()

    keyboard = []
    for task in [item for item in load_tasks() if item["category"] == category]:
        active_workers = task_taken_by(task["id"], requests)
        active_count = len(set(active_workers))

        worker_pending = any(
            request.get("worker_name") == username
            and request.get("task_id") == task["id"]
            and request.get("status") in {"pending", "approved", "waiting_reward"}
            for request in requests
        )

        if worker_pending:
            label = f"{task['title']} (already selected)"
            keyboard.append([InlineKeyboardButton(label, callback_data="blocked")])
        elif active_count >= task["limit"]:
            workers = ", ".join(sorted(set(active_workers)))
            label = f"{task['title']} (full: {workers})"
            keyboard.append([InlineKeyboardButton(label, callback_data="blocked")])
        else:
            label = f"{task['title']} ({task['points']} points)"
            keyboard.append(
                [InlineKeyboardButton(label, callback_data=f"task_{task['id']}")]
            )

    keyboard.append([InlineKeyboardButton("Back", callback_data="back_to_categories")])
    await query.edit_message_text(
        f"Choose work from {category}:",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )
    return TASK_SELECTION


async def back_to_categories(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    return await show_task_categories(update, context)


async def select_task_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    username = context.user_data["username"]

    if query.data == "blocked":
        await query.answer("This work item is not available.", show_alert=True)
        return TASK_SELECTION

    task_id = query.data.split("_", 1)[1]
    tasks = load_tasks()
    task = next((item for item in tasks if item["id"] == task_id), None)
    if not task:
        await query.answer("Task not found.", show_alert=True)
        return TASK_SELECTION

    active_workers = task_taken_by(task_id, load_requests())
    if len(set(active_workers)) >= task["limit"]:
        await query.answer("This work item is already full.", show_alert=True)
        return TASK_SELECTION

    save_request(
        username,
        task_id,
        status="pending",
        points=str(task["points"]),
        telegram_id=context.user_data.get("telegram_id"),
    )

    await query.edit_message_text(
        f"Your request for '{task['title']}' was sent for approval."
    )

    for admin_id in ADMIN_IDS:
        keyboard = [
            [
                InlineKeyboardButton(
                    "Approve", callback_data=f"approve_{username}_{task_id}"
                ),
                InlineKeyboardButton(
                    "Reject", callback_data=f"reject_{username}_{task_id}"
                ),
            ]
        ]
        await context.bot.send_message(
            chat_id=admin_id,
            text=(
                "New work request\n\n"
                f"Worker: {username}\n"
                f"Work: {task['title']}\n"
                f"Reward: {task['points']} points"
            ),
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

    return MAIN_MENU


async def admin_decision_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    if query.from_user.id not in ADMIN_IDS:
        await query.answer("You are not authorized.", show_alert=True)
        return

    try:
        action, payload = query.data.split("_", 1)
        worker_name, task_id = payload.rsplit("_", 1)
    except ValueError:
        await query.answer("Could not read this request.", show_alert=True)
        return

    tasks = load_tasks()
    task = next((item for item in tasks if item["id"] == task_id), None)
    requests = load_requests()
    changed_entries = []

    for request in requests:
        if request.get("worker_name") == worker_name and request.get("task_id") == task_id:
            if action == "approve" and request.get("status") == "pending":
                request["status"] = "approved"
                changed_entries.append(("approved", request))
            elif action == "reject" and request.get("status") == "pending":
                request["status"] = "rejected"
                changed_entries.append(("rejected", request))
            elif action == "reward" and request.get("status") == "waiting_reward":
                request["status"] = "done"
                request["timestamp"] = datetime.now(timezone.utc).isoformat()
                changed_entries.append(("rewarded", request))
            elif action == "deny" and request.get("status") == "waiting_reward":
                request["status"] = "reward_denied"
                changed_entries.append(("denied", request))

    if not changed_entries:
        await query.answer("This request was already handled.", show_alert=True)
        return

    save_requests(requests)
    task_title = task["title"] if task else "the work item"

    for status, request in changed_entries:
        telegram_id = request.get("telegram_id")
        if not telegram_id:
            continue

        if status == "approved":
            await context.bot.send_message(
                chat_id=int(telegram_id),
                text=f"Your request for '{task_title}' was approved. Tap when finished:",
                reply_markup=InlineKeyboardMarkup(
                    [
                        [
                            InlineKeyboardButton(
                                "I finished the work",
                                callback_data=f"finished_{worker_name}_{task_id}",
                            )
                        ]
                    ]
                ),
            )
        elif status == "rejected":
            await context.bot.send_message(
                chat_id=int(telegram_id),
                text=f"Your request for '{task_title}' was rejected.",
                reply_markup=get_main_keyboard(),
            )
        elif status == "rewarded":
            await context.bot.send_message(
                chat_id=int(telegram_id),
                text=(
                    f"You received {request.get('points', 0)} points for "
                    f"'{task_title}'."
                ),
                reply_markup=get_main_keyboard(),
            )
        elif status == "denied":
            await context.bot.send_message(
                chat_id=int(telegram_id),
                text=f"No points were awarded for '{task_title}'.",
                reply_markup=get_main_keyboard(),
            )

    messages = {
        "approve": "Request approved.",
        "reject": "Request rejected.",
        "reward": "Reward granted.",
        "deny": "Reward denied.",
    }
    await query.edit_message_text(messages.get(action, "Request handled."))


async def finish_task_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    try:
        _, payload = query.data.split("_", 1)
        worker_name, task_id = payload.rsplit("_", 1)
    except ValueError:
        await query.answer("Could not read this request.", show_alert=True)
        return

    tasks = load_tasks()
    task = next((item for item in tasks if item["id"] == task_id), None)
    requests = load_requests()
    request = next(
        (
            item
            for item in requests
            if item.get("worker_name") == worker_name and item.get("task_id") == task_id
        ),
        None,
    )

    if not request or request.get("status") != "approved":
        await query.answer("This work item cannot be finished right now.", show_alert=True)
        return

    request["status"] = "waiting_reward"
    request["timestamp"] = datetime.now(timezone.utc).isoformat()
    save_requests(requests)

    task_title = task["title"] if task else "the work item"
    for admin_id in ADMIN_IDS:
        keyboard = [
            [
                InlineKeyboardButton("Give points", callback_data=f"reward_{worker_name}_{task_id}"),
                InlineKeyboardButton("No points", callback_data=f"deny_{worker_name}_{task_id}"),
            ]
        ]
        await context.bot.send_message(
            chat_id=admin_id,
            text=f"{worker_name} finished '{task_title}'. Award points?",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

    await query.edit_message_text(
        "Your completion was sent to the admins. You will be notified when points are awarded."
    )


async def my_pending_tasks_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    query = update.callback_query
    await query.answer()

    username = context.user_data.get("username")
    tasks = load_tasks()
    requests = [
        item
        for item in load_requests()
        if item.get("worker_name") == username
        and item.get("status") in {"pending", "approved", "waiting_reward"}
    ]

    keyboard = [[InlineKeyboardButton("Back", callback_data="back_to_menu")]]
    if not requests:
        await query.edit_message_text(
            "You do not have pending work.",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
        return MAIN_MENU

    lines = []
    for request in requests:
        task = next(
            (item for item in tasks if item["id"] == request.get("task_id")),
            {"title": "Unknown work"},
        )
        lines.append(f"- {task['title']}: {request.get('status')}")

    await query.edit_message_text(
        "Your pending work:\n\n" + "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(keyboard),
    )
    return MAIN_MENU


async def my_rewards_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    username = context.user_data.get("username")
    tasks = load_tasks()
    done_requests = [
        item
        for item in load_requests()
        if item.get("worker_name") == username and item.get("status") == "done"
    ]
    total_points = sum(int(item.get("points") or 0) for item in done_requests)
    keyboard = [[InlineKeyboardButton("Back", callback_data="back_to_menu")]]

    if not done_requests:
        await query.edit_message_text(
            "You have not earned points yet.",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
        return MAIN_MENU

    lines = []
    for request in done_requests:
        task = next(
            (item for item in tasks if item["id"] == request.get("task_id")),
            {"title": "Unknown work"},
        )
        lines.append(f"- {task['title']}: {request.get('points', 0)} points")

    await query.edit_message_text(
        "Your rewards:\n\n"
        + "\n".join(lines)
        + f"\n\nTotal: {total_points} points",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )
    return MAIN_MENU


def main() -> None:
    ensure_files_exist()

    if not BOT_TOKEN:
        raise RuntimeError("Set WORK_REWARD_BOT_TOKEN before starting the bot.")

    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    conversation = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            USERNAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_username)],
            PASSWORD: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_password)],
            MAIN_MENU: [
                CallbackQueryHandler(
                    main_menu_handler,
                    pattern="^select_task$|^my_pending_tasks$|^my_rewards$|^back_to_menu$",
                )
            ],
            TASK_SELECTION: [
                CallbackQueryHandler(show_category_tasks, pattern="^category_"),
                CallbackQueryHandler(select_task_handler, pattern="^task_|^blocked$"),
                CallbackQueryHandler(back_to_categories, pattern="^back_to_categories$"),
                CallbackQueryHandler(main_menu_handler, pattern="^back_to_menu$"),
            ],
        },
        fallbacks=[CommandHandler("start", start)],
        per_user=True,
    )

    app.add_handler(conversation)
    app.add_handler(CallbackQueryHandler(finish_task_handler, pattern="^finished_"))
    app.add_handler(
        CallbackQueryHandler(
            admin_decision_handler,
            pattern="^approve_|^reject_|^reward_|^deny_",
        )
    )
    app.run_polling()


if __name__ == "__main__":
    main()
