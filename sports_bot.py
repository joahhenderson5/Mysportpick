"""Sports duel bot. Needs only a Telegram bot token.

Setup:  pip install python-telegram-bot
Run:    BOT_TOKEN=xxxx ADMIN_ID=123456 python sports_bot.py
"""
import os
import random
import re
import sqlite3

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

# (question, options, index of correct option). Add as many as you like.
QUESTIONS = [
    ("How many players does a football team field?", ["9", "10", "11", "12"], 2),
    ("How many players per basketball team are on court?", ["5", "6", "7", "4"], 0),
    ("Who won the 2022 FIFA World Cup?", ["France", "Argentina", "Brazil", "Croatia"], 1),
    ("What is a score of zero called in tennis?", ["Nil", "Duck", "Love", "Blank"], 2),
    ("How many rings are on the Olympic flag?", ["4", "5", "6", "7"], 1),
    ("How long is a marathon?", ["40 km", "42.195 km", "45 km", "38.5 km"], 1),
    ("How many balls are in a standard cricket over?", ["4", "5", "6", "8"], 2),
    ("One under par on a golf hole is called?", ["Eagle", "Bogey", "Birdie", "Ace"], 2),
    ("How many players per volleyball team are on court?", ["5", "6", "7", "8"], 1),
]

db = sqlite3.connect(os.getenv("DB_PATH", "bot.db"))
db.executescript("""
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT, points INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS matches (id INTEGER PRIMARY KEY, title TEXT, status TEXT DEFAULT 'open');
CREATE TABLE IF NOT EXISTS predictions (match_id INTEGER, user_id INTEGER, score TEXT,
    PRIMARY KEY (match_id, user_id));
""")


def add_points(user, points=0):
    with db:
        db.execute(
            "INSERT INTO users VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE "
            "SET name = excluded.name, points = points + excluded.points",
            (user.id, user.first_name, points),
        )


def keyboard(prefix, options):
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(o, callback_data=f"{prefix}:{i}")] for i, o in enumerate(options)]
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    add_points(update.effective_user)
    await update.message.reply_text(
        "/quiz - one question (1 point)\n"
        "/duel - challenge someone in a group (winner gets 10)\n"
        "/matches - open matches\n"
        "/predict 1 2-1 - predict match 1 (5 points if exact)\n"
        "/top - leaderboard\n"
        f"Your ID: {update.effective_user.id}"
    )


# ---------- Quiz ----------
async def quiz(update: Update, context: ContextTypes.DEFAULT_TYPE):
    n = random.randrange(len(QUESTIONS))
    text, options, _ = QUESTIONS[n]
    msg = await update.message.reply_text(text, reply_markup=keyboard(f"q:{n}", options))
    context.chat_data[f"quiz{msg.message_id}"] = update.effective_user.id


async def quiz_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    key = f"quiz{query.message.message_id}"
    owner = context.chat_data.get(key)
    if owner != query.from_user.id:
        await query.answer("This quiz isn't yours or has expired.")
        return
    context.chat_data.pop(key)
    _, n, choice = query.data.split(":")
    text, options, correct = QUESTIONS[int(n)]
    won = int(choice) == correct
    add_points(query.from_user, 1 if won else 0)
    await query.answer()
    result = "Correct! +1 point" if won else f"Wrong. Answer: {options[correct]}"
    await query.edit_message_text(f"{text}\n\n{result}")


# ---------- Duel ----------
async def duel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type == "private":
        await update.message.reply_text("Add me to a group to duel.")
        return
    user = update.effective_user
    button = InlineKeyboardMarkup([[InlineKeyboardButton("Accept", callback_data="accept")]])
    msg = await update.message.reply_text(f"{user.first_name} wants a duel!", reply_markup=button)
    context.chat_data[msg.message_id] = {"players": [user]}


async def show_question(query, game, header=""):
    r = game["round"]
    text, options, _ = QUESTIONS[game["questions"][r]]
    await query.edit_message_text(
        f"{header}Question {r + 1}/5: {text}", reply_markup=keyboard(f"d:{r}", options)
    )


async def accept(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    game = context.chat_data.get(query.message.message_id)
    if not game or len(game["players"]) > 1:
        await query.answer("This duel is no longer open.")
        return
    if query.from_user.id == game["players"][0].id:
        await query.answer("You can't duel yourself.")
        return
    game["players"].append(query.from_user)
    game.update(questions=random.sample(range(len(QUESTIONS)), 5), round=0, answers={},
                scores={p.id: 0 for p in game["players"]})
    await query.answer()
    await show_question(query, game)


async def duel_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    game = context.chat_data.get(query.message.message_id)
    _, r, choice = query.data.split(":")
    uid = query.from_user.id
    if not game or uid not in game.get("scores", {}) or int(r) != game["round"]:
        await query.answer("Not your duel, or that round is over.")
        return
    if uid in game["answers"]:
        await query.answer("You already answered.")
        return
    game["answers"][uid] = int(choice)
    await query.answer("Answer locked in")
    if len(game["answers"]) < 2:
        return

    _, options, correct = QUESTIONS[game["questions"][game["round"]]]
    for player, answer in game["answers"].items():
        game["scores"][player] += answer == correct
    header = f"Last answer: {options[correct]}\n\n"
    game["round"] += 1
    game["answers"] = {}
    if game["round"] < 5:
        await show_question(query, game, header)
        return

    a, b = game["players"]
    sa, sb = game["scores"][a.id], game["scores"][b.id]
    if sa == sb:
        verdict = "It's a draw!"
    else:
        winner = a if sa > sb else b
        add_points(winner, 10)
        verdict = f"{winner.first_name} wins +10 points!"
    context.chat_data.pop(query.message.message_id)
    await query.edit_message_text(f"{header}{a.first_name} {sa} - {sb} {b.first_name}\n{verdict}")


# ---------- Predictions ----------
async def matches(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = db.execute("SELECT id, title FROM matches WHERE status = 'open'").fetchall()
    await update.message.reply_text("\n".join(f"{i}. {t}" for i, t in rows) or "No open matches.")


async def predict(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args
    if len(args) != 2 or not args[0].isdecimal() or not re.fullmatch(r"\d{1,3}-\d{1,3}", args[1]):
        await update.message.reply_text("Use: /predict 1 2-1")
        return
    if not db.execute("SELECT 1 FROM matches WHERE id = ? AND status = 'open'", (args[0],)).fetchone():
        await update.message.reply_text("That match isn't open.")
        return
    add_points(update.effective_user)
    with db:
        db.execute("INSERT OR REPLACE INTO predictions VALUES (?, ?, ?)",
                   (args[0], update.effective_user.id, args[1]))
    await update.message.reply_text("Prediction saved.")


# Admin: /addmatch Arsenal vs Chelsea, /close 1 (at kickoff), /result 1 2-1
async def addmatch(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID or not context.args:
        return
    with db:
        cur = db.execute("INSERT INTO matches (title) VALUES (?)", (" ".join(context.args),))
    await update.message.reply_text(f"Added match {cur.lastrowid}.")


async def close(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID or not context.args:
        return
    with db:
        db.execute("UPDATE matches SET status = 'closed' WHERE id = ? AND status = 'open'",
                   (context.args[0],))
    await update.message.reply_text("Predictions closed.")


async def result(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID or len(context.args) != 2:
        return
    match_id, score = context.args
    with db:
        done = db.execute("UPDATE matches SET status = 'done' WHERE id = ? AND status != 'done'",
                          (match_id,)).rowcount
        if done:
            winners = db.execute(
                "UPDATE users SET points = points + 5 WHERE id IN "
                "(SELECT user_id FROM predictions WHERE match_id = ? AND score = ?)",
                (match_id, score)).rowcount
    await update.message.reply_text(
        f"{winners} correct prediction(s)." if done else "Unknown or already settled match.")


async def top(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = db.execute("SELECT name, points FROM users ORDER BY points DESC LIMIT 10").fetchall()
    await update.message.reply_text(
        "\n".join(f"{i}. {n}: {p}" for i, (n, p) in enumerate(rows, 1)) or "No players yet.")


def main():
    app = Application.builder().token(os.environ["BOT_TOKEN"]).build()
    for command in (start, quiz, duel, matches, predict, addmatch, close, result, top):
        app.add_handler(CommandHandler(command.__name__, command))
    app.add_handler(CallbackQueryHandler(quiz_answer, pattern=r"^q:"))
    app.add_handler(CallbackQueryHandler(accept, pattern=r"^accept$"))
    app.add_handler(CallbackQueryHandler(duel_answer, pattern=r"^d:"))
    app.run_polling()


if __name__ == "__main__":
    main()
