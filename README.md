# Work and Reward Telegram Bot

A configurable Telegram bot for assigning work, approving completions, and awarding points.

## Features

- Workers claim available work items.
- Admins approve or reject work requests.
- Workers mark approved work as finished.
- Admins grant or deny reward points.
- Data is stored in simple CSV files so the bot is easy to customize.

## Setup

1. Install Python 3.10 or newer.
2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Create a `.env` file or set these environment variables:

```bash
WORK_REWARD_BOT_TOKEN=your_telegram_bot_token
ADMIN_IDS=your_telegram_id,another_admin_id
DATA_DIR=data
TASK_RESET_DAYS=7
```

4. Create your runtime data folder and copy the sample CSV files:

```bash
mkdir data
copy sample_data\tasks.csv data\tasks.csv
copy sample_data\workers.csv data\workers.csv
copy sample_data\requests.csv data\requests.csv
```

On macOS/Linux, use `cp` instead of `copy`.

5. Run the bot:

```bash
python Code/bot.py
```

## Customizing

Edit `data/tasks.csv` to change work items, reward points, limits, and categories.

Edit `data/workers.csv` to add allowed workers. Leave `password_hash` blank if you do not want a password for that worker. To require a password, store the SHA-256 hash of the password.

Runtime files in `data/` are ignored by git so private worker names, history, and local configuration are not published.
