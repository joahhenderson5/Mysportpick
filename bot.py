import datetime as dt
import logging
import os
import random
import re
import sqlite3
from zoneinfo import ZoneInfo

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup, ForceReply, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

import menu
from questions import QUESTIONS

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # keeps the token out of the logs

TZ = ZoneInfo(os.getenv("TIMEZONE", "Africa/Lagos"))
ADMIN_ID = int(os.getenv("ADMIN_ID") or 0)
db = sqlite3.connect(os.path.join(os.getenv("RAILWAY_VOLUME_MOUNT_PATH", "."), "bot.db"))
db.executescript("""
CREATE TABLE IF NOT EXISTS scores (user_id INTEGER PRIMARY KEY, name TEXT, points INTEGER);
CREATE TABLE IF NOT EXISTS matches (id INTEGER PRIMARY KEY, title TEXT, kickoff TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS predictions (match_id INTEGER, user_id INTEGER, name TEXT, score TEXT,
                                        PRIMARY KEY (match_id, user_id));
""")


def add_points(user_id, name, points):
    db.execute("INSERT INTO scores VALUES (?,?,?) ON CONFLICT(user_id) DO UPDATE SET "
               "name=excluded.name, points=points+excluded.points", (user_id, name, points))
    db.commit()


def parse_score(text):
    found = re.fullmatch(r"(\d{1,3})-(\d{1,3})", text)
    return (int(found[1]), int(found[2])) if found else None


def is_open(kickoff, result):
    return result is None and dt.datetime.now(TZ) < dt.datetime.fromisoformat(kickoff).replace(tzinfo=TZ)


def options(q, prefix):
    return Markup([[Button(text, callback_data=f"{prefix}:{i}")] for i, text in enumerate(QUESTIONS[q][1])])


async def say(update, text, **kwargs):
    await update.effective_message.reply_text(text, **kwargs)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("waiting", None)
    await say(update, "👋 Welcome to SportsBot!\n\nYour sports toolbox with 12 things to do.\n\n"
              "👇 Pick one below:", reply_markup=menu.MENU)


async def menu_tap(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    task = query.data.split(":")[1]
    context.user_data.pop("waiting", None)
    actions = {"quiz": quiz, "duel": duel, "matches": matches, "top": top}
    if task in actions:
        await actions[task](update, context)
    elif task in menu.PROMPTS:
        await menu.ask(query.message, context, task)
    elif task == "predict":
        await matches(update, context)
        await say(update, "To predict, send: /predict 1 2-1\n(match number, then score)\n"
                  "Exact score +5, right winner or draw +2")
    elif task == "penalty":
        context.user_data["penalty"] = [0, 0]  # shots, goals
        await say(update, "🥅 5 penalties. Where do you shoot?", reply_markup=menu.SHOTS)
    elif task == "fact":
        await say(update, "💡 " + random.choice(menu.FACTS))
    elif task == "rules":
        await say(update, menu.RULES)
    elif task == "coin":
        await say(update, "🪙 " + random.choice(["Heads!", "Tails!"]))


async def shoot(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    game = context.user_data.get("penalty")
    if not game:
        await query.answer("Tap Penalty Game in /start to play.")
        return
    await query.answer()
    keeper = random.choice(["Left", "Centre", "Right"])
    scored = keeper != query.data.split(":")[1]
    game[0] += 1
    game[1] += scored
    text = f"{'⚽ GOAL!' if scored else '🧤 Saved!'} Keeper went {keeper.lower()}.\nScore: {game[1]}/{game[0]}"
    if game[0] == 5:
        context.user_data.pop("penalty")
        await query.edit_message_text(text + "\n\nFull time! /start for the menu.")
    else:
        await query.edit_message_text(text, reply_markup=menu.SHOTS)


async def typed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    task = context.user_data.get("waiting")
    if not task:
        if update.effective_chat.type == "private":
            await start(update, context)
        return
    reply = menu.answer(task, update.effective_message.text)
    if reply:
        context.user_data.pop("waiting")
        await say(update, reply, reply_markup=menu.MENU)
    else:
        await say(update, "I couldn't read that. " + menu.PROMPTS[task], reply_markup=ForceReply())


async def my_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await say(update, f"Your ID: {update.effective_user.id}")


async def quiz(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = random.randrange(len(QUESTIONS))
    await say(update, QUESTIONS[q][0], reply_markup=options(q, f"q:{update.effective_user.id}:{q}"))


async def quiz_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    _, owner, q, choice = query.data.split(":")
    if query.from_user.id != int(owner):
        await query.answer("Send /quiz to get your own question.")
        return
    done = context.chat_data.setdefault("done", set())
    if query.message.message_id in done:
        await query.answer()
        return
    done.add(query.message.message_id)
    text, choices, correct = QUESTIONS[int(q)]
    if int(choice) == correct:
        add_points(query.from_user.id, query.from_user.first_name, 1)
        reply = "✅ Correct! +1 point"
    else:
        reply = f"❌ Wrong. The answer is {choices[correct]}."
    await query.answer()
    await query.edit_message_text(f"{text}\n\n{reply}")


async def duel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type == "private":
        await say(update, "Add me to a group to duel.")
        return
    user = update.effective_user
    await say(update, f"⚔️ {user.first_name} wants a duel! Who accepts?",
              reply_markup=Markup([[Button("Accept", callback_data=f"a:{user.id}")]]))


async def duel_accept(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    challenger = int(query.data.split(":")[1])
    duels = context.chat_data.setdefault("duels", {})
    key = query.message.message_id
    if query.from_user.id == challenger or key in duels:
        await query.answer("You can't accept this duel.")
        return
    q = random.randrange(len(QUESTIONS))
    duels[key] = {"players": {challenger, query.from_user.id}, "q": q, "tried": set(), "over": False}
    await query.answer()
    await query.edit_message_text(f"⚔️ First correct answer wins!\n\n{QUESTIONS[q][0]}",
                                  reply_markup=options(q, "d"))


async def duel_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    game = context.chat_data.get("duels", {}).get(query.message.message_id)
    user = query.from_user
    if not game or game["over"]:
        await query.answer("This duel has ended.")
        return
    if user.id not in game["players"] or user.id in game["tried"]:
        await query.answer("You can't answer this one.")
        return
    game["tried"].add(user.id)
    text, choices, correct = QUESTIONS[game["q"]]
    if int(query.data.split(":")[1]) == correct:
        add_points(user.id, user.first_name, 3)
        ending = f"🏆 {user.first_name} wins! +3 points"
    elif len(game["tried"]) == 2:
        ending = f"Nobody got it. The answer is {choices[correct]}."
    else:
        await query.answer("❌ Wrong!")
        return
    game["over"] = True
    await query.answer()
    await query.edit_message_text(f"{text}\n\n{ending}")


async def matches(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = db.execute("SELECT id, title, kickoff, result FROM matches ORDER BY kickoff").fetchall()
    lines = [f"{i}. {title} ({kickoff})" for i, title, kickoff, result in rows if is_open(kickoff, result)]
    await say(update, "Open matches:\n" + "\n".join(lines) if lines else "No open matches right now.")


async def predict(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args
    if len(args) != 2 or not args[0].isdecimal() or not parse_score(args[1]):
        await say(update, "Use: /predict 1 2-1")
        return
    row = db.execute("SELECT title, kickoff, result FROM matches WHERE id=?", (args[0],)).fetchone()
    if not row or not is_open(row[1], row[2]):
        await say(update, "That match isn't open. See /matches")
        return
    user = update.effective_user
    db.execute("INSERT OR REPLACE INTO predictions VALUES (?,?,?,?)",
               (args[0], user.id, user.first_name, args[1]))
    db.commit()
    await say(update, f"Saved: {row[0]} {args[1]}")


async def add_match(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    try:
        title, when = " ".join(context.args).split("|")
        kickoff = dt.datetime.strptime(when.strip(), "%Y-%m-%d %H:%M")
    except ValueError:
        await say(update, "Use: /addmatch Arsenal vs Chelsea | 2026-12-20 17:00")
        return
    cursor = db.execute("INSERT INTO matches (title, kickoff) VALUES (?,?)",
                        (title.strip(), kickoff.isoformat(" ", "minutes")))
    db.commit()
    await say(update, f"Added match {cursor.lastrowid}.")


async def result(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    args = context.args
    final = parse_score(args[1]) if len(args) == 2 and args[0].isdecimal() else None
    if not final:
        await say(update, "Use: /result 1 2-1")
        return
    changed = db.execute("UPDATE matches SET result=? WHERE id=? AND result IS NULL",
                         (args[1], args[0])).rowcount
    if not changed:
        await say(update, "Match not found or already scored.")
        return
    outcome = lambda s: (s[0] > s[1]) - (s[0] < s[1])
    rows = db.execute("SELECT user_id, name, score FROM predictions WHERE match_id=?", (args[0],)).fetchall()
    for user_id, name, score in rows:
        guess = parse_score(score)
        points = 5 if guess == final else 2 if outcome(guess) == outcome(final) else 0
        add_points(user_id, name, points)
    db.commit()
    await say(update, f"Result saved. {len(rows)} predictions scored.")


async def top(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = db.execute("SELECT name, points FROM scores ORDER BY points DESC LIMIT 10").fetchall()
    lines = [f"{i}. {name}: {points}" for i, (name, points) in enumerate(rows, 1)]
    await say(update, "🏆 Leaderboard\n" + "\n".join(lines) if lines else "No scores yet.")


def main():
    app = Application.builder().token(os.environ["BOT_TOKEN"]).build()
    commands = {"start": start, "help": start, "id": my_id, "quiz": quiz, "duel": duel,
                "matches": matches, "predict": predict, "top": top,
                "addmatch": add_match, "result": result}
    for name, handler in commands.items():
        app.add_handler(CommandHandler(name, handler))
    for pattern, handler in [("^q:", quiz_answer), ("^a:", duel_accept), ("^d:", duel_answer),
                             ("^m:", menu_tap), ("^p:", shoot)]:
        app.add_handler(CallbackQueryHandler(handler, pattern=pattern))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, typed))
    app.run_polling()


if __name__ == "__main__":
    main()
