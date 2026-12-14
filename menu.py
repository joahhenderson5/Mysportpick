import random

from telegram import ForceReply, InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup

ITEMS = [("🧠 Quiz", "quiz"), ("⚔️ Duel", "duel"), ("📅 Matches", "matches"), ("🎯 Predict", "predict"),
         ("🏆 Leaderboard", "top"), ("🥅 Penalty Game", "penalty"), ("💡 Sports Fact", "fact"),
         ("📖 Rules", "rules"), ("🪙 Coin Toss", "coin"), ("👥 Team Picker", "teams"),
         ("🏃 Running Pace", "pace"), ("⚖️ BMI", "bmi")]
MENU = Markup([[Button(t, callback_data=f"m:{k}") for t, k in ITEMS[i:i + 2]] for i in range(0, len(ITEMS), 2)])
SHOTS = Markup([[Button(side, callback_data=f"p:{side}") for side in ("Left", "Centre", "Right")]])
PROMPTS = {
    "teams": "Send player names separated by commas, e.g. Ada, Bola, Chidi, Dayo",
    "pace": "Send distance in km and time in minutes, e.g. 5 28",
    "bmi": "Send weight in kg and height in metres, e.g. 70 1.75 (for adults)",
}
FACTS = ["A marathon is 42.195 km long.", "A basketball hoop is 10 feet (3.05 m) high.",
         "Brazil has won the men's FIFA World Cup five times.", "A golf ball is covered in dimples to fly farther.",
         "Table tennis became an Olympic sport in 1988."]
RULES = ("⚽ Offside: an attacker is nearer the goal line than the ball and second-last defender "
         "when the ball is played to them in the opponent's half.\n\n"
         "🏀 Travelling: moving with the ball without dribbling beyond the allowed steps.\n\n"
         "🎾 Tennis points: 15, 30, 40, game. At 40-40 (deuce) you usually need two in a row.\n\n"
         "🏐 Volleyball: each team gets up to three hits to return the ball.")


def answer(task, text):
    if task == "teams":
        names = [n.strip() for n in text.split(",") if n.strip()]
        if len(names) < 2:
            return None
        random.shuffle(names)
        return f"🔴 Team A: {', '.join(names[::2])}\n🔵 Team B: {', '.join(names[1::2])}"
    try:
        a, b = map(float, text.split())
    except ValueError:
        return None
    if not (0 < a < 1000 and 0 < b < 10000):
        return None
    if task == "pace":
        minutes, seconds = divmod(round(b / a * 60), 60)
        return f"🏃 Pace: {minutes}:{seconds:02d} per km\nSpeed: {a / b * 60:.1f} km/h"
    if not 0.5 < b < 2.5:
        return None
    return f"⚖️ BMI: {a / b ** 2:.1f}\nBMI doesn't separate muscle from fat, so it can mislead for athletes."


async def ask(message, context, task):
    context.user_data["waiting"] = task
    await message.reply_text(PROMPTS[task], reply_markup=ForceReply())
