import ast
import csv
import io
import json
import os
import random
import re
import string
import threading
from datetime import datetime, timedelta
from pathlib import Path

import qrcode
import telebot
from dotenv import load_dotenv
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from zoneinfo import ZoneInfo

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN")
if not TOKEN:
    raise RuntimeError("BOT_TOKEN is missing. Add it in Railway Variables.")

TZ = ZoneInfo(os.getenv("TIMEZONE", "Asia/Dushanbe"))
DATA_FILE = Path(os.getenv("DATA_FILE", "tasks.json"))
_FILE_LOCK = threading.RLock()

bot = telebot.TeleBot(TOKEN, parse_mode=None)

SAFE_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Num, ast.Constant,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.Pow, ast.USub, ast.UAdd,
    ast.FloorDiv, ast.Load, ast.Tuple
)

def ensure_storage():
    if not DATA_FILE.exists():
        DATA_FILE.write_text("{}", encoding="utf-8")

ensure_storage()

def load_tasks():
    with _FILE_LOCK:
        ensure_storage()
        try:
            return json.loads(DATA_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}

def save_tasks(data):
    with _FILE_LOCK:
        DATA_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def main_menu():
    kb = telebot.types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add("📋 Задачи", "⏰ Напоминания")
    kb.add("🔐 Генератор паролей", "🧮 Калькулятор")
    kb.add("📲 QR-код", "📝 Текст → PDF")
    kb.add("📤 Экспорт задач", "ℹ️ Помощь")
    return kb

def tasks_keyboard():
    kb = telebot.types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add("➕ Добавить задачу", "📄 Показать задачи")
    kb.add("❌ Удалить задачу", "✅ Завершить задачу")
    kb.add("◀️ Назад")
    return kb

def reminders_keyboard():
    kb = telebot.types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add("➕ Добавить напоминание", "📄 Показать напоминания")
    kb.add("◀️ Назад")
    return kb

def cancel_keyboard():
    kb = telebot.types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add("◀️ Назад")
    return kb

def user_tasks(chat_id):
    data = load_tasks()
    return data, str(chat_id), data.get(str(chat_id), [])

def escape_md(text):
    return re.sub(r"([_`*\[\]()~>#+\-=|{}.!])", r"\\\1", str(text))

def send_menu(chat_id, text="🏠 Главное меню"):
    bot.send_message(chat_id, text, reply_markup=main_menu())

@bot.message_handler(commands=["start"])
def start(message):
    bot.send_message(
        message.chat.id,
        "👋 Привет! Я MultiTool-Bot — многофункциональный помощник для задач, напоминаний, QR, PDF и быстрых вычислений.\n\nВыберите функцию ниже:",
        reply_markup=main_menu()
    )

@bot.message_handler(commands=["help"])
def help_command(message):
    help_msg(message)

@bot.message_handler(func=lambda m: m.text == "📋 Задачи")
def tasks_menu(message):
    bot.send_message(message.chat.id, "📋 Управление задачами:", reply_markup=tasks_keyboard())

@bot.message_handler(func=lambda m: m.text == "➕ Добавить задачу")
def add_task_start(message):
    msg = bot.send_message(message.chat.id, "Введите текст задачи:", reply_markup=cancel_keyboard())
    bot.register_next_step_handler(msg, add_task_finish)

def add_task_finish(message):
    if message.text == "◀️ Назад":
        send_menu(message.chat.id, "Вы вернулись в главное меню.")
        return
    text = (message.text or "").strip()
    if not text:
        bot.send_message(message.chat.id, "❌ Задача не может быть пустой.", reply_markup=tasks_keyboard())
        return
    data = load_tasks()
    user = str(message.chat.id)
    data.setdefault(user, []).append({"text": text, "reminder": None, "done": False, "created": datetime.now(TZ).strftime("%Y-%m-%d %H:%M")})
    save_tasks(data)
    bot.send_message(message.chat.id, "✅ Задача добавлена.", reply_markup=tasks_keyboard())

@bot.message_handler(func=lambda m: m.text == "📄 Показать задачи")
def show_tasks(message):
    data, user, tasks = user_tasks(message.chat.id)
    if not tasks:
        bot.send_message(message.chat.id, "У вас нет задач.", reply_markup=tasks_keyboard())
        return
    lines = ["📋 Ваши задачи:\n"]
    for i, t in enumerate(tasks, 1):
        status = "✅" if t.get("done") else "⬜"
        rem = f"\n   ⏰ {t['reminder']}" if t.get("reminder") else ""
        lines.append(f"{i}. {status} {t['text']}{rem}")
    bot.send_message(message.chat.id, "\n".join(lines), reply_markup=tasks_keyboard())

@bot.message_handler(func=lambda m: m.text in ["❌ Удалить задачу", "✅ Завершить задачу"])
def task_action_start(message):
    _, _, tasks = user_tasks(message.chat.id)
    if not tasks:
        bot.send_message(message.chat.id, "Нет задач.", reply_markup=tasks_keyboard())
        return
    action = "delete" if message.text.startswith("❌") else "done"
    text = "Введите номер задачи:\n" + "\n".join(f"{i}. {t['text']}" for i, t in enumerate(tasks, 1))
    msg = bot.send_message(message.chat.id, text, reply_markup=cancel_keyboard())
    bot.register_next_step_handler(msg, lambda m: task_action_finish(m, action))

def task_action_finish(message, action):
    if message.text == "◀️ Назад":
        send_menu(message.chat.id, "Вы вернулись в главное меню.")
        return
    data, user, tasks = user_tasks(message.chat.id)
    try:
        idx = int((message.text or "").strip()) - 1
        if not 0 <= idx < len(tasks):
            raise ValueError
        if action == "delete":
            removed = data[user].pop(idx)
            save_tasks(data)
            bot.send_message(message.chat.id, f"✅ Задача удалена: {removed['text']}", reply_markup=tasks_keyboard())
        else:
            data[user][idx]["done"] = True
            save_tasks(data)
            bot.send_message(message.chat.id, "✅ Задача отмечена как выполненная.", reply_markup=tasks_keyboard())
    except Exception:
        bot.send_message(message.chat.id, "❌ Введите правильный номер задачи.", reply_markup=tasks_keyboard())

@bot.message_handler(func=lambda m: m.text == "📤 Экспорт задач")
def export_tasks(message):
    _, _, tasks = user_tasks(message.chat.id)
    if not tasks:
        bot.send_message(message.chat.id, "Нет задач для экспорта.", reply_markup=main_menu())
        return
    bio = io.StringIO()
    writer = csv.writer(bio)
    writer.writerow(["№", "Задача", "Статус", "Напоминание", "Создано"])
    for i, t in enumerate(tasks, 1):
        writer.writerow([i, t.get("text", ""), "done" if t.get("done") else "active", t.get("reminder") or "", t.get("created") or ""])
    out = io.BytesIO(bio.getvalue().encode("utf-8-sig"))
    out.name = "tasks.csv"
    bot.send_document(message.chat.id, out, reply_markup=main_menu())

@bot.message_handler(func=lambda m: m.text == "⏰ Напоминания")
def reminders(message):
    bot.send_message(message.chat.id, "⏰ Управление напоминаниями:", reply_markup=reminders_keyboard())

@bot.message_handler(func=lambda m: m.text == "➕ Добавить напоминание")
def add_reminder_step1(message):
    _, _, tasks = user_tasks(message.chat.id)
    if not tasks:
        bot.send_message(message.chat.id, "У вас нет задач. Сначала добавьте задачу.", reply_markup=main_menu())
        return
    text = "Введите номер задачи для напоминания:\n" + "\n".join(f"{i}. {t['text']}" for i, t in enumerate(tasks, 1))
    msg = bot.send_message(message.chat.id, text, reply_markup=cancel_keyboard())
    bot.register_next_step_handler(msg, add_reminder_step2)

def add_reminder_step2(message):
    if message.text == "◀️ Назад":
        send_menu(message.chat.id, "Вы вернулись в главное меню.")
        return
    _, _, tasks = user_tasks(message.chat.id)
    try:
        idx = int((message.text or "").strip()) - 1
        if not 0 <= idx < len(tasks):
            raise ValueError
        msg = bot.send_message(message.chat.id, "Введите время в формате ЧЧ:ММ. Например: 18:30", reply_markup=cancel_keyboard())
        bot.register_next_step_handler(msg, lambda m: add_reminder_step3(m, idx))
    except Exception:
        bot.send_message(message.chat.id, "❌ Введите правильный номер задачи.", reply_markup=reminders_keyboard())

def schedule_reminder_once(chat_id, task_text, run_dt):
    delay = (run_dt - datetime.now(TZ)).total_seconds()
    if delay <= 0:
        return
    def job():
        try:
            bot.send_message(chat_id, f"⏰ Напоминание: {task_text}")
        except Exception as e:
            print("REMINDER ERROR:", e)
    threading.Timer(delay, job).start()

def add_reminder_step3(message, idx):
    if message.text == "◀️ Назад":
        send_menu(message.chat.id, "Вы вернулись в главное меню.")
        return
    try:
        h, m = map(int, (message.text or "").strip().split(":"))
        if not (0 <= h < 24 and 0 <= m < 60):
            raise ValueError
        now = datetime.now(TZ)
        run_dt = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if run_dt <= now:
            run_dt += timedelta(days=1)
        data, user, tasks = user_tasks(message.chat.id)
        if idx >= len(tasks):
            raise ValueError
        data[user][idx]["reminder"] = run_dt.strftime("%Y-%m-%d %H:%M")
        save_tasks(data)
        schedule_reminder_once(int(user), data[user][idx]["text"], run_dt)
        bot.send_message(message.chat.id, f"✅ Напоминание установлено на {run_dt.strftime('%Y-%m-%d %H:%M')} ({TZ.key})", reply_markup=reminders_keyboard())
    except Exception:
        bot.send_message(message.chat.id, "❌ Неверный формат времени. Пример: 18:30", reply_markup=reminders_keyboard())

@bot.message_handler(func=lambda m: m.text == "📄 Показать напоминания")
def show_reminders(message):
    _, _, tasks = user_tasks(message.chat.id)
    items = [(i + 1, t.get("text"), t.get("reminder")) for i, t in enumerate(tasks) if t.get("reminder")]
    if not items:
        bot.send_message(message.chat.id, "У вас нет напоминаний.", reply_markup=reminders_keyboard())
        return
    text = "⏰ Ваши напоминания:\n" + "\n".join(f"{i}. {txt} — {r}" for i, txt, r in items)
    bot.send_message(message.chat.id, text, reply_markup=reminders_keyboard())

def restore_scheduled_reminders():
    data = load_tasks()
    now = datetime.now(TZ)
    for user, tasks in data.items():
        for t in tasks:
            rem = t.get("reminder")
            if not rem:
                continue
            try:
                rd = datetime.strptime(rem, "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
                if rd > now:
                    schedule_reminder_once(int(user), t.get("text", "Задача"), rd)
            except Exception:
                pass

@bot.message_handler(func=lambda m: m.text == "🔐 Генератор паролей")
def gen_password(message):
    chars = string.ascii_letters + string.digits + "!@#$%^&*_-"
    pwd = "".join(random.SystemRandom().choice(chars) for _ in range(16))
    bot.send_message(message.chat.id, f"🔑 Ваш пароль:\n<code>{pwd}</code>", parse_mode="HTML", reply_markup=main_menu())

def safe_eval(expr):
    expr = expr.replace(",", ".")
    tree = ast.parse(expr, mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, SAFE_NODES):
            raise ValueError("unsafe expression")
    return eval(compile(tree, "<calc>", "eval"), {"__builtins__": {}}, {})

@bot.message_handler(func=lambda m: m.text == "🧮 Калькулятор")
def calc_start(message):
    msg = bot.send_message(message.chat.id, "Введите выражение. Например: 12+5*3", reply_markup=cancel_keyboard())
    bot.register_next_step_handler(msg, calc_finish)

def calc_finish(message):
    if message.text == "◀️ Назад":
        send_menu(message.chat.id, "Вы вернулись в главное меню.")
        return
    try:
        result = safe_eval((message.text or "").strip())
        bot.send_message(message.chat.id, f"🧮 Результат: {result}", reply_markup=main_menu())
    except Exception:
        bot.send_message(message.chat.id, "❌ Ошибка выражения. Используйте только числа и знаки + - * / ** ().", reply_markup=main_menu())

@bot.message_handler(func=lambda m: m.text == "📲 QR-код")
def qr_start(message):
    msg = bot.send_message(message.chat.id, "Введите текст или ссылку для QR-кода:", reply_markup=cancel_keyboard())
    bot.register_next_step_handler(msg, qr_finish)

def qr_finish(message):
    if message.text == "◀️ Назад":
        send_menu(message.chat.id, "Вы вернулись в главное меню.")
        return
    text = (message.text or "").strip()
    if not text:
        bot.send_message(message.chat.id, "❌ Текст не может быть пустым.", reply_markup=main_menu())
        return
    img = qrcode.make(text)
    bio = io.BytesIO()
    bio.name = "qr.png"
    img.save(bio, "PNG")
    bio.seek(0)
    bot.send_photo(message.chat.id, bio, caption="✅ Ваш QR-код", reply_markup=main_menu())

@bot.message_handler(func=lambda m: m.text == "📝 Текст → PDF")
def pdf_start(message):
    msg = bot.send_message(message.chat.id, "Введите текст для PDF:", reply_markup=cancel_keyboard())
    bot.register_next_step_handler(msg, pdf_finish)

def register_pdf_font():
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            pdfmetrics.registerFont(TTFont("AppFont", path))
            return "AppFont"
    return "Helvetica"

def pdf_finish(message):
    if message.text == "◀️ Назад":
        send_menu(message.chat.id, "Вы вернулись в главное меню.")
        return
    text = (message.text or "").strip()
    if not text:
        bot.send_message(message.chat.id, "❌ Текст не может быть пустым.", reply_markup=main_menu())
        return
    bio = io.BytesIO()
    c = canvas.Canvas(bio, pagesize=A4)
    font = register_pdf_font()
    c.setFont(font, 12)
    y = 800
    for raw_line in text.splitlines() or [text]:
        line = raw_line
        while len(line) > 85:
            c.drawString(40, y, line[:85])
            line = line[85:]
            y -= 18
            if y < 40:
                c.showPage(); c.setFont(font, 12); y = 800
        c.drawString(40, y, line)
        y -= 18
        if y < 40:
            c.showPage(); c.setFont(font, 12); y = 800
    c.save()
    bio.seek(0)
    bio.name = "document.pdf"
    bot.send_document(message.chat.id, bio, reply_markup=main_menu())

@bot.message_handler(func=lambda m: m.text == "ℹ️ Помощь")
def help_msg(message):
    text = (
        "📖 <b>Помощь MultiTool-Bot</b>\n\n"
        "📋 <b>Задачи</b> — добавить, показать, удалить и завершить задачи.\n"
        "⏰ <b>Напоминания</b> — напоминания по времени Asia/Dushanbe.\n"
        "🔐 <b>Генератор паролей</b> — надёжный пароль на 16 символов.\n"
        "🧮 <b>Калькулятор</b> — безопасный расчёт выражений.\n"
        "📲 <b>QR-код</b> — QR из текста или ссылки.\n"
        "📝 <b>Текст → PDF</b> — конвертация текста в PDF.\n"
        "📤 <b>Экспорт задач</b> — CSV-файл с задачами."
    )
    bot.send_message(message.chat.id, text, parse_mode="HTML", reply_markup=main_menu())

@bot.message_handler(func=lambda m: m.text == "◀️ Назад")
def go_back(message):
    send_menu(message.chat.id, "Вы вернулись в главное меню.")

@bot.message_handler(func=lambda m: True)
def fallback(message):
    bot.send_message(message.chat.id, "Выберите действие кнопками ниже 👇", reply_markup=main_menu())

if __name__ == "__main__":
    print("Bot is starting...")
    restore_scheduled_reminders()
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)
