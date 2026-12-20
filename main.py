import telebot
from telebot import types
import sqlite3
import time
import os
import re
import ast
import json
import secrets
import string
import threading
import requests
from datetime import timedelta

# ================= الإعدادات الأساسية =================
TOKEN = "9128221313:AAFY_2rrelGk6sKgsEbRp9VIbAnpCEr7L2k"
OWNER_ID = 6228758083
DEV_USERNAME = ""  # مثال: "username" بدون @
GEMINI_MODEL = "gemini-flash-lite-latest"
QUIZ_TOTAL_QUESTIONS = 5
MAX_CUSTOM_QUIZ_QUESTIONS = 25
SCAN_COOLDOWN_SECONDS = 7200  # قفل الصفقة/التنبيه على نفس العملة (ساعتان)
DEFAULT_INTERVAL_SECONDS = 900  # 15 دقيقة افتراضياً
ADMIN_HEADER = "📩 <b>رسالة من الإدارة:</b>"
# ======================================================

bot = telebot.TeleBot(TOKEN, parse_mode="HTML", threaded=True, num_threads=8)
DB_FILE = "bot_data.db"
START_TIME = time.time()

db_lock = threading.Lock()
state_lock = threading.Lock()
user_states = {}
spam_tracker = {}
start_tracker = {}
notified_pending = set()
ai_quiz_cache = {}
poll_to_user = {}
last_alert_time = {}
active_symbol_locks = {}
strategy_last_run = {}

MOD_PERM_LABELS = {
    "can_alerts": "🔔 التحكم بالإشعارات والتنبيهات",
    "can_content": "➕ إضافة الدروس والملفات",
    "can_strategy": "🔎 فحص قواعد الاستراتيجية",
    "can_broadcast": "📢 الإذاعة للأعضاء",
    "can_users": "👥 إدارة الأعضاء والطلبات",
}

SCOPE_LABELS = {
    "gold": "🥇 الذهب فقط",
    "gold_oil": "🥇🛢 الذهب والنفط",
    "forex": "💱 الفوركس",
    "all": "🌐 كل شيء",
}

INTERVAL_PRESETS = [
    (300, "⏱ كل 5 دقائق"),
    (900, "⏱ كل 15 دقيقة"),
    (1800, "⏱ كل 30 دقيقة"),
    (3600, "⏱ كل ساعة"),
    (7200, "⏱ كل ساعتين"),
    (14400, "⏱ كل 4 ساعات"),
]

DEFAULT_GEMINI_KEYS =

SCAN_ASSETS = [
    {"name": "الذهب (XAUUSD)", "type": "yahoo", "symbol": "GC=F", "cat": "gold"},
    {"name": "النفط (WTI)", "type": "yahoo", "symbol": "CL=F", "cat": "oil"},
    {"name": "الفضة (XAGUSD)", "type": "yahoo", "symbol": "SI=F", "cat": "metal"},
    {"name": "البيتكوين (BTCUSDT)", "type": "binance", "symbol": "BTCUSDT", "cat": "crypto"},
    {"name": "الإيثريوم (ETHUSDT)", "type": "binance", "symbol": "ETHUSDT", "cat": "crypto"},
    {"name": "اليورو/دولار (EURUSD)", "type": "yahoo", "symbol": "EURUSD=X", "cat": "forex"},
    {"name": "الباوند/دولار (GBPUSD)", "type": "yahoo", "symbol": "GBPUSD=X", "cat": "forex"},
    {"name": "الباوند/ين (GBPJPY)", "type": "yahoo", "symbol": "GBPJPY=X", "cat": "forex"},
]

# ================= إعداد قاعدة البيانات =================
def init_db():
    with db_lock:
        conn = sqlite3.connect(DB_FILE, timeout=30)
        c = conn.cursor()
        c.execute("PRAGMA journal_mode=WAL;")
        c.execute('''CREATE TABLE IF NOT EXISTS users (
                        user_id INTEGER PRIMARY KEY,
                        username TEXT,
                        first_name TEXT,
                        is_banned INTEGER DEFAULT 0,
                        is_approved INTEGER DEFAULT 0,
                        is_vip INTEGER DEFAULT 0,
                        vip_until REAL DEFAULT 0,
                        points INTEGER DEFAULT 0,
                        joined_at TEXT,
                        last_active TEXT,
                        quiz_count INTEGER DEFAULT 0,
                        quiz_date TEXT DEFAULT ''
                    )''')
        for col in [
            "is_approved INTEGER DEFAULT 0", "is_vip INTEGER DEFAULT 0",
            "points INTEGER DEFAULT 0", "last_active TEXT",
            "quiz_count INTEGER DEFAULT 0", "quiz_date TEXT DEFAULT ''"
        ]:
            try:
                c.execute(f"ALTER TABLE users ADD COLUMN {col}")
            except Exception:
                pass

        c.execute('''CREATE TABLE IF NOT EXISTS mods (user_id INTEGER PRIMARY KEY)''')
        c.execute('''CREATE TABLE IF NOT EXISTS mod_permissions (
                        user_id INTEGER,
                        perm_key TEXT,
                        enabled INTEGER DEFAULT 1,
                        PRIMARY KEY (user_id, perm_key)
                    )''')
        c.execute('''CREATE TABLE IF NOT EXISTS sections (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT UNIQUE
                    )''')
        c.execute('''CREATE TABLE IF NOT EXISTS content (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        section_id INTEGER,
                        title TEXT,
                        content_type TEXT,
                        file_id TEXT,
                        text_body TEXT,
                        added_by INTEGER,
                        created_at TEXT,
                        views INTEGER DEFAULT 0,
                        likes INTEGER DEFAULT 0
                    )''')
        for col in ["views INTEGER DEFAULT 0", "likes INTEGER DEFAULT 0"]:
            try:
                c.execute(f"ALTER TABLE content ADD COLUMN {col}")
            except Exception:
                pass

        c.execute('''CREATE TABLE IF NOT EXISTS favorites (
                        user_id INTEGER,
                        content_id INTEGER,
                        PRIMARY KEY (user_id, content_id)
                    )''')
        c.execute('''CREATE TABLE IF NOT EXISTS guest_codes (
                        code TEXT PRIMARY KEY,
                        days INTEGER DEFAULT 7,
                        is_used INTEGER DEFAULT 0,
                        used_by INTEGER DEFAULT 0,
                        created_at TEXT
                    )''')
        c.execute('''CREATE TABLE IF NOT EXISTS quiz_questions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        question TEXT,
                        opt_a TEXT,
                        opt_b TEXT,
                        opt_c TEXT,
                        correct TEXT
                    )''')
        c.execute('''CREATE TABLE IF NOT EXISTS system_keys (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        key_name TEXT,
                        key_value TEXT UNIQUE,
                        status TEXT DEFAULT 'active',
                        last_refresh TEXT
                    )''')
        c.execute('''CREATE TABLE IF NOT EXISTS strategies (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT,
                        mode TEXT DEFAULT 'alert_only',
                        scope TEXT DEFAULT 'all',
                        scan_interval_sec INTEGER DEFAULT 900,
                        rules_text TEXT,
                        is_active INTEGER DEFAULT 1,
                        created_at TEXT
                    )''')
        for col in [
            "scope TEXT DEFAULT 'all'",
            f"scan_interval_sec INTEGER DEFAULT {DEFAULT_INTERVAL_SECONDS}",
        ]:
            try:
                c.execute(f"ALTER TABLE strategies ADD COLUMN {col}")
            except Exception:
                pass

        c.execute('''CREATE TABLE IF NOT EXISTS strategy_lessons (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        strategy_id INTEGER,
                        lesson_number INTEGER,
                        title TEXT,
                        source_info TEXT,
                        rules_text TEXT,
                        created_at TEXT
                    )''')
        c.execute('''CREATE TABLE IF NOT EXISTS live_sessions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        title TEXT,
                        target_type TEXT,
                        target_id INTEGER,
                        target_name TEXT,
                        stream_url TEXT,
                        session_token TEXT,
                        notes TEXT,
                        is_live INTEGER DEFAULT 1,
                        started_by INTEGER,
                        started_at TEXT,
                        ended_at TEXT
                    )''')
        try:
            c.execute("ALTER TABLE live_sessions ADD COLUMN session_token TEXT")
        except Exception:
            pass
        c.execute('''CREATE TABLE IF NOT EXISTS error_logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        error_text TEXT,
                        created_at TEXT
                    )''')
        c.execute('''CREATE TABLE IF NOT EXISTS settings (
                        key TEXT PRIMARY KEY,
                        value TEXT
                    )''')

        defaults = {
            'maintenance': '0',
            'protect_content': '0',
            'require_approval': '1',
            'force_channel': '',
            'system_mode': 'free',
            'consultations': '1',
            'scanner_enabled': '1',
            'scanner_target': 'owner',
            'scanner_scope': 'gold',
            'dev_username': DEV_USERNAME,
            'welcome_msg': '👋 أهلاً بك يا <b>{name}</b>!\n\nمرحباً بك في أكاديمية وراصد التداول الاحترافي 📈\nاختر من القائمة بالأسفل:',
            'strategy_rules': '📜 <b>قواعد الاستراتيجية الأساسية:</b>\n1️⃣ تحديد الاتجاه العام ومنطقة الاهتمام (POI).\n2️⃣ انتظار سحب السيولة عند المنطقة.\n3️⃣ تأكيد الدخول بشمعة زخم/هيمنة واضحة.\n4️⃣ الالتزام بإدارة المخاطر (1% - 2% لكل صفقة).'
        }
        for k, v in defaults.items():
            c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))

        default_sections = [
            "📈 الاستراتيجيات",
            "🎥 الشروحات والفيديوهات",
            "📁 الملفات والكتب",
            "🔴 البث المباشر (لايف)"
        ]
        for sec in default_sections:
            c.execute("INSERT OR IGNORE INTO sections (name) VALUES (?)", (sec,))

        now_str = time.strftime("%Y-%m-%d %H:%M")
        for kname, kval in DEFAULT_GEMINI_KEYS:
            c.execute(
                "INSERT OR IGNORE INTO system_keys (key_name, key_value, status, last_refresh) VALUES (?, ?, 'active', ?)",
                (kname, kval, now_str)
            )

        conn.commit()
        conn.close()

init_db()

# ================= دوال قاعدة البيانات والمساعدة =================
def db_query(query, params=(), fetch=False, fetchone=False):
    with db_lock:
        conn = sqlite3.connect(DB_FILE, timeout=30)
        c = conn.cursor()
        c.execute(query, params)
        res = None
        if fetch:
            res = c.fetchall()
        elif fetchone:
            res = c.fetchone()
        conn.commit()
        conn.close()
        return res

def log_error(err_msg):
    try:
        db_query(
            "INSERT INTO error_logs (error_text, created_at) VALUES (?, ?)",
            (str(err_msg)[:500], time.strftime("%Y-%m-%d %H:%M:%S"))
        )
    except Exception:
        pass

def get_setting(key):
    res = db_query("SELECT value FROM settings WHERE key=?", (key,), fetchone=True)
    return res[0] if res else ''

def set_setting(key, value):
    db_query("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, str(value)))

def send_admin_header_message(uid, body_text, reply_markup=None):
    formatted = f"{ADMIN_HEADER}\n\n{body_text}"
    return bot.send_message(uid, formatted, reply_markup=reply_markup)

def format_interval(seconds):
    sec = max(60, int(seconds or DEFAULT_INTERVAL_SECONDS))
    if sec % 3600 == 0:
        hrs = sec // 3600
        return f"كل {hrs} ساعة" if hrs > 1 else "كل ساعة"
    mins = sec // 60
    return f"كل {mins} دقيقة"

def ensure_mod_perms(uid):
    for key in MOD_PERM_LABELS:
        default_val = 1 if key in ("can_alerts", "can_content", "can_strategy") else 0
        db_query(
            "INSERT OR IGNORE INTO mod_permissions (user_id, perm_key, enabled) VALUES (?, ?, ?)",
            (uid, key, default_val)
        )

def mod_has_perm(uid, perm_key):
    if is_owner(uid):
        return True
    if not is_mod(uid):
        return False
    ensure_mod_perms(uid)
    row = db_query(
        "SELECT enabled FROM mod_permissions WHERE user_id=? AND perm_key=?",
        (uid, perm_key),
        fetchone=True
    )
    return bool(row and row[0] == 1)

def rebuild_strategy_rules(strategy_id):
    strat = db_query("SELECT name, rules_text FROM strategies WHERE id=?", (strategy_id,), fetchone=True)
    if not strat:
        return
    lessons = db_query(
        "SELECT lesson_number, title, rules_text FROM strategy_lessons WHERE strategy_id=? ORDER BY lesson_number ASC, id ASC",
        (strategy_id,),
        fetch=True
    )
    if not lessons:
        return
    parts = []
    for lnum, ltitle, lrules in lessons:
        parts.append(f"📘 <b>الدرس {lnum} - {ltitle}:</b>\n{lrules}")
    merged = "\n\n━━━━━━━━━━━━━━━━━━\n\n".join(parts)
    db_query("UPDATE strategies SET rules_text=? WHERE id=?", (merged, strategy_id))

def batch_count_markup(prefix):
    markup = types.InlineKeyboardMarkup(row_width=5)
    buttons = [
        types.InlineKeyboardButton(f"{i} ملف" if i == 1 else f"{i} ملفات", callback_data=f"{prefix}_{i}")
        for i in range(1, 11)
    ]
    markup.add(*buttons)
    markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="unified_hub"))
    return markup

def quiz_count_markup():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("3 أسئلة", callback_data="ai_quiz_count_3"),
        types.InlineKeyboardButton("5 أسئلة", callback_data="ai_quiz_count_5"),
        types.InlineKeyboardButton("10 أسئلة", callback_data="ai_quiz_count_10"),
        types.InlineKeyboardButton("15 سؤالاً", callback_data="ai_quiz_count_15"),
    )
    markup.add(types.InlineKeyboardButton("✍️ تحديد عدد مخصص", callback_data="ai_quiz_count_custom"))
    markup.add(types.InlineKeyboardButton("🔙 القائمة الرئيسية", callback_data="back_home"))
    return markup

def is_owner(uid): return uid == OWNER_ID
def is_mod(uid): return db_query("SELECT 1 FROM mods WHERE user_id=?", (uid,), fetchone=True) is not None
def is_staff(uid): return is_owner(uid) or is_mod(uid)

def is_banned(uid):
    if is_owner(uid): return False
    res = db_query("SELECT is_banned FROM users WHERE user_id=?", (uid,), fetchone=True)
    return res is not None and res[0] == 1

def is_approved_user(uid):
    if is_staff(uid): return True
    if get_setting("require_approval") == "0": return True
    res = db_query("SELECT is_approved FROM users WHERE user_id=?", (uid,), fetchone=True)
    return res is not None and res[0] == 1

def is_vip_user(uid):
    if is_staff(uid): return True
    if get_setting("system_mode") == "free": return True
    res = db_query("SELECT is_vip, vip_until FROM users WHERE user_id=?", (uid,), fetchone=True)
    if not res: return False
    return res[0] == 1 or (res[1] and res[1] > time.time())

def check_force_sub(uid):
    if is_staff(uid): return True
    ch = get_setting("force_channel").strip()
    if not ch: return True
    try:
        member = bot.get_chat_member(ch, uid)
        return member.status in ['creator', 'administrator', 'member']
    except Exception:
        return True

def check_spam(uid):
    if is_staff(uid): return False
    now = time.time()
    with state_lock:
        if now - spam_tracker.get(uid, 0) < 1.0:
            return True
        spam_tracker[uid] = now
    return False

def register_user(user):
    now_str = time.strftime("%Y-%m-%d %H:%M")
    approved_default = 1 if is_staff(user.id) else 0
    db_query(
        "INSERT OR IGNORE INTO users (user_id, username, first_name, is_approved, joined_at, last_active) VALUES (?, ?, ?, ?, ?, ?)",
        (user.id, user.username or "", user.first_name or "", approved_default, now_str, now_str)
    )
    db_query(
        "UPDATE users SET username=?, first_name=?, last_active=? WHERE user_id=?",
        (user.username or "", user.first_name or "", now_str, user.id)
    )

def notify_owner_approval(user):
    with state_lock:
        if user.id in notified_pending:
            return
        notified_pending.add(user.id)
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("✅ قبول العضو", callback_data=f"approve_user_{user.id}"),
        types.InlineKeyboardButton("❌ رفض وحظر", callback_data=f"reject_user_{user.id}")
    )
    txt = (
        "🔔 <b>طلب انضمام جديد ينتظر موافقتك:</b>\n\n"
        f"👤 الاسم: <b>{user.first_name or '-'}</b>\n"
        f"🔗 اليوزر: @{user.username or 'لا يوجد'}\n"
        f"🆔 الآيدي: <code>{user.id}</code>\n"
        f"🕒 الوقت: <code>{time.strftime('%Y-%m-%d %H:%M')}</code>"
    )
    try:
        bot.send_message(OWNER_ID, txt, reply_markup=markup)
    except Exception:
        pass

def send_menu(uid, text, markup, call_id=None):
    if call_id:
        try:
            bot.answer_callback_query(call_id)
        except Exception:
            pass
    try:
        bot.send_message(uid, text, reply_markup=markup)
    except Exception as e:
        log_error(f"SendMenu({uid}): {e}")

def format_duration(seconds):
    sec = max(0, int(seconds))
    mins, rem = divmod(sec, 60)
    if mins == 0:
        return f"{rem} ثانية"
    return f"{mins} دقيقة و {rem} ثانية"

def build_live_room_url(session_id, token_str):
    return f"https://meet.jit.si/academy-live-{session_id}-{token_str}"

def get_live_entry_button(session_id, title, stream_url):
    bot_user = ""
    try:
        bot_user = (bot.get_me().username or "").strip()
    except Exception:
        bot_user = ""
    if bot_user:
        return types.InlineKeyboardButton(
            f"🔴 دخول البث المباشر: {title[:20]}",
            url=f"https://t.me/{bot_user}?start=live_{session_id}"
        )
    return types.InlineKeyboardButton(f"🔴 دخول البث المباشر: {title[:20]}", url=stream_url)

def publish_live_session(uid, state):
    title = state.get("live_title", "بث مباشر تعليمي")
    target_type = state.get("target_type", "general")
    target_id = state.get("target_id", 0)
    target_name = state.get("target_name", "عام")
    raw_url = (state.get("stream_url") or "").strip()
    notes = (state.get("notes") or "").strip()

    now_str = time.strftime("%Y-%m-%d %H:%M")
    token_str = secrets.token_hex(4)
    db_query(
        "INSERT INTO live_sessions (title, target_type, target_id, target_name, stream_url, session_token, notes, is_live, started_by, started_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
        (title, target_type, target_id, target_name, "", token_str, notes, uid, now_str)
    )
    session_id = db_query("SELECT last_insert_rowid()", fetchone=True)[0]
    stream_url = raw_url if raw_url.startswith("http") else build_live_room_url(session_id, token_str)
    db_query("UPDATE live_sessions SET stream_url=? WHERE id=?", (stream_url, session_id))

    def broadcast_live_bg():
        users = db_query("SELECT user_id FROM users WHERE is_banned=0 AND is_approved=1", fetch=True)
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(get_live_entry_button(session_id, title, stream_url))
        msg = (
            f"🔴🎥 <b>بدأ بث مباشر حقيقي الآن!</b>\n"
            f"━━━━━━━━━━━━━━\n"
            f"📌 العنوان: <b>{title}</b>\n"
            f"📚 الربط: <b>{target_name}</b>\n"
            f"📝 ملاحظات: {notes or 'شرح مباشر وتطبيق عملي'}\n"
            f"🕒 الوقت: <code>{now_str}</code>"
        )
        sent = 0
        for (u,) in users:
            try:
                send_admin_header_message(u, msg, reply_markup=markup)
                sent += 1
            except Exception:
                pass
        owner_markup = types.InlineKeyboardMarkup(row_width=1)
        owner_markup.add(
            types.InlineKeyboardButton("🔴 فتح غرفة البث الآن", url=stream_url),
            types.InlineKeyboardButton("✏️ تحديث رابط البث", callback_data=f"edit_live_url_{session_id}"),
            types.InlineKeyboardButton("⏹ إنهاء البث المباشر", callback_data=f"end_live_{session_id}"),
            types.InlineKeyboardButton("🔙 لوحة التحكم", callback_data="owner_panel" if is_owner(uid) else "mod_panel")
        )
        bot.send_message(
            uid,
            f"✅ <b>تم إطلاق البث المباشر (#{session_id}) وإشعار {sent} عضو!</b>\n🔗 الرابط: <code>{stream_url}</code>",
            reply_markup=owner_markup
        )

    threading.Thread(target=broadcast_live_bg, daemon=True).start()

def generate_and_start_ai_quiz(uid, question_count, q_cnt, today):
    bot.send_message(uid, f"⏳ <b>الذكاء الاصطناعي يقرأ شروط الاستراتيجية ويجهز لك {question_count} أسئلة...</b>")

    def generate_quiz_task():
        rules = get_setting("strategy_rules")
        prompt = (
            f"بناءً على قواعد استراتيجية التداول التالية:\n{rules}\n\n"
            f"صمم {question_count} أسئلة اختيار من متعدد عملية لقياس فهم المتداول.\n"
            "أجب بصيغة JSON فقط بدون أي نص إضافي:\n"
            '{"questions": [{"q": "نص السؤال", "a": "الخيار أ", "b": "الخيار ب", "c": "الخيار ج", "correct": "A", "exp": "شرح مختصر"}]}'
        )
        resp, err = call_gemini_ai(prompt)
        questions = []
        if resp and not err:
            try:
                clean = resp.strip().replace("```json", "").replace("```", "").strip()
                parsed = json.loads(clean)
                raw_qs = parsed.get("questions") if isinstance(parsed, dict) else parsed
                if isinstance(raw_qs, list):
                    for item in raw_qs[:question_count]:
                        if all(k in item for k in ("q", "a", "b", "c", "correct")):
                            questions.append({
                                "q": str(item["q"]),
                                "a": str(item["a"]),
                                "b": str(item["b"]),
                                "c": str(item["c"]),
                                "correct": str(item["correct"]).strip().upper()[:1],
                                "exp": str(item.get("exp", "")),
                            })
            except Exception as e:
                log_error(f"AIQuizBatchParse: {e}")

        if not questions:
            send_menu(uid, f"⚠️ {err or 'تعذر توليد أسئلة الاختبار، حاول مرة أخرى.'}", main_menu(uid))
            return

        db_query("UPDATE users SET quiz_count=?, quiz_date=? WHERE user_id=?", (q_cnt + 1, today, uid))
        with state_lock:
            ai_quiz_cache[uid] = {
                "questions": questions,
                "current": 0,
                "correct_count": 0,
                "wrong_count": 0,
                "points_earned": 0,
                "started_at": time.time(),
            }
        send_next_quiz_poll(uid)

    threading.Thread(target=generate_quiz_task, daemon=True).start()

def send_next_quiz_poll(uid):
    with state_lock:
        session = ai_quiz_cache.get(uid)
        if not session:
            return
        idx = session["current"]
        questions = session["questions"]
    total = len(questions)
    if idx >= total:
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(types.InlineKeyboardButton("📊 عرض نتيجتي في هذا الاختبار", callback_data="ai_quiz_result"))
        markup.add(types.InlineKeyboardButton("🔙 القائمة الرئيسية", callback_data="back_home"))
        bot.send_message(
            uid,
            f"🎉🎊 <b>اكتملت جميع أسئلة الاختبار ({total}/{total})!</b>\n"
            "بعد حل الأسئلة، اضغط على الزر أدناه لعرض نتيجتك في هذا الاختبار.",
            reply_markup=markup
        )
        return

    qdata = questions[idx]
    question_text = f"س{idx + 1}/{total}: {qdata['q']}"[:295]
    options = [qdata["a"][:95], qdata["b"][:95], qdata["c"][:95]]
    correct_idx = {"A": 0, "B": 1, "C": 2}.get(qdata["correct"], 0)
    explanation = (qdata.get("exp") or "")[:195] or None

    poll_msg = bot.send_poll(
        chat_id=uid,
        question=question_text,
        options=options,
        type="quiz",
        correct_option_id=correct_idx,
        explanation=explanation,
        is_anonymous=False,
    )
    with state_lock:
        poll_to_user[poll_msg.poll.id] = (uid, idx, correct_idx)

# ================= معالجة روابط الفيديو (Google Drive / مباشر) =================
def extract_url(text):
    if not text:
        return None
    m = re.search(r'(https?://\S+)', text.strip())
    return m.group(1) if m else None

def normalize_video_url(url):
    if "/drive/folders/" in url or ("drive.google.com/drive/u/" in url and "/folders/" in url):
        return None, "الرابط المرسل هو مجلد (Folder) وليس ملف فيديو مباشراً. افتح الفيديو داخل Drive واختر مشاركة -> نسخ رابط الملف."
    m = re.search(r'drive\.google\.com/file/d/([a-zA-Z0-9_-]+)', url)
    if not m:
        m = re.search(r'[?&]id=([a-zA-Z0-9_-]+)', url)
    if m:
        file_id = m.group(1)
        return f"https://drive.google.com/uc?export=download&id={file_id}", None
    return url, None

def download_video_from_url(url, out_path):
    direct_url, err = normalize_video_url(url)
    if err:
        return False, err
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        session = requests.Session()
        resp = session.get(direct_url, headers=headers, stream=True, timeout=60)
        if "confirm=" in resp.text or resp.headers.get("Content-Type", "").startswith("text/html"):
            m_confirm = re.search(r'confirm=([0-9A-Za-z_-]+)', resp.text)
            if m_confirm:
                resp = session.get(f"{direct_url}&confirm={m_confirm.group(1)}", headers=headers, stream=True, timeout=60)
        content_type = resp.headers.get("Content-Type", "").lower()
        if resp.status_code != 200 or "text/html" in content_type:
            return False, "تعذر تنزيل ملف الفيديو من الرابط. تأكد أن صلاحية الملف هي (أي شخص لديه الرابط - مشاهد) وأنه رابط ملف وليس صفحة أو مجلد."
        total = 0
        with open(out_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=1024 * 512):
                if chunk:
                    f.write(chunk)
                    total += len(chunk)
        if total < 1024:
            return False, "الملف الذي تم تنزيله فارغ أو غير صالح."
        return True, None
    except Exception as e:
        log_error(f"DownloadVideoURL: {e}")
        return False, "حدث خطأ أثناء تحميل الفيديو من الرابط."

# ================= محرك الذكاء الاصطناعي =================
def call_gemini_ai(prompt_text):
    keys = db_query("SELECT id, key_value FROM system_keys WHERE status='active'", fetch=True)
    if not keys:
        return None, "لا توجد مفاتيح ذكاء اصطناعي نشطة مسجلة في لوحة المالك."

    payload = {
        "contents": [{"parts": [{"text": prompt_text}]}],
        "generationConfig": {"temperature": 0.4}
    }

    for kid, kval in keys:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={kval}"
        try:
            r = requests.post(url, json=payload, timeout=25)
            if r.status_code == 200:
                data = r.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"]
                return text, None
            if r.status_code in [400, 403, 429]:
                if r.status_code in [400, 403]:
                    db_query("UPDATE system_keys SET status='error' WHERE id=?", (kid,))
                continue
        except Exception as e:
            log_error(f"AI Key {kid}: {e}")
            continue
    return None, "جميع مفاتيح الذكاء الاصطناعي مشغولة أو تحتاج لإعادة تنشيط."

def analyze_video_with_gemini(video_path, strategy_name, mode):
    keys = db_query("SELECT id, key_value FROM system_keys WHERE status='active'", fetch=True)
    if not keys:
        return None, "لا توجد مفاتيح ذكاء اصطناعي نشطة."

    mode_desc = (
        "استخراج شروط التحقق فقط للتنبيه بدون شراء أو بيع"
        if mode == "alert_only"
        else "استخراج شروط الدخول الدقيقة وتحديد الشراء/البيع والوقف والأهداف"
    )
    prompt = (
        f"أنت خبير تحليل فني. شاهد واستمع لهذا الفيديو الذي يشرح استراتيجية التداول ({strategy_name}).\n"
        f"المطلوب: استخرج قواعد الاستراتيجية كاملة وبالتفصيل من الألف إلى الياء لتطبيقها بحذافيرها ({mode_desc}).\n"
        "اكتب القواعد بشكل نقاط واضحة ومحددة (الفريم، الاتجاه، مناطق الاهتمام، السيولة، شروط التأكيد، شروط الدخول، وقف الخسارة، الأهداف، والإلغاء)."
    )

    for kid, kval in keys:
        try:
            file_size = os.path.getsize(video_path)
            init_url = f"https://generativelanguage.googleapis.com/upload/v1beta/files?key={kval}"
            headers = {
                "X-Goog-Upload-Protocol": "resumable",
                "X-Goog-Upload-Command": "start",
                "X-Goog-Upload-Header-Content-Length": str(file_size),
                "X-Goog-Upload-Header-Content-Type": "video/mp4",
                "Content-Type": "application/json",
            }
            r_init = requests.post(init_url, headers=headers, json={"file": {"display_name": strategy_name}}, timeout=30)
            if r_init.status_code != 200:
                continue
            upload_url = r_init.headers.get("X-Goog-Upload-URL")

            up_headers = {
                "Content-Length": str(file_size),
                "X-Goog-Upload-Offset": "0",
                "X-Goog-Upload-Command": "upload, finalize",
            }
            with open(video_path, "rb") as f:
                r_up = requests.post(upload_url, headers=up_headers, data=f, timeout=300)
            if r_up.status_code != 200:
                continue

            file_info = r_up.json().get("file", {})
            file_uri = file_info.get("uri")
            file_name = file_info.get("name")

            for _ in range(40):
                st = requests.get(f"https://generativelanguage.googleapis.com/v1beta/{file_name}?key={kval}", timeout=15).json()
                if st.get("state") in ["ACTIVE", "FAILED"]:
                    break
                time.sleep(3)

            gen_url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={kval}"
            payload = {
                "contents": [{
                    "parts": [
                        {"file_data": {"mime_type": "video/mp4", "file_uri": file_uri}},
                        {"text": prompt}
                    ]
                }]
            }
            r_gen = requests.post(gen_url, json=payload, timeout=180)
            if r_gen.status_code == 200:
                text = r_gen.json()["candidates"][0]["content"]["parts"][0]["text"]
                try:
                    requests.delete(f"https://generativelanguage.googleapis.com/v1beta/{file_name}?key={kval}", timeout=10)
                except Exception:
                    pass
                return text, None
        except Exception as e:
            log_error(f"VideoAI Key {kid}: {e}")
            continue
    return None, "فشل تحليل الفيديو بجميع المفاتيح النشطة."

def process_batch_items_for_strategy(uid, strategy_id, strategy_name, strategy_mode, items, start_lesson_num, is_new_strategy=False):
    now_str = time.strftime("%Y-%m-%d %H:%M")
    saved_count = 0
    errors = []

    for idx, item in enumerate(items):
        lesson_num = start_lesson_num + idx
        lesson_title = f"الدرس {lesson_num}"
        temp_path = f"temp_strat_{uid}_{strategy_id}_{lesson_num}_{int(time.time())}.mp4"

        try:
            if item["kind"] == "telegram":
                file_info = bot.get_file(item["file_id"])
                downloaded = bot.download_file(file_info.file_path)
                with open(temp_path, "wb") as f:
                    f.write(downloaded)
                source_info = "ملف تيليجرام"
            else:
                ok, err = download_video_from_url(item["url"], temp_path)
                if not ok:
                    errors.append(f"{lesson_title}: {err}")
                    continue
                source_info = item["url"]

            rules, ai_err = analyze_video_with_gemini(temp_path, f"{strategy_name} - {lesson_title}", strategy_mode)
            if ai_err or not rules:
                errors.append(f"{lesson_title}: {ai_err or 'تعذر استخراج القواعد'}")
                continue

            db_query(
                "INSERT INTO strategy_lessons (strategy_id, lesson_number, title, source_info, rules_text, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (strategy_id, lesson_num, lesson_title, source_info, rules, now_str)
            )
            saved_count += 1
        except Exception as e:
            log_error(f"BatchLesson({strategy_id},{lesson_num}): {e}")
            errors.append(f"{lesson_title}: خطأ غير متوقع")
        finally:
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except Exception:
                pass

    if saved_count > 0:
        rebuild_strategy_rules(strategy_id)
    elif is_new_strategy:
        db_query("DELETE FROM strategies WHERE id=?", (strategy_id,))

    m_lbl = "🔔 تنبيه فقط" if strategy_mode == "alert_only" else "🎯 توصية شراء/بيع"
    summary = (
        f"✅ <b>اكتملت معالجة الدفعة للاستراتيجية: {strategy_name}</b>\n"
        f"⚙️ النوع: <b>{m_lbl}</b>\n"
        f"📚 الدروس المحفوظة والمدمجة: <b>{saved_count}/{len(items)}</b>\n"
    )
    if errors:
        summary += "\n⚠️ <b>ملاحظات:</b>\n" + "\n".join(f"• {e}" for e in errors[:5])
    bot.send_message(uid, summary, reply_markup=owner_menu())

# ================= محرك الراصد الذكي للأسواق =================
def get_strategy_assets(strategy_scope):
    scope = strategy_scope if strategy_scope in SCOPE_LABELS else (get_setting("scanner_scope") or "all")
    if scope == "gold":
        return [a for a in SCAN_ASSETS if a["cat"] == "gold"]
    if scope == "gold_oil":
        return [a for a in SCAN_ASSETS if a["cat"] in ("gold", "oil")]
    if scope == "forex":
        return [a for a in SCAN_ASSETS if a["cat"] == "forex"]
    return SCAN_ASSETS

def is_symbol_locked(symbol, direction=None):
    now = time.time()
    with state_lock:
        lock_info = active_symbol_locks.get(symbol)
        if not lock_info:
            return False
        if now >= lock_info.get("until", 0):
            active_symbol_locks.pop(symbol, None)
            return False
        if direction and lock_info.get("direction") and lock_info["direction"] != direction:
            return True
    return True

def fetch_candles(asset):
    try:
        if asset["type"] == "binance":
            r = requests.get(
                f"https://api.binance.com/api/v3/klines?symbol={asset['symbol']}&interval=15m&limit=12",
                timeout=10
            )
            if r.status_code == 200:
                rows = r.json()
                return [f"O:{float(x[1]):.2f} H:{float(x[2]):.2f} L:{float(x[3]):.2f} C:{float(x[4]):.2f}" for x in rows]
        else:
            headers = {"User-Agent": "Mozilla/5.0"}
            r = requests.get(
                f"https://query1.finance.yahoo.com/v8/finance/chart/{asset['symbol']}?interval=15m&range=1d",
                headers=headers,
                timeout=10
            )
            if r.status_code == 200:
                q = r.json()["chart"]["result"][0]["indicators"]["quote"][0]
                candles = []
                n = len(q["close"])
                for i in range(max(0, n - 12), n):
                    if q["close"][i] is not None:
                        candles.append(f"O:{q['open'][i]:.4f} H:{q['high'][i]:.4f} L:{q['low'][i]:.4f} C:{q['close'][i]:.4f}")
                return candles
    except Exception as e:
        log_error(f"Fetch({asset['symbol']}): {e}")
    return []

def dispatch_smart_alert(alert_msg):
    target = get_setting("scanner_target") or "owner"
    recipients = set()
    if target == "owner":
        recipients.add(OWNER_ID)
    elif target == "staff":
        recipients.add(OWNER_ID)
        for (m,) in db_query("SELECT user_id FROM mods", fetch=True):
            recipients.add(m)
    else:
        recipients.add(OWNER_ID)
        for (u,) in db_query("SELECT user_id FROM users WHERE is_banned=0 AND is_approved=1", fetch=True):
            recipients.add(u)

    for r_id in recipients:
        try:
            bot.send_message(r_id, alert_msg)
        except Exception:
            pass

def run_market_scan(manual_uid=None, only_strategy_id=None):
    rows = db_query(
        "SELECT id, name, mode, COALESCE(scope, 'all'), COALESCE(scan_interval_sec, ?), rules_text "
        "FROM strategies WHERE is_active=1 ORDER BY id ASC",
        (DEFAULT_INTERVAL_SECONDS,),
        fetch=True
    )
    if only_strategy_id is not None:
        rows = [r for r in rows if r[0] == only_strategy_id]

    if not rows:
        if only_strategy_id is None:
            rules = get_setting("strategy_rules")
            rows = [(0, "الاستراتيجية الأساسية", "signal", get_setting("scanner_scope") or "gold", DEFAULT_INTERVAL_SECONDS, rules)]
        else:
            if manual_uid:
                bot.send_message(manual_uid, "⚠️ الاستراتيجية غير موجودة أو متوقفة.", reply_markup=owner_menu())
            return

    now = time.time()
    claimed_symbols_this_round = set()
    found_any = 0

    for sid, sname, smode, sscope, interval_sec, srules in rows:
        interval_sec = max(60, int(interval_sec or DEFAULT_INTERVAL_SECONDS))
        if not manual_uid and only_strategy_id is None:
            with state_lock:
                last_run = strategy_last_run.get(sid, 0)
            if (now - last_run) < interval_sec:
                continue
        with state_lock:
            strategy_last_run[sid] = now

        assets_to_scan = get_strategy_assets(sscope)
        for asset in assets_to_scan:
            sym = asset["symbol"]
            if sym in claimed_symbols_this_round:
                continue
            if not manual_uid and is_symbol_locked(sym):
                continue
            with state_lock:
                last_t = last_alert_time.get(sym, 0)
            if not manual_uid and (now - last_t < SCAN_COOLDOWN_SECONDS):
                continue

            candles = fetch_candles(asset)
            if not candles:
                continue

            if smode == "alert_only":
                prompt = (
                    f"أنت محلل تداول صارم. الاستراتيجية: {sname}\nالقواعد:\n{srules}\n\n"
                    f"آخر 12 شمعة (15 دقيقة) لأصل ({asset['name']}):\n" + "\n".join(candles) + "\n\n"
                    "ممنوع إعطاء توصية شراء أو بيع. فقط تحقق هل الشروط متحققة أم لا.\n"
                    'أجب بـ JSON فقط بدون أي نص إضافي: {"match": true أو false, "reason": "الشروط المتحققة بالتفصيل"}'
                )
            else:
                prompt = (
                    f"أنت محلل تداول صارم. الاستراتيجية: {sname}\nالقواعد:\n{srules}\n\n"
                    f"آخر 12 شمعة (15 دقيقة) لأصل ({asset['name']}):\n" + "\n".join(candles) + "\n\n"
                    "إذا توفرت شروط الاستراتيجية كاملة أعطِ توصية دخول.\n"
                    'أجب بـ JSON فقط بدون أي نص إضافي: {"match": true أو false, "direction": "شراء" أو "بيع", "entry": "سعر الدخول", "sl": "وقف الخسارة", "tp": "الهدف", "reason": "سبب الدخول وفق الاستراتيجية"}'
                )

            resp, err = call_gemini_ai(prompt)
            if err or not resp:
                if manual_uid:
                    bot.send_message(manual_uid, f"⚠️ تعذر الفحص: {err}", reply_markup=owner_menu())
                    return
                break
            try:
                clean = resp.strip().replace("```json", "").replace("```", "").strip()
                res = json.loads(clean)
                if res.get("match") is True:
                    direction = str(res.get("direction", "alert")).strip()
                    if not manual_uid and is_symbol_locked(sym, direction):
                        continue
                    found_any += 1
                    claimed_symbols_this_round.add(sym)
                    with state_lock:
                        last_alert_time[sym] = time.time()
                        active_symbol_locks[sym] = {
                            "direction": direction,
                            "strategy_id": sid,
                            "until": time.time() + SCAN_COOLDOWN_SECONDS,
                        }
                    if smode == "alert_only":
                        msg = (
                            f"🔔 <b>تنبيه تحقق شروط (بدون توصية)</b>\n"
                            f"━━━━━━━━━━━━━━\n"
                            f"📘 الاستراتيجية: <b>{sname}</b>\n"
                            f"📌 الأصل: <b>{asset['name']}</b>\n"
                            f"✅ الشروط المتحققة:\n{res.get('reason', '')}\n"
                            f"━━━━━━━━━━━━━━\n"
                            f"🕒 الوقت: <code>{time.strftime('%H:%M')}</code>"
                        )
                    else:
                        msg = (
                            f"🎯⚡ <b>توصية دخول وفق الاستراتيجية</b>\n"
                            f"━━━━━━━━━━━━━━\n"
                            f"📘 الاستراتيجية: <b>{sname}</b>\n"
                            f"📌 الأصل: <b>{asset['name']}</b>\n"
                            f"📈 الأمر: <b>{direction}</b>\n"
                            f"💵 الدخول: <code>{res.get('entry', '-')}</code>\n"
                            f"🛑 وقف الخسارة: <code>{res.get('sl', '-')}</code>\n"
                            f"🏁 الهدف: <code>{res.get('tp', '-')}</code>\n"
                            f"🧠 التحليل:\n{res.get('reason', '')}\n"
                            f"━━━━━━━━━━━━━━\n"
                            f"🕒 الوقت: <code>{time.strftime('%H:%M')}</code>"
                        )
                    dispatch_smart_alert(msg)
            except Exception as e:
                log_error(f"ScanParse({sym}): {e}")
            time.sleep(2)

    if manual_uid:
        bot.send_message(
            manual_uid,
            f"✅ اكتمل الفحص. الفرص/التنبيهات المكتشفة: <b>{found_any}</b>",
            reply_markup=owner_menu()
        )

def scanner_loop():
    while True:
        try:
            if get_setting("scanner_enabled") == "1":
                run_market_scan()
        except Exception as e:
            log_error(f"ScannerLoop: {e}")
        time.sleep(60)

# ================= القوائم =================
def main_menu(uid):
    markup = types.InlineKeyboardMarkup(row_width=2)
    live_rows = db_query("SELECT id, title, stream_url FROM live_sessions WHERE is_live=1 ORDER BY id DESC LIMIT 1", fetch=True)
    if live_rows:
        lid, ltitle, lurl = live_rows[0]
        markup.add(get_live_entry_button(lid, ltitle, lurl))
    markup.add(
        types.InlineKeyboardButton("📚 الأكاديمية والأقسام", callback_data="browse_sections")
    )
    markup.add(
        types.InlineKeyboardButton("🤖 اختبار الاستراتيجية (AI)", callback_data="start_ai_quiz"),
        types.InlineKeyboardButton("🧮 حاسبة اللوت", callback_data="lot_calc")
    )
    markup.add(
        types.InlineKeyboardButton("🔍 بحث ذكي", callback_data="search_content"),
        types.InlineKeyboardButton("⭐ المفضلة", callback_data="my_favorites")
    )
    markup.add(
        types.InlineKeyboardButton("📞 طلب استشارة", callback_data="contact_admin"),
        types.InlineKeyboardButton("🆘 الطوارئ النفسية", callback_data="psych_help")
    )
    dev_user = get_setting("dev_username").strip().lstrip("@")
    if dev_user:
        markup.add(types.InlineKeyboardButton("✉️ تواصل مع المطور / المالك", url=f"https://t.me/{dev_user}"))
    else:
        markup.add(types.InlineKeyboardButton("✉️ تواصل مع المطور / المالك", url=f"tg://user?id={OWNER_ID}"))
    markup.add(
        types.InlineKeyboardButton("👤 حسابي ونقاطي", callback_data="my_profile")
    )
    if is_mod(uid) and not is_owner(uid):
        markup.add(types.InlineKeyboardButton("🛠 لوحة المشرف", callback_data="mod_panel"))
    if is_owner(uid):
        markup.add(types.InlineKeyboardButton("👑 لوحة تحكم المالك", callback_data="owner_panel"))
    return markup

def unified_hub_menu():
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(
        types.InlineKeyboardButton("➕ إضافة درس / ملف / فيديو / شرح", callback_data="add_content_start"),
        types.InlineKeyboardButton("📂 إدارة الأقسام (إضافة / حذف)", callback_data="manage_sections"),
        types.InlineKeyboardButton("🗑 حذف محتوى من الأقسام", callback_data="del_content_start"),
        types.InlineKeyboardButton("🎬 استراتيجيات الراصد (إضافة / اعتماد / تخصيص)", callback_data="manage_strategies"),
        types.InlineKeyboardButton("🔴 إدارة البث المباشر الحقيقي", callback_data="live_hub"),
        types.InlineKeyboardButton("📜 تعديل الاستراتيجية النصية الأساسية", callback_data="edit_strategy"),
        types.InlineKeyboardButton("🔙 لوحة تحكم المالك", callback_data="owner_panel")
    )
    return markup

def owner_menu():
    maint = "🟢 مفتوح" if get_setting("maintenance") == "0" else "🔴 صيانة"
    prot = "🟢" if get_setting("protect_content") == "1" else "🔴"
    appr = "🟢 مفعل" if get_setting("require_approval") == "1" else "🔴 معطل"
    mode = "🟢 مجاني" if get_setting("system_mode") == "free" else "💎 مدفوع"
    cons = "🟢 مفتوحة" if get_setting("consultations") == "1" else "🔴 مغلقة"
    sc_st = "🟢 يعمل" if get_setting("scanner_enabled") == "1" else "🔴 متوقف"
    tg_map = {"owner": "👑 المالك فقط", "staff": "👮‍♂️ المشرفين", "all": "👥 الجميع"}
    sc_tg = tg_map.get(get_setting("scanner_target"), "👑 المالك فقط")
    active_strats = db_query("SELECT COUNT(*) FROM strategies WHERE is_active=1", fetchone=True)[0]
    live_cnt = db_query("SELECT COUNT(*) FROM live_sessions WHERE is_live=1", fetchone=True)[0]
    pend_cnt = db_query("SELECT COUNT(*) FROM users WHERE is_approved=0 AND is_banned=0 AND user_id!=?", (OWNER_ID,), fetchone=True)[0]

    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton(f"📚 مركز المحتوى والاستراتيجيات ({active_strats})", callback_data="unified_hub")
    )
    markup.add(
        types.InlineKeyboardButton(f"🔴 بث مباشر حقيقي ({live_cnt})", callback_data="live_hub"),
        types.InlineKeyboardButton(f"🤖 الراصد الذكي: {sc_st}", callback_data="toggle_scanner")
    )
    markup.add(
        types.InlineKeyboardButton(f"🎯 وجهة التنبيه: {sc_tg}", callback_data="cycle_scanner_target"),
        types.InlineKeyboardButton("⚡ فحص السوق الآن (فوري)", callback_data="scan_now")
    )
    markup.add(
        types.InlineKeyboardButton("🔎 فحص قواعد الاستراتيجية", callback_data="view_strategy"),
        types.InlineKeyboardButton("🔑 إدارة وتنشيط مفاتيح AI", callback_data="manage_keys")
    )
    markup.add(
        types.InlineKeyboardButton(f"🛡 الموافقة: {appr}", callback_data="toggle_approval"),
        types.InlineKeyboardButton(f"⏳ طلبات الانضمام ({pend_cnt})", callback_data="pending_users")
    )
    markup.add(
        types.InlineKeyboardButton("🎟 إنشاء كود زائر", callback_data="gen_guest_code"),
        types.InlineKeyboardButton("🔓 تفعيل كود زائر", callback_data="use_guest_code")
    )
    markup.add(
        types.InlineKeyboardButton("📊 الإحصائيات", callback_data="bot_stats"),
        types.InlineKeyboardButton("🔍 كشف معلومات عضو", callback_data="inspect_user")
    )
    markup.add(
        types.InlineKeyboardButton("🏆 تعديل نقاط عضو", callback_data="edit_points"),
        types.InlineKeyboardButton("✅ تفعيل/إلغاء اشتراك", callback_data="toggle_vip_user")
    )
    markup.add(
        types.InlineKeyboardButton("⚡ إرسال تنبيه يدوي", callback_data="signal_alert_start"),
        types.InlineKeyboardButton("📢 إذاعة رسالة", callback_data="broadcast_menu")
    )
    markup.add(
        types.InlineKeyboardButton("✏️ تعديل الترحيب", callback_data="edit_welcome"),
        types.InlineKeyboardButton("👮‍♂️ إدارة المشرفين", callback_data="manage_mods")
    )
    markup.add(
        types.InlineKeyboardButton("⚙️ صلاحيات المشرفين", callback_data="manage_mod_perms"),
        types.InlineKeyboardButton("🚫 حظر/فك حظر", callback_data="ban_manage")
    )
    markup.add(
        types.InlineKeyboardButton("📌 قناة إجبارية", callback_data="set_force_sub"),
        types.InlineKeyboardButton("✉️ يوزر المطور/المالك", callback_data="set_dev_username")
    )
    markup.add(
        types.InlineKeyboardButton(f"النظام: {mode}", callback_data="toggle_mode"),
        types.InlineKeyboardButton(f"الاستشارات: {cons}", callback_data="toggle_cons")
    )
    markup.add(
        types.InlineKeyboardButton(f"الحالة: {maint}", callback_data="toggle_maint"),
        types.InlineKeyboardButton(f"🔒 الحماية {prot}", callback_data="toggle_prot")
    )
    markup.add(
        types.InlineKeyboardButton("🩺 فحص النظام والأخطاء", callback_data="sys_diag"),
        types.InlineKeyboardButton("💾 نسخة احتياطية", callback_data="backup_db")
    )
    markup.add(types.InlineKeyboardButton("🔙 القائمة الرئيسية", callback_data="back_home"))
    return markup

def mod_menu(uid=None):
    markup = types.InlineKeyboardMarkup(row_width=1)
    if uid is None or mod_has_perm(uid, "can_strategy"):
        markup.add(types.InlineKeyboardButton("🔎 فحص قواعد الاستراتيجية", callback_data="view_strategy"))
    if uid is None or mod_has_perm(uid, "can_content"):
        markup.add(types.InlineKeyboardButton("➕ إضافة درس (فيديو/ملف/صورة/شرح)", callback_data="add_content_start"))
    if uid is None or mod_has_perm(uid, "can_alerts"):
        markup.add(types.InlineKeyboardButton("🔴 إدارة البث المباشر الحقيقي", callback_data="live_hub"))
        markup.add(types.InlineKeyboardButton("⚡ إرسال تنبيه فرصة / صفقة", callback_data="signal_alert_start"))
    if uid is not None and mod_has_perm(uid, "can_broadcast"):
        markup.add(types.InlineKeyboardButton("📢 إذاعة رسالة", callback_data="broadcast_menu"))
    if uid is not None and mod_has_perm(uid, "can_users"):
        markup.add(types.InlineKeyboardButton("⏳ طلبات الانضمام", callback_data="pending_users"))
    markup.add(types.InlineKeyboardButton("🔙 القائمة الرئيسية", callback_data="back_home"))
    return markup

# ================= أوامر البداية =================
@bot.message_handler(commands=['id'])
def get_id_cmd(message):
    bot.send_message(message.from_user.id, f"🆔 رقم الـ ID الخاص بك هو:\n<code>{message.from_user.id}</code>")

@bot.message_handler(commands=['start'])
def start_cmd(message):
    uid = message.from_user.id
    parts = (message.text or "").split(maxsplit=1)
    payload = parts[1].strip() if len(parts) > 1 else ""

    now = time.time()
    with state_lock:
        if now - start_tracker.get(uid, 0) < 1.2:
            return
        start_tracker[uid] = now
        user_states.pop(uid, None)

    register_user(message.from_user)

    if is_banned(uid):
        bot.send_message(uid, "🚫 عذراً، تم حظرك من استخدام البوت.")
        return
    if get_setting("maintenance") == "1" and not is_staff(uid):
        bot.send_message(uid, "🛠 البوت في وضع الصيانة حالياً، سنعود قريباً.")
        return
    if not is_approved_user(uid):
        bot.send_message(uid, "⏳ <b>طلبك قيد المراجعة!</b>\n\nتم إرسال طلب انضمامك إلى مالك البوت، ولا يمكنك الدخول إلا بعد موافقته. سيتم إشعارك فور الاعتماد.")
        notify_owner_approval(message.from_user)
        return
    if not check_force_sub(uid):
        ch = get_setting("force_channel")
        bot.send_message(uid, f"⚠️ للاستمرار، يرجى الاشتراك في القناة أولاً:\n{ch}\n\nثم أرسل /start مرة أخرى.")
        return

    if payload.startswith("live_"):
        try:
            lid = int(payload.replace("live_", ""))
            row = db_query("SELECT title, target_name, stream_url, is_live, ended_at FROM live_sessions WHERE id=?", (lid,), fetchone=True)
            if not row:
                bot.send_message(uid, "❌ جلسة البث غير موجودة.", reply_markup=main_menu(uid))
                return
            ltitle, ltname, lurl, is_live, ended_at = row
            if is_live != 1:
                bot.send_message(
                    uid,
                    f"⏹ <b>تم إنهاء هذا البث المباشر!</b>\n\n📌 العنوان: <b>{ltitle}</b>\n🕒 وقت الإنهاء: <code>{ended_at or '-'}</code>\n🚫 الرابط لم يعد يستجيب.",
                    reply_markup=main_menu(uid)
                )
                return
            markup = types.InlineKeyboardMarkup(row_width=1)
            markup.add(types.InlineKeyboardButton("🔴 فتح غرفة البث الآن", url=lurl))
            bot.send_message(
                uid,
                f"🔴 <b>البث المباشر نشط الآن!</b>\n📌 العنوان: <b>{ltitle}</b>\n📚 الربط: <b>{ltname}</b>",
                reply_markup=markup
            )
            return
        except Exception:
            pass

    welcome = get_setting("welcome_msg").replace("{name}", message.from_user.first_name or "عضو")
    bot.send_message(uid, welcome, reply_markup=main_menu(uid))

# ================= تتبع إجابات اختبارات تيليجرام الأصلية =================
@bot.poll_answer_handler()
def handle_poll_answer(poll_answer):
    with state_lock:
        info = poll_to_user.pop(poll_answer.poll_id, None)
    if not info:
        return
    uid, q_idx, correct_idx = info
    with state_lock:
        session = ai_quiz_cache.get(uid)
    if not session:
        return
    chosen_idx = poll_answer.option_ids[0] if poll_answer.option_ids else -1
    with state_lock:
        if chosen_idx == correct_idx:
            session["correct_count"] += 1
            session["points_earned"] += 5
            db_query("UPDATE users SET points = points + 5 WHERE user_id=?", (uid,))
        else:
            session["wrong_count"] += 1
        session["current"] = q_idx + 1
    try:
        send_next_quiz_poll(uid)
    except Exception as e:
        log_error(f"NextQuizPoll({uid}): {e}")

# ================= معالجة الأزرار =================
@bot.callback_query_handler(func=lambda call: True)
def handle_callbacks(call):
    uid = call.from_user.id
    data = call.data
    register_user(call.from_user)

    if data == "none":
        try:
            bot.answer_callback_query(call.id)
        except Exception:
            pass
        return

    if is_banned(uid):
        bot.answer_callback_query(call.id, "🚫 أنت محظور.", show_alert=True)
        return
    if get_setting("maintenance") == "1" and not is_staff(uid):
        bot.answer_callback_query(call.id, "🛠 البوت في وضع الصيانة.", show_alert=True)
        return
    if not is_approved_user(uid):
        bot.answer_callback_query(call.id, "⏳ حسابك بانتظار موافقة مالك البوت.", show_alert=True)
        notify_owner_approval(call.from_user)
        return
    if check_spam(uid):
        bot.answer_callback_query(call.id, "⏳ تمهل قليلاً...")
        return

    try:
        if data == "back_home":
            with state_lock:
                user_states.pop(uid, None)
            send_menu(uid, "🏠 <b>القائمة الرئيسية:</b>", main_menu(uid), call.id)

        elif data == "unified_hub" and is_owner(uid):
            with state_lock:
                user_states.pop(uid, None)
            send_menu(uid, "📚 <b>مركز المحتوى والاستراتيجيات الموحد:</b>\nتحكم من هنا في الأقسام، الدروس، الاستراتيجيات المعتمدة، والبث المباشر.", unified_hub_menu(), call.id)

        elif data == "live_hub" and (is_owner(uid) or mod_has_perm(uid, "can_alerts")):
            with state_lock:
                user_states.pop(uid, None)
            active_lives = db_query("SELECT id, title, target_name, stream_url, started_at FROM live_sessions WHERE is_live=1 ORDER BY id DESC", fetch=True)
            txt = "🔴 <b>إدارة البث المباشر الحقيقي:</b>\n\n"
            markup = types.InlineKeyboardMarkup(row_width=1)
            if active_lives:
                txt += "<b>البثوث النشطة حالياً:</b>\n"
                for lid, ltitle, ltname, lurl, ldt in active_lives:
                    txt += f"• #{lid} <b>{ltitle}</b> ({ltname}) - <code>{ldt}</code>\n"
                    markup.add(get_live_entry_button(lid, ltitle, lurl))
                    markup.add(types.InlineKeyboardButton(f"✏️ تحديث رابط بث #{lid}", callback_data=f"edit_live_url_{lid}"))
                    markup.add(types.InlineKeyboardButton(f"⏹ إنهاء بث #{lid}", callback_data=f"end_live_{lid}"))
            else:
                txt += "<i>لا يوجد بث مباشر نشط الآن.</i>\n"
            markup.add(types.InlineKeyboardButton("🚀 بدء بث مباشر جديد (ربط بقسم/استراتيجية/درس)", callback_data="live_start_wizard"))
            markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="unified_hub" if is_owner(uid) else "mod_panel"))
            send_menu(uid, txt, markup, call.id)

        elif data == "live_start_wizard" and (is_owner(uid) or mod_has_perm(uid, "can_alerts")):
            with state_lock:
                user_states[uid] = {"step": "live_title"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "🎬 أرسل <b>عنوان البث المباشر</b> الآن (مثال: <code>شرح تطبيق الإسباني على الذهب</code>):")

        elif data.startswith("live_link_type_") and (is_owner(uid) or mod_has_perm(uid, "can_alerts")):
            ttype = data.replace("live_link_type_", "")
            with state_lock:
                st = user_states.get(uid)
                if not st:
                    bot.answer_callback_query(call.id, "⚠️ ابدأ من جديد.", show_alert=True)
                    return
                st["target_type"] = ttype
            if ttype == "section":
                secs = db_query("SELECT id, name FROM sections ORDER BY id ASC", fetch=True)
                markup = types.InlineKeyboardMarkup(row_width=1)
                for sid, sname in secs:
                    markup.add(types.InlineKeyboardButton(sname, callback_data=f"live_pick_sec_{sid}"))
                send_menu(uid, "📂 <b>اختر القسم المرتبط بالبث:</b>", markup, call.id)
            elif ttype == "strategy":
                strats = db_query("SELECT id, name FROM strategies ORDER BY id DESC", fetch=True)
                markup = types.InlineKeyboardMarkup(row_width=1)
                for sid, sname in strats:
                    markup.add(types.InlineKeyboardButton(sname, callback_data=f"live_pick_strat_{sid}"))
                send_menu(uid, "🎬 <b>اختر استراتيجية الراصد المرتبطة بالبث:</b>", markup, call.id)
            elif ttype == "lesson":
                lessons = db_query("SELECT id, title FROM content ORDER BY id DESC LIMIT 15", fetch=True)
                markup = types.InlineKeyboardMarkup(row_width=1)
                for cid, ctitle in lessons:
                    markup.add(types.InlineKeyboardButton(ctitle, callback_data=f"live_pick_lesson_{cid}"))
                send_menu(uid, "📖 <b>اختر الدرس المرتبط بالبث:</b>", markup, call.id)
            else:
                with state_lock:
                    st["target_id"] = 0
                    st["target_name"] = "بث عام"
                    st["step"] = "live_url"
                bot.answer_callback_query(call.id)
                bot.send_message(uid, "🔗 أرسل <b>رابط البث المباشر</b> (قناة تيليجرام/فيديو شات أو أرسل <code>تلقائي</code> لفتح غرفة بث فورية):")

        elif data.startswith("live_pick_sec_") and (is_owner(uid) or mod_has_perm(uid, "can_alerts")):
            sid = int(data.split("_")[3])
            row = db_query("SELECT name FROM sections WHERE id=?", (sid,), fetchone=True)
            with state_lock:
                st = user_states.get(uid) or {}
                st["target_type"] = "section"
                st["target_id"] = sid
                st["target_name"] = f"قسم: {row[0]}" if row else f"قسم #{sid}"
                st["step"] = "live_url"
                user_states[uid] = st
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "🔗 أرسل <b>رابط البث المباشر</b> (أو <code>تلقائي</code> لإنشاء غرفة بث فورية):")

        elif data.startswith("live_pick_strat_") and (is_owner(uid) or mod_has_perm(uid, "can_alerts")):
            sid = int(data.split("_")[3])
            row = db_query("SELECT name FROM strategies WHERE id=?", (sid,), fetchone=True)
            with state_lock:
                st = user_states.get(uid) or {}
                st["target_type"] = "strategy"
                st["target_id"] = sid
                st["target_name"] = f"استراتيجية: {row[0]}" if row else f"استراتيجية #{sid}"
                st["step"] = "live_url"
                user_states[uid] = st
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "🔗 أرسل <b>رابط البث المباشر</b> (أو <code>تلقائي</code> لإنشاء غرفة بث فورية):")

        elif data.startswith("live_pick_lesson_") and (is_owner(uid) or mod_has_perm(uid, "can_alerts")):
            cid = int(data.split("_")[3])
            row = db_query("SELECT title FROM content WHERE id=?", (cid,), fetchone=True)
            with state_lock:
                st = user_states.get(uid) or {}
                st["target_type"] = "lesson"
                st["target_id"] = cid
                st["target_name"] = f"درس: {row[0]}" if row else f"درس #{cid}"
                st["step"] = "live_url"
                user_states[uid] = st
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "🔗 أرسل <b>رابط البث المباشر</b> (أو <code>تلقائي</code> لإنشاء غرفة بث فورية):")

        elif data.startswith("edit_live_url_") and (is_owner(uid) or mod_has_perm(uid, "can_alerts")):
            lid = int(data.split("_")[3])
            with state_lock:
                user_states[uid] = {"step": "edit_live_url", "live_id": lid}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, f"🔗 أرسل <b>الرابط الجديد</b> للبث المباشر #{lid} (أو <code>تلقائي</code>):")

        elif data.startswith("end_live_") and (is_owner(uid) or mod_has_perm(uid, "can_alerts")):
            lid = int(data.split("_")[2])
            row = db_query("SELECT title, target_name FROM live_sessions WHERE id=?", (lid,), fetchone=True)
            ended_at = time.strftime("%Y-%m-%d %H:%M")
            db_query("UPDATE live_sessions SET is_live=0, ended_at=? WHERE id=?", (ended_at, lid))
            ltitle = row[0] if row else f"بث #{lid}"
            ltname = row[1] if row else "عام"
            bot.answer_callback_query(call.id, "⏹ تم إنهاء البث وتعطيل الرابط.", show_alert=True)

            def notify_live_ended_bg():
                users = db_query("SELECT user_id FROM users WHERE is_banned=0 AND is_approved=1", fetch=True)
                msg = (
                    f"⏹ <b>تم إنهاء البث المباشر!</b>\n"
                    f"━━━━━━━━━━━━━━\n"
                    f"📌 العنوان: <b>{ltitle}</b>\n"
                    f"📚 الربط: <b>{ltname}</b>\n"
                    f"🚫 تم إغلاق رابط البث السابق ولم يعد يستجيب.\n"
                    f"🕒 الوقت: <code>{ended_at}</code>"
                )
                for (u,) in users:
                    try:
                        send_admin_header_message(u, msg)
                    except Exception:
                        pass

            threading.Thread(target=notify_live_ended_bg, daemon=True).start()
            call.data = "live_hub"
            handle_callbacks(call)

        elif data == "broadcast_menu" and (is_owner(uid) or mod_has_perm(uid, "can_broadcast")):
            markup = types.InlineKeyboardMarkup(row_width=1)
            markup.add(
                types.InlineKeyboardButton("🤖 إذاعة بصياغة ذكية (AI)", callback_data="broadcast_ai_start"),
                types.InlineKeyboardButton("📢 إذاعة مباشرة (كما هي)", callback_data="broadcast_start"),
                types.InlineKeyboardButton("🔙 رجوع", callback_data="owner_panel" if is_owner(uid) else "mod_panel")
            )
            send_menu(uid, "📢 <b>اختر نوع الإذاعة:</b>", markup, call.id)

        elif data == "broadcast_ai_start" and (is_owner(uid) or mod_has_perm(uid, "can_broadcast")):
            with state_lock:
                user_states[uid] = {"step": "broadcast_ai_topic"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "🤖 أرسل <b>موضوع أو عنوان الإذاعة</b> ليصيغها الذكاء الاصطناعي بأسلوب قوي واحترافي:")

        elif data == "owner_panel" and is_owner(uid):
            with state_lock:
                user_states.pop(uid, None)
            k_cnt = db_query("SELECT COUNT(*) FROM system_keys WHERE status='active'", fetchone=True)[0]
            s_cnt = db_query("SELECT COUNT(*) FROM strategies WHERE is_active=1", fetchone=True)[0]
            send_menu(uid, f"👑 <b>لوحة تحكم المالك</b>\n🔑 مفاتيح AI النشطة: <b>{k_cnt}</b> | 🎬 استراتيجيات معتمدة: <b>{s_cnt}</b>", owner_menu(), call.id)

        elif data == "mod_panel" and is_staff(uid):
            with state_lock:
                user_states.pop(uid, None)
            ensure_mod_perms(uid)
            send_menu(uid, "🛠 <b>لوحة المشرف:</b>", mod_menu(uid), call.id)

        elif data == "view_strategy":
            if not is_staff(uid) or (is_mod(uid) and not is_owner(uid) and not mod_has_perm(uid, "can_strategy")):
                bot.answer_callback_query(call.id, "🔒 هذا الخيار غير متاح لصلاحياتك.", show_alert=True)
                return
            back_markup = owner_menu() if is_owner(uid) else mod_menu(uid)
            send_menu(uid, get_setting("strategy_rules"), back_markup, call.id)

        elif data == "manage_strategies" and is_owner(uid):
            with state_lock:
                user_states.pop(uid, None)
            strats = db_query(
                "SELECT id, name, mode, is_active, COALESCE(scope, 'all'), COALESCE(scan_interval_sec, ?) FROM strategies ORDER BY id DESC",
                (DEFAULT_INTERVAL_SECONDS,),
                fetch=True
            )
            txt = "🎬 <b>الاستراتيجيات (اختر أي استراتيجية للتحكم في اعتمادها، نطاقها، وضعها، وفحصها):</b>\n\n"
            markup = types.InlineKeyboardMarkup(row_width=1)
            if not strats:
                txt += "<i>لا توجد استراتيجيات مضافة بعد.</i>"
            else:
                for sid, sname, smode, act, sscope, interval_sec in strats:
                    l_cnt = db_query("SELECT COUNT(*) FROM strategy_lessons WHERE strategy_id=?", (sid,), fetchone=True)[0]
                    m_lbl = "🔔 تنبيه" if smode == "alert_only" else "🎯 توصية"
                    st_icon = "🟢 معتمدة" if act == 1 else "🔴 متوقفة"
                    sc_lbl = SCOPE_LABELS.get(sscope, "🌐 كل شيء")
                    iv_lbl = format_interval(interval_sec)
                    markup.add(
                        types.InlineKeyboardButton(
                            f"{st_icon} | {sname} ({l_cnt} دروس | {sc_lbl} | {m_lbl} | {iv_lbl})",
                            callback_data=f"open_strat_{sid}"
                        )
                    )
            markup.add(types.InlineKeyboardButton("➕ إضافة استراتيجية جديدة (من 1 إلى 10 ملفات)", callback_data="add_strat_video"))
            markup.add(types.InlineKeyboardButton("🔙 رجوع للمركز الموحد", callback_data="unified_hub"))
            send_menu(uid, txt, markup, call.id)

        elif data.startswith("open_strat_") and is_owner(uid):
            sid = int(data.split("_")[2])
            strat = db_query(
                "SELECT id, name, mode, is_active, COALESCE(scope, 'all'), COALESCE(scan_interval_sec, ?) FROM strategies WHERE id=?",
                (DEFAULT_INTERVAL_SECONDS, sid),
                fetchone=True
            )
            if not strat:
                bot.answer_callback_query(call.id, "❌ الاستراتيجية غير موجودة.", show_alert=True)
                return
            _, sname, smode, act, sscope, interval_sec = strat
            lessons = db_query(
                "SELECT id, lesson_number, title FROM strategy_lessons WHERE strategy_id=? ORDER BY lesson_number ASC, id ASC",
                (sid,),
                fetch=True
            )
            m_lbl = "🔔 تنبيه فقط" if smode == "alert_only" else "🎯 توصية شراء/بيع"
            st_lbl = "🟢 معتمدة للراصد" if act == 1 else "🔴 غير معتمدة"
            sc_lbl = SCOPE_LABELS.get(sscope, "🌐 كل شيء")
            iv_lbl = format_interval(interval_sec)
            txt = (
                f"📘 <b>الاستراتيجية: {sname}</b>\n"
                f"⚙️ الوضع: <b>{m_lbl}</b> | 🌐 النطاق: <b>{sc_lbl}</b>\n"
                f"⏱ الفحص: <b>{iv_lbl}</b> | الحالة: <b>{st_lbl}</b>\n\n"
                f"📚 <b>الدروس داخل الاستراتيجية:</b>"
            )
            markup = types.InlineKeyboardMarkup(row_width=1)
            if not lessons:
                txt += "\n<i>لا توجد دروس مسجلة بعد.</i>"
            else:
                for lid, lnum, ltitle in lessons:
                    markup.add(types.InlineKeyboardButton(f"▶️ {ltitle} (الدرس {lnum})", callback_data=f"view_lesson_{lid}"))
            markup.add(types.InlineKeyboardButton("➕ إضافة درس/دروس جديدة لهذه الاستراتيجية", callback_data=f"add_lesson_start_{sid}"))
            markup.add(
                types.InlineKeyboardButton("⏸ إلغاء اعتمادها" if act == 1 else "✅ اعتمادها للراصد", callback_data=f"toggle_strat_{sid}"),
                types.InlineKeyboardButton("🔄 تبديل (تنبيه / توصية)", callback_data=f"toggle_strat_mode_{sid}")
            )
            markup.add(
                types.InlineKeyboardButton("🌐 تغيير نطاق الاستراتيجية", callback_data=f"cycle_strat_scope_{sid}"),
                types.InlineKeyboardButton("⏱ تغيير وقت الفحص", callback_data=f"strat_interval_menu_{sid}")
            )
            markup.add(
                types.InlineKeyboardButton("⚡ فحص هذه الاستراتيجية الآن", callback_data=f"scan_strat_{sid}"),
                types.InlineKeyboardButton("🗑 حذف الاستراتيجية", callback_data=f"del_strat_{sid}")
            )
            markup.add(types.InlineKeyboardButton("🔙 كل الاستراتيجيات", callback_data="manage_strategies"))
            send_menu(uid, txt, markup, call.id)

        elif data.startswith("toggle_strat_mode_") and is_owner(uid):
            sid = int(data.split("_")[3])
            row = db_query("SELECT mode FROM strategies WHERE id=?", (sid,), fetchone=True)
            if row:
                nxt = "signal" if row[0] == "alert_only" else "alert_only"
                db_query("UPDATE strategies SET mode=? WHERE id=?", (nxt, sid))
                bot.answer_callback_query(call.id, "✅ تم تغيير وضع الاستراتيجية.")
            call.data = f"open_strat_{sid}"
            handle_callbacks(call)

        elif data.startswith("strat_interval_menu_") and is_owner(uid):
            sid = int(data.split("_")[3])
            markup = types.InlineKeyboardMarkup(row_width=2)
            for sec, lbl in INTERVAL_PRESETS:
                markup.add(types.InlineKeyboardButton(lbl, callback_data=f"set_strat_iv_{sid}_{sec}"))
            markup.add(types.InlineKeyboardButton("✍️ وقت مخصص (بالدقائق)", callback_data=f"custom_strat_iv_{sid}"))
            markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data=f"open_strat_{sid}"))
            send_menu(uid, "⏱ <b>اختر توقيت فحص هذه الاستراتيجية:</b>", markup, call.id)

        elif data.startswith("set_strat_iv_") and is_owner(uid):
            parts = data.split("_")
            sid = int(parts[3])
            sec = max(60, int(parts[4]))
            db_query("UPDATE strategies SET scan_interval_sec=? WHERE id=?", (sec, sid))
            bot.answer_callback_query(call.id, f"✅ تم ضبط الفحص: {format_interval(sec)}")
            call.data = f"open_strat_{sid}"
            handle_callbacks(call)

        elif data.startswith("custom_strat_iv_") and is_owner(uid):
            sid = int(data.split("_")[3])
            with state_lock:
                user_states[uid] = {"step": "custom_strat_interval", "strategy_id": sid}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "✍️ أرسل <b>عدد الدقائق</b> لفحص هذه الاستراتيجية (مثال: <code>5</code> أو <code>120</code>):")

        elif data.startswith("scan_strat_") and is_owner(uid):
            sid = int(data.split("_")[2])
            bot.answer_callback_query(call.id, "⚡ جاري فحص الاستراتيجية...")
            threading.Thread(target=run_market_scan, kwargs={"manual_uid": uid, "only_strategy_id": sid}, daemon=True).start()

        elif data.startswith("cycle_strat_scope_") and is_owner(uid):
            sid = int(data.split("_")[3])
            row = db_query("SELECT COALESCE(scope, 'all') FROM strategies WHERE id=?", (sid,), fetchone=True)
            if not row:
                bot.answer_callback_query(call.id, "❌ الاستراتيجية غير موجودة.", show_alert=True)
                return
            cur_scope = row[0]
            order = ["gold", "gold_oil", "forex", "all"]
            nxt = order[(order.index(cur_scope) + 1) % len(order)] if cur_scope in order else "gold"
            db_query("UPDATE strategies SET scope=? WHERE id=?", (nxt, sid))
            bot.answer_callback_query(call.id, f"✅ نطاق الاستراتيجية: {SCOPE_LABELS[nxt]}")
            call.data = f"open_strat_{sid}"
            handle_callbacks(call)

        elif data.startswith("view_lesson_") and is_owner(uid):
            lid = int(data.split("_")[2])
            row = db_query(
                "SELECT strategy_id, lesson_number, title, rules_text, created_at FROM strategy_lessons WHERE id=?",
                (lid,),
                fetchone=True
            )
            if not row:
                bot.answer_callback_query(call.id, "❌ الدرس غير موجود.", show_alert=True)
                return
            sid, lnum, ltitle, lrules, dt = row
            txt = f"📖 <b>{ltitle} (الدرس {lnum})</b>\n🕒 {dt}\n\n{lrules[:3500]}"
            markup = types.InlineKeyboardMarkup(row_width=2)
            markup.add(
                types.InlineKeyboardButton("🗑 حذف الدرس", callback_data=f"del_lesson_{lid}"),
                types.InlineKeyboardButton("🔙 للاستراتيجية", callback_data=f"open_strat_{sid}")
            )
            send_menu(uid, txt, markup, call.id)

        elif data.startswith("del_lesson_") and is_owner(uid):
            lid = int(data.split("_")[2])
            row = db_query("SELECT strategy_id FROM strategy_lessons WHERE id=?", (lid,), fetchone=True)
            sid = row[0] if row else None
            db_query("DELETE FROM strategy_lessons WHERE id=?", (lid,))
            if sid:
                rebuild_strategy_rules(sid)
            bot.answer_callback_query(call.id, "🗑 تم حذف الدرس وإعادة بناء قواعد الاستراتيجية.")
            if sid:
                call.data = f"open_strat_{sid}"
                handle_callbacks(call)
            else:
                send_menu(uid, "👑 <b>لوحة تحكم المالك:</b>", owner_menu())

        elif data.startswith("add_lesson_start_") and is_owner(uid):
            sid = int(data.split("_")[3])
            strat = db_query("SELECT name FROM strategies WHERE id=?", (sid,), fetchone=True)
            if not strat:
                bot.answer_callback_query(call.id, "❌ الاستراتيجية غير موجودة.", show_alert=True)
                return
            with state_lock:
                user_states[uid] = {"step": "lesson_batch_count", "strategy_id": sid}
            send_menu(
                uid,
                f"➕ إضافة دروس جديدة إلى استراتيجية <b>{strat[0]}</b>:\nاختر <b>كم ملف/فيديو</b> تريد رفعه الآن (من 1 إلى 10):",
                batch_count_markup(f"batch_lesson_{sid}"),
                call.id
            )

        elif data.startswith("batch_lesson_") and is_owner(uid):
            parts = data.split("_")
            sid = int(parts[2])
            cnt = int(parts[3])
            strat = db_query("SELECT name, mode FROM strategies WHERE id=?", (sid,), fetchone=True)
            if not strat:
                bot.answer_callback_query(call.id, "❌ الاستراتيجية غير موجودة.", show_alert=True)
                return
            with state_lock:
                user_states[uid] = {
                    "step": "collect_batch",
                    "is_new_strategy": False,
                    "strategy_id": sid,
                    "strat_name": strat[0],
                    "mode": strat[1],
                    "target_count": cnt,
                    "items": []
                }
            bot.answer_callback_query(call.id)
            bot.send_message(
                uid,
                f"🎥 أرسل الآن <b>{cnt}</b> ملف/فيديو (أو رابط Google Drive مباشر) بالترتيب لاستراتيجية <b>{strat[0]}</b>.\n"
                f"المستلم حالياً: <b>0/{cnt}</b>"
            )

        elif data == "add_strat_video" and is_owner(uid):
            with state_lock:
                user_states[uid] = {"step": "strat_name"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "📝 أرسل <b>اسم الاستراتيجية</b> الجديدة (مثال: <code>الإسباني</code> أو <code>CRT/QT</code>):")

        elif data.startswith("set_strat_mode_") and is_owner(uid):
            mode = data.replace("set_strat_mode_", "")
            with state_lock:
                if uid in user_states and "strat_name" in user_states[uid]:
                    user_states[uid]["mode"] = mode
                    user_states[uid]["step"] = "strat_batch_count"
                    sname = user_states[uid]['strat_name']
                else:
                    return
            send_menu(
                uid,
                f"📦 كم ملف/فيديو تريد إضافته في استراتيجية <b>{sname}</b>؟ (من 1 إلى 10):",
                batch_count_markup("batch_new"),
                call.id
            )

        elif data.startswith("batch_new_") and is_owner(uid):
            cnt = int(data.split("_")[2])
            with state_lock:
                st = user_states.get(uid)
                if not st or "strat_name" not in st or "mode" not in st:
                    bot.answer_callback_query(call.id, "⚠️ ابدأ من جديد.", show_alert=True)
                    return
                user_states[uid] = {
                    "step": "collect_batch",
                    "is_new_strategy": True,
                    "strat_name": st["strat_name"],
                    "mode": st["mode"],
                    "target_count": cnt,
                    "items": []
                }
            bot.answer_callback_query(call.id)
            bot.send_message(
                uid,
                f"🎥 أرسل الآن <b>{cnt}</b> ملف/فيديو (أو رابط Google Drive مباشر) بالترتيب لاستراتيجية <b>{st['strat_name']}</b>.\n"
                f"المستلم حالياً: <b>0/{cnt}</b>"
            )

        elif data.startswith("toggle_strat_") and is_owner(uid):
            sid = int(data.split("_")[2])
            db_query("UPDATE strategies SET is_active = CASE WHEN is_active=1 THEN 0 ELSE 1 END WHERE id=?", (sid,))
            bot.answer_callback_query(call.id, "✅ تم تحديث اعتماد الاستراتيجية.")
            call.data = f"open_strat_{sid}"
            handle_callbacks(call)

        elif data.startswith("del_strat_") and is_owner(uid):
            sid = int(data.split("_")[2])
            db_query("DELETE FROM strategy_lessons WHERE strategy_id=?", (sid,))
            db_query("DELETE FROM strategies WHERE id=?", (sid,))
            bot.answer_callback_query(call.id, "🗑 تم حذف الاستراتيجية ودروسها.")
            send_menu(uid, "📚 <b>مركز المحتوى والاستراتيجيات الموحد:</b>", unified_hub_menu())

        elif data == "start_ai_quiz":
            today = time.strftime("%Y-%m-%d")
            u_q = db_query("SELECT quiz_count, quiz_date FROM users WHERE user_id=?", (uid,), fetchone=True)
            q_cnt = u_q[0] if (u_q and u_q[1] == today) else 0
            if not is_owner(uid) and q_cnt >= 5:
                bot.answer_callback_query(call.id, "⚠️ لقد استنفدت الحد اليومي (5 اختبارات في اليوم). عد غداً!", show_alert=True)
                return
            send_menu(
                uid,
                f"📝 <b>اختر عدد الأسئلة للاختبار:</b>\n(المتبقي اليوم: {max(0, 5 - q_cnt)}/5 | الحد الأقصى المخصص: {MAX_CUSTOM_QUIZ_QUESTIONS})",
                quiz_count_markup(),
                call.id
            )

        elif data.startswith("ai_quiz_count_"):
            today = time.strftime("%Y-%m-%d")
            u_q = db_query("SELECT quiz_count, quiz_date FROM users WHERE user_id=?", (uid,), fetchone=True)
            q_cnt = u_q[0] if (u_q and u_q[1] == today) else 0
            if not is_owner(uid) and q_cnt >= 5:
                bot.answer_callback_query(call.id, "⚠️ لقد استنفدت الحد اليومي (5 اختبارات في اليوم). عد غداً!", show_alert=True)
                return

            suffix = data.replace("ai_quiz_count_", "")
            if suffix == "custom":
                with state_lock:
                    user_states[uid] = {"step": "custom_quiz_count", "q_cnt": q_cnt, "today": today}
                bot.answer_callback_query(call.id)
                bot.send_message(uid, f"✍️ أرسل <b>عدد الأسئلة</b> المطلوب (من 1 إلى {MAX_CUSTOM_QUIZ_QUESTIONS}):")
                return

            try:
                question_count = int(suffix)
            except ValueError:
                question_count = QUIZ_TOTAL_QUESTIONS
            question_count = max(1, min(MAX_CUSTOM_QUIZ_QUESTIONS, question_count))
            bot.answer_callback_query(call.id, f"🤖 جاري تجهيز {question_count} أسئلة...")
            generate_and_start_ai_quiz(uid, question_count, q_cnt, today)

        elif data == "ai_quiz_result":
            with state_lock:
                session = ai_quiz_cache.pop(uid, None)
            if not session:
                bot.answer_callback_query(call.id, "لا توجد نتيجة محفوظة حالياً.", show_alert=True)
                return
            total = len(session["questions"])
            correct_c = session["correct_count"]
            wrong_c = session["wrong_count"]
            pts = session["points_earned"]
            pct = round((correct_c / total) * 100, 1) if total else 0
            elapsed = format_duration(time.time() - session["started_at"])
            summary = (
                "📊🎉 <b>نتيجتك في هذا الاختبار:</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🎯 الدرجة: <b>{correct_c} / {total}</b>\n"
                f"📈 النسبة المئوية: <b>{pct}%</b>\n"
                f"✅ الأسئلة الصحيحة: <b>{correct_c}</b>\n"
                f"❌ الأسئلة الخاطئة: <b>{wrong_c}</b>\n"
                f"🏆 النقاط المكتسبة: <b>+{pts}</b> نقطة\n"
                f"⏱ الوقت المستغرق: <b>{elapsed}</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━━"
            )
            send_menu(uid, summary, main_menu(uid), call.id)

        elif data == "set_dev_username" and is_owner(uid):
            with state_lock:
                user_states[uid] = {"step": "set_dev_username"}
            bot.answer_callback_query(call.id)
            cur_u = get_setting("dev_username") or "غير محدد"
            bot.send_message(uid, f"✉️ اليوزر الحالي للمطور/المالك: <b>{cur_u}</b>\nأرسل اليوزر الجديد (مثال: <code>@myuser</code>) أو <code>الغاء</code>:")

        elif data == "toggle_scanner" and is_owner(uid):
            nv = "0" if get_setting("scanner_enabled") == "1" else "1"
            set_setting("scanner_enabled", nv)
            send_menu(uid, "✅ تم تشغيل الراصد الذكي التلقائي." if nv == "1" else "🔴 تم إيقاف الراصد الذكي.", owner_menu(), call.id)

        elif data == "cycle_scanner_target" and is_owner(uid):
            cur = get_setting("scanner_target") or "owner"
            nxt = {"owner": "staff", "staff": "all", "all": "owner"}.get(cur, "owner")
            set_setting("scanner_target", nxt)
            send_menu(uid, "✅ تم تغيير وجهة تنبيهات الراصد الذكي.", owner_menu(), call.id)

        elif data == "scan_now" and is_owner(uid):
            bot.answer_callback_query(call.id, "⚡ جاري فحص جميع الاستراتيجيات المعتمدة...")
            bot.send_message(uid, "⏳ <b>جاري فحص السوق وفق إعدادات كل استراتيجية معتمدة (بدون تكرار على نفس العملة)...</b>")
            threading.Thread(target=run_market_scan, kwargs={"manual_uid": uid}, daemon=True).start()

        elif data == "pending_users" and (is_owner(uid) or mod_has_perm(uid, "can_users")):
            pend = db_query("SELECT user_id, first_name, username, joined_at FROM users WHERE is_approved=0 AND is_banned=0 AND user_id!=? LIMIT 20", (OWNER_ID,), fetch=True)
            markup = types.InlineKeyboardMarkup(row_width=2)
            if not pend:
                markup.add(types.InlineKeyboardButton("لا توجد طلبات معلقة حالياً", callback_data="none"))
            else:
                for p_uid, fn, un, dt in pend:
                    markup.add(
                        types.InlineKeyboardButton(f"✅ قبول {fn} ({p_uid})", callback_data=f"approve_user_{p_uid}"),
                        types.InlineKeyboardButton("❌ رفض", callback_data=f"reject_user_{p_uid}")
                    )
            back_cb = "owner_panel" if is_owner(uid) else "mod_panel"
            markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data=back_cb))
            send_menu(uid, "⏳ <b>طلبات الانضمام المعلقة:</b>", markup, call.id)

        elif data.startswith("approve_user_") and (is_owner(uid) or mod_has_perm(uid, "can_users")):
            tid = int(data.split("_")[2])
            db_query("UPDATE users SET is_approved=1, is_banned=0 WHERE user_id=?", (tid,))
            with state_lock:
                notified_pending.discard(tid)
            bot.answer_callback_query(call.id, "✅ تم قبول العضو!", show_alert=True)
            try:
                send_admin_header_message(tid, "🎉 <b>تمت الموافقة على انضمامك من قبل الإدارة!</b>", reply_markup=main_menu(tid))
            except Exception:
                pass
            send_menu(uid, f"✅ تم اعتماد العضو <code>{tid}</code>.", owner_menu() if is_owner(uid) else mod_menu(uid))

        elif data.startswith("reject_user_") and (is_owner(uid) or mod_has_perm(uid, "can_users")):
            tid = int(data.split("_")[2])
            db_query("UPDATE users SET is_approved=0, is_banned=1 WHERE user_id=?", (tid,))
            with state_lock:
                notified_pending.discard(tid)
            bot.answer_callback_query(call.id, "❌ تم رفض وحظر العضو.", show_alert=True)
            try:
                send_admin_header_message(tid, "🚫 عذراً، لم يتم قبول طلب انضمامك.")
            except Exception:
                pass
            send_menu(uid, f"❌ تم رفض وحظر العضو <code>{tid}</code>.", owner_menu() if is_owner(uid) else mod_menu(uid))

        elif data == "my_profile":
            res = db_query("SELECT username, points, is_vip, vip_until, joined_at, quiz_count, quiz_date FROM users WHERE user_id=?", (uid,), fetchone=True)
            fav_cnt = db_query("SELECT COUNT(*) FROM favorites WHERE user_id=?", (uid,), fetchone=True)[0]
            today = time.strftime("%Y-%m-%d")
            q_used = res[5] if (res and res[6] == today) else 0
            role = "👑 مالك البوت" if is_owner(uid) else ("👮‍♂️ مشرف" if is_mod(uid) else "👤 عضو معتمد")
            vip_st = "💎 مشترك VIP" if is_vip_user(uid) else "🆓 حساب عادي"
            txt = (
                f"👤 <b>ملفك الشخصي:</b>\n\n"
                f"🆔 الآيدي: <code>{uid}</code>\n"
                f"🏅 الصفة: <b>{role}</b>\n"
                f"💳 الاشتراك: <b>{vip_st}</b>\n"
                f"🏆 النقاط: <b>{res[1] if res else 0}</b> نقطة\n"
                f"🤖 اختبارات اليوم: <b>{q_used}/5</b>\n"
                f"⭐ المفضلة: <b>{fav_cnt}</b> عنصر\n"
                f"📅 تاريخ الدخول: <b>{res[4] if res else '-'}</b>"
            )
            send_menu(uid, txt, main_menu(uid), call.id)

        elif data == "psych_help":
            txt = (
                "🆘 <b>بروتوكول الطوارئ النفسية للمتداول:</b>\n\n"
                "1️⃣ <b>أغلق الشارت فوراً لمدة 30 دقيقة</b> إذا تعرضت لخسارتين متتاليتين.\n"
                "2️⃣ <b>لا تتداول للانتقام:</b> السوق موجود غداً، ورأس مالك هو أهم أصل تملكه.\n"
                "3️⃣ <b>راجع خطتك:</b> هل دخلت وفق شروط الاستراتيجية أم بدافع الخوف/الطمع؟"
            )
            send_menu(uid, txt, main_menu(uid), call.id)

        elif data == "lot_calc":
            with state_lock:
                user_states[uid] = {"step": "lot_calc"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "🧮 أرسل البيانات في سطر واحد مفصولة بمسافة:\n<code>رأس_المال نسبة_المخاطرة وقف_الخسارة_بالنقاط</code>\nمثال: <code>1000 1 20</code>")

        elif data == "browse_sections":
            if not is_vip_user(uid):
                bot.answer_callback_query(call.id, "🔒 النظام مدفوع حالياً.", show_alert=True)
                return
            sections = db_query("SELECT id, name FROM sections", fetch=True)
            markup = types.InlineKeyboardMarkup(row_width=1)
            for sid, sname in sections:
                cnt = db_query("SELECT COUNT(*) FROM content WHERE section_id=?", (sid,), fetchone=True)[0]
                markup.add(types.InlineKeyboardButton(f"{sname} ({cnt})", callback_data=f"view_sec_{sid}"))
            markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="back_home"))
            send_menu(uid, "📚 <b>اختر القسم المطلوب:</b>", markup, call.id)

        elif data.startswith("view_sec_"):
            sid = int(data.split("_")[2])
            items = db_query("SELECT id, title, content_type FROM content WHERE section_id=? ORDER BY id DESC", (sid,), fetch=True)
            markup = types.InlineKeyboardMarkup(row_width=1)
            icons = {"video": "🎥", "document": "📁", "photo": "🖼", "text": "📝"}
            if not items:
                markup.add(types.InlineKeyboardButton("لا يوجد محتوى في هذا القسم بعد", callback_data="none"))
            else:
                for cid, title, ctype in items:
                    markup.add(types.InlineKeyboardButton(f"{icons.get(ctype, '📌')} {title}", callback_data=f"get_item_{cid}"))
            markup.add(types.InlineKeyboardButton("🔙 للأقسام", callback_data="browse_sections"))
            send_menu(uid, "📂 <b>المحتوى المتاح:</b>", markup, call.id)

        elif data.startswith("get_item_"):
            cid = int(data.split("_")[2])
            db_query("UPDATE content SET views = views + 1 WHERE id=?", (cid,))
            item = db_query("SELECT title, content_type, file_id, text_body, views, likes FROM content WHERE id=?", (cid,), fetchone=True)
            if not item:
                bot.answer_callback_query(call.id, "❌ المحتوى غير موجود.", show_alert=True)
                return
            title, ctype, file_id, text_body, views, likes = item
            prot = get_setting("protect_content") == "1" and not is_staff(uid)
            is_fav = db_query("SELECT 1 FROM favorites WHERE user_id=? AND content_id=?", (uid, cid), fetchone=True)
            markup = types.InlineKeyboardMarkup(row_width=2)
            markup.add(
                types.InlineKeyboardButton("💔 إزالة من المفضلة" if is_fav else "⭐ حفظ بالمفضلة", callback_data=f"toggle_fav_{cid}"),
                types.InlineKeyboardButton(f"👍 مفيد ({likes})", callback_data=f"like_item_{cid}")
            )
            markup.add(types.InlineKeyboardButton("🏠 القائمة الرئيسية", callback_data="back_home"))
            caption = f"📌 <b>{title}</b>\n\n{text_body or ''}\n\n👁 المشاهدات: {views}"
            bot.answer_callback_query(call.id)
            if ctype == "video": bot.send_video(uid, file_id, caption=caption, reply_markup=markup, protect_content=prot)
            elif ctype == "document": bot.send_document(uid, file_id, caption=caption, reply_markup=markup, protect_content=prot)
            elif ctype == "photo": bot.send_photo(uid, file_id, caption=caption, reply_markup=markup, protect_content=prot)
            else: bot.send_message(uid, caption, reply_markup=markup, protect_content=prot)

        elif data.startswith("like_item_"):
            db_query("UPDATE content SET likes = likes + 1 WHERE id=?", (int(data.split("_")[2]),))
            bot.answer_callback_query(call.id, "👍 شكراً لتقييمك!")

        elif data.startswith("toggle_fav_"):
            cid = int(data.split("_")[2])
            exists = db_query("SELECT 1 FROM favorites WHERE user_id=? AND content_id=?", (uid, cid), fetchone=True)
            if exists:
                db_query("DELETE FROM favorites WHERE user_id=? AND content_id=?", (uid, cid))
                bot.answer_callback_query(call.id, "تمت الإزالة من المفضلة.")
            else:
                db_query("INSERT INTO favorites (user_id, content_id) VALUES (?, ?)", (uid, cid))
                bot.answer_callback_query(call.id, "⭐ تمت الإضافة للمفضلة!")

        elif data == "my_favorites":
            items = db_query("SELECT c.id, c.title FROM favorites f JOIN content c ON f.content_id = c.id WHERE f.user_id=?", (uid,), fetch=True)
            markup = types.InlineKeyboardMarkup(row_width=1)
            if not items:
                markup.add(types.InlineKeyboardButton("المفضلة فارغة حالياً", callback_data="none"))
            else:
                for cid, title in items:
                    markup.add(types.InlineKeyboardButton(f"⭐ {title}", callback_data=f"get_item_{cid}"))
            markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="back_home"))
            send_menu(uid, "⭐ <b>قائمة المفضلة:</b>", markup, call.id)

        elif data == "search_content":
            with state_lock:
                user_states[uid] = {"step": "search"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "🔍 أرسل كلمة للبحث عنها:")

        elif data == "contact_admin":
            if get_setting("consultations") == "0" and not is_staff(uid):
                bot.answer_callback_query(call.id, "🔴 الاستشارات مغلقة حالياً.", show_alert=True)
                return
            with state_lock:
                user_states[uid] = {"step": "contact"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "📞 اكتب استشارتك أو رسالتك الآن:")

        elif data.startswith("reply_user_") and is_owner(uid):
            target_id = int(data.split("_")[2])
            with state_lock:
                user_states[uid] = {"step": "reply_to_user", "target_id": target_id}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, f"↩️ اكتب ردك الآن لإرساله للعضو (<code>{target_id}</code>):")

        elif data == "add_content_start" and (is_owner(uid) or mod_has_perm(uid, "can_content")):
            sections = db_query("SELECT id, name FROM sections", fetch=True)
            markup = types.InlineKeyboardMarkup(row_width=1)
            for sid, sname in sections:
                markup.add(types.InlineKeyboardButton(sname, callback_data=f"add_to_sec_{sid}"))
            back_cb = "unified_hub" if is_owner(uid) else "mod_panel"
            markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data=back_cb))
            send_menu(uid, "➕ <b>اختر القسم:</b>", markup, call.id)

        elif data.startswith("add_to_sec_") and (is_owner(uid) or mod_has_perm(uid, "can_content")):
            with state_lock:
                user_states[uid] = {"step": "add_title", "sec_id": int(data.split("_")[3])}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "📝 أرسل الآن <b>عنوان</b> الدرس أو الملف:")

        elif data == "signal_alert_start" and (is_owner(uid) or mod_has_perm(uid, "can_alerts")):
            with state_lock:
                user_states[uid] = {"step": "signal_alert"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "⚡ أرسل تفاصيل الفرصة / الصفقة:")

        elif data == "gen_guest_code" and is_owner(uid):
            code = "VIP-" + "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(8))
            db_query("INSERT INTO guest_codes (code, days, created_at) VALUES (?, 7, ?)", (code, time.strftime("%Y-%m-%d %H:%M")))
            send_menu(uid, f"🎟 <b>كود زائر جديد (7 أيام):</b>\n\n<code>{code}</code>", owner_menu(), call.id)

        elif data == "use_guest_code" and is_owner(uid):
            with state_lock:
                user_states[uid] = {"step": "redeem_guest_code"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "🔓 أرسل الكود وآيدي العضو بمسافة:\nمثال: <code>VIP-XXXXXXXX 6228758083</code>")

        elif data == "bot_stats" and is_owner(uid):
            u_cnt = db_query("SELECT COUNT(*) FROM users", fetchone=True)[0]
            app_cnt = db_query("SELECT COUNT(*) FROM users WHERE is_approved=1", fetchone=True)[0]
            vip_cnt = db_query("SELECT COUNT(*) FROM users WHERE is_vip=1 OR vip_until > ?", (time.time(),), fetchone=True)[0]
            m_cnt = db_query("SELECT COUNT(*) FROM mods", fetchone=True)[0]
            c_cnt = db_query("SELECT COUNT(*) FROM content", fetchone=True)[0]
            v_cnt = db_query("SELECT COALESCE(SUM(views), 0) FROM content", fetchone=True)[0]
            last_users = db_query("SELECT first_name, user_id, joined_at, points FROM users ORDER BY rowid DESC LIMIT 5", fetch=True)
            lu_txt = "\n".join([f"• {fn} (<code>{i}</code>) | 🏆{pt} | 📅{dt}" for fn, i, dt, pt in last_users])
            stats_text = (
                "📊 <b>إحصائيات البوت الشاملة:</b>\n\n"
                f"👥 إجمالي الأعضاء: <b>{u_cnt}</b> (معتمدون: <b>{app_cnt}</b>)\n"
                f"💎 المشتركون (VIP): <b>{vip_cnt}</b>\n"
                f"👮‍♂️ المشرفون: <b>{m_cnt}</b>\n"
                f"📚 الدروس: <b>{c_cnt}</b> (👁 {v_cnt} مشاهدة)\n\n"
                f"🆕 <b>آخر 5 أعضاء انضموا:</b>\n{lu_txt}"
            )
            send_menu(uid, stats_text, owner_menu(), call.id)

        elif data == "inspect_user" and is_owner(uid):
            with state_lock:
                user_states[uid] = {"step": "inspect_user"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "🔍 أرسل <b>آيدي (ID)</b> العضو:")

        elif data == "edit_points" and is_owner(uid):
            with state_lock:
                user_states[uid] = {"step": "edit_points"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "🏆 أرسل آيدي العضو ثم النقاط بمسافة:\nمثال: <code>6228758083 50</code>")

        elif data == "toggle_vip_user" and is_owner(uid):
            with state_lock:
                user_states[uid] = {"step": "toggle_vip_user"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "✅ أرسل <b>آيدي العضو</b> لتفعيل/إلغاء VIP:")

        elif data == "edit_strategy" and is_owner(uid):
            with state_lock:
                user_states[uid] = {"step": "edit_strategy"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "📜 أرسل نص <b>قواعد الاستراتيجية</b> الجديد:")

        elif data == "manage_keys" and is_owner(uid):
            keys = db_query("SELECT id, key_name, status, last_refresh FROM system_keys", fetch=True)
            txt = f"🔑 <b>إدارة وتنشيط مفاتيح AI (خاص بالمالك فقط):</b>\nالمفاتيح المسجلة: <b>{len(keys)}</b>\n\n"
            if keys:
                for kid, kname, st, lref in keys:
                    txt += f"{'🟢' if st == 'active' else '🔴'} <b>{kname}</b> | آخر تنشيط: <code>{lref or '-'}</code>\n"
            else:
                txt += "<i>لا توجد مفاتيح مسجلة بعد. أضف مفاتيح Gemini AI هنا.</i>"
            markup = types.InlineKeyboardMarkup(row_width=2)
            markup.add(
                types.InlineKeyboardButton("🔄 إعادة تنشيط الكل", callback_data="refresh_all_keys"),
                types.InlineKeyboardButton("➕ إضافة مفتاح AI", callback_data="add_sys_key")
            )
            markup.add(
                types.InlineKeyboardButton("🔧 تنشيط مفتاح محدد", callback_data="refresh_one_list"),
                types.InlineKeyboardButton("🗑 حذف مفتاح", callback_data="del_sys_key_list")
            )
            markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="owner_panel"))
            send_menu(uid, txt, markup, call.id)

        elif data == "refresh_all_keys" and is_owner(uid):
            db_query("UPDATE system_keys SET status='active', last_refresh=?", (time.strftime("%Y-%m-%d %H:%M"),))
            bot.answer_callback_query(call.id, "✅ تم إعادة تنشيط جميع المفاتيح!", show_alert=True)
            send_menu(uid, "👑 <b>لوحة تحكم المالك:</b>", owner_menu())

        elif data == "add_sys_key" and is_owner(uid):
            with state_lock:
                user_states[uid] = {"step": "add_sys_key_name"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "📝 أرسل اسماً للمفتاح (مثال: <code>مفتاح 1</code>):")

        elif data == "refresh_one_list" and is_owner(uid):
            keys = db_query("SELECT id, key_name FROM system_keys", fetch=True)
            markup = types.InlineKeyboardMarkup(row_width=1)
            for kid, kname in keys:
                markup.add(types.InlineKeyboardButton(f"🔄 تنشيط: {kname}", callback_data=f"do_refresh_key_{kid}"))
            markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="manage_keys"))
            send_menu(uid, "🔧 <b>اختر المفتاح لإعادة تنشيطه:</b>", markup, call.id)

        elif data.startswith("do_refresh_key_") and is_owner(uid):
            db_query("UPDATE system_keys SET status='active', last_refresh=? WHERE id=?", (time.strftime("%Y-%m-%d %H:%M"), int(data.split("_")[3])))
            bot.answer_callback_query(call.id, "✅ تم تنشيط المفتاح!", show_alert=True)
            send_menu(uid, "👑 <b>لوحة تحكم المالك:</b>", owner_menu())

        elif data == "del_sys_key_list" and is_owner(uid):
            keys = db_query("SELECT id, key_name FROM system_keys", fetch=True)
            markup = types.InlineKeyboardMarkup(row_width=1)
            for kid, kname in keys:
                markup.add(types.InlineKeyboardButton(f"🗑 حذف: {kname}", callback_data=f"do_del_key_{kid}"))
            markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="manage_keys"))
            send_menu(uid, "🗑 <b>اختر المفتاح لحذفه:</b>", markup, call.id)

        elif data.startswith("do_del_key_") and is_owner(uid):
            db_query("DELETE FROM system_keys WHERE id=?", (int(data.split("_")[3]),))
            bot.answer_callback_query(call.id, "✅ تم حذف المفتاح.", show_alert=True)
            send_menu(uid, "👑 <b>لوحة تحكم المالك:</b>", owner_menu())

        elif data == "sys_diag" and is_owner(uid):
            t0 = time.time()
            db_query("PRAGMA integrity_check", fetchone=True)
            ping_ms = int((time.time() - t0) * 1000)
            uptime_str = str(timedelta(seconds=int(time.time() - START_TIME)))
            errs = db_query("SELECT error_text, created_at FROM error_logs ORDER BY id DESC LIMIT 3", fetch=True)
            err_txt = "\n".join([f"⚠️ [{dt}] {er[:80]}" for er, dt in errs]) if errs else "✅ لا توجد أخطاء."
            report = f"🩺 <b>فحص النظام:</b>\n⚡ Ping: <b>{ping_ms} ms</b>\n⏱ التشغيل: <b>{uptime_str}</b>\n\n📋 <b>الأخطاء:</b>\n{err_txt}"
            markup = types.InlineKeyboardMarkup()
            markup.add(types.InlineKeyboardButton("🧹 مسح السجل", callback_data="clear_errors"))
            markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="owner_panel"))
            send_menu(uid, report, markup, call.id)

        elif data == "clear_errors" and is_owner(uid):
            db_query("DELETE FROM error_logs")
            bot.answer_callback_query(call.id, "🧹 تم مسح سجل الأخطاء.", show_alert=True)
            send_menu(uid, "👑 <b>لوحة تحكم المالك:</b>", owner_menu())

        elif data == "edit_welcome" and is_owner(uid):
            with state_lock:
                user_states[uid] = {"step": "edit_welcome"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "✏️ أرسل نص الترحيب الجديد (استخدم <code>{name}</code>):")

        elif data == "set_force_sub" and is_owner(uid):
            with state_lock:
                user_states[uid] = {"step": "force_sub"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, f"📌 القناة الحالية: <b>{get_setting('force_channel') or 'معطل'}</b>\nأرسل المعرف الجديد أو <code>الغاء</code>:")

        elif data == "del_content_start" and is_owner(uid):
            items = db_query("SELECT id, title FROM content ORDER BY id DESC LIMIT 20", fetch=True)
            markup = types.InlineKeyboardMarkup(row_width=1)
            for cid, title in items:
                markup.add(types.InlineKeyboardButton(f"🗑 {title}", callback_data=f"confirm_del_{cid}"))
            markup.add(types.InlineKeyboardButton("🔙 رجوع للمركز الموحد", callback_data="unified_hub"))
            send_menu(uid, "🗑 <b>اضغط على المحتوى لحذفه:</b>", markup, call.id)

        elif data.startswith("confirm_del_") and is_owner(uid):
            cid = int(data.split("_")[2])
            db_query("DELETE FROM content WHERE id=?", (cid,))
            db_query("DELETE FROM favorites WHERE content_id=?", (cid,))
            bot.answer_callback_query(call.id, "✅ تم الحذف.", show_alert=True)
            send_menu(uid, "📚 <b>مركز المحتوى والاستراتيجيات الموحد:</b>", unified_hub_menu())

        elif data == "manage_sections" and is_owner(uid):
            markup = types.InlineKeyboardMarkup(row_width=1)
            markup.add(
                types.InlineKeyboardButton("➕ إضافة قسم جديد", callback_data="add_sec_new"),
                types.InlineKeyboardButton("🗑 حذف قسم", callback_data="del_sec_list"),
                types.InlineKeyboardButton("🔙 رجوع للمركز الموحد", callback_data="unified_hub")
            )
            send_menu(uid, "📂 <b>إدارة الأقسام:</b>", markup, call.id)

        elif data == "add_sec_new" and is_owner(uid):
            with state_lock:
                user_states[uid] = {"step": "new_sec"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "📂 أرسل اسم القسم الجديد:")

        elif data == "del_sec_list" and is_owner(uid):
            sections = db_query("SELECT id, name FROM sections", fetch=True)
            markup = types.InlineKeyboardMarkup(row_width=1)
            for sid, sname in sections:
                markup.add(types.InlineKeyboardButton(f"🗑 {sname}", callback_data=f"del_sec_do_{sid}"))
            markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="manage_sections"))
            send_menu(uid, "🗑 <b>اختر القسم لحذفه:</b>", markup, call.id)

        elif data.startswith("del_sec_do_") and is_owner(uid):
            sid = int(data.split("_")[3])
            db_query("DELETE FROM sections WHERE id=?", (sid,))
            db_query("DELETE FROM content WHERE section_id=?", (sid,))
            bot.answer_callback_query(call.id, "✅ تم حذف القسم.", show_alert=True)
            send_menu(uid, "📚 <b>مركز المحتوى والاستراتيجيات الموحد:</b>", unified_hub_menu())

        elif data == "manage_mods" and is_owner(uid):
            mods = db_query("SELECT user_id FROM mods", fetch=True)
            mod_list = "\n".join([f"• <code>{m[0]}</code>" for m in mods]) if mods else "لا يوجد مشرفون."
            markup = types.InlineKeyboardMarkup(row_width=2)
            markup.add(
                types.InlineKeyboardButton("➕ رفع مشرف", callback_data="add_mod"),
                types.InlineKeyboardButton("➖ تنزيل مشرف", callback_data="rem_mod")
            )
            markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="owner_panel"))
            send_menu(uid, f"👮‍♂️ <b>المشرفون الحاليون:</b>\n{mod_list}", markup, call.id)

        elif data == "manage_mod_perms" and is_owner(uid):
            mods = db_query("SELECT user_id FROM mods", fetch=True)
            markup = types.InlineKeyboardMarkup(row_width=1)
            if not mods:
                markup.add(types.InlineKeyboardButton("لا يوجد مشرفون حالياً", callback_data="none"))
            else:
                for (m_id,) in mods:
                    markup.add(types.InlineKeyboardButton(f"👮‍♂️ مشرف: {m_id}", callback_data=f"mod_perms_{m_id}"))
            markup.add(types.InlineKeyboardButton("🔙 رجوع", callback_data="owner_panel"))
            send_menu(uid, "⚙️ <b>اختر مشرفاً للتحكم في صلاحياته وميزاته:</b>", markup, call.id)

        elif data.startswith("mod_perms_") and is_owner(uid):
            m_id = int(data.split("_")[2])
            ensure_mod_perms(m_id)
            markup = types.InlineKeyboardMarkup(row_width=1)
            for key, label in MOD_PERM_LABELS.items():
                enabled = mod_has_perm(m_id, key)
                icon = "🟢" if enabled else "🔴"
                markup.add(types.InlineKeyboardButton(f"{icon} {label}", callback_data=f"toggle_mod_perm_{m_id}_{key}"))
            markup.add(types.InlineKeyboardButton("🔙 قائمة المشرفين", callback_data="manage_mod_perms"))
            send_menu(uid, f"⚙️ <b>صلاحيات المشرف:</b> <code>{m_id}</code>", markup, call.id)

        elif data.startswith("toggle_mod_perm_") and is_owner(uid):
            parts = data.split("_")
            m_id = int(parts[3])
            perm_key = "_".join(parts[4:])
            if perm_key in MOD_PERM_LABELS:
                ensure_mod_perms(m_id)
                cur = 1 if mod_has_perm(m_id, perm_key) else 0
                new_val = 0 if cur == 1 else 1
                db_query(
                    "INSERT OR REPLACE INTO mod_permissions (user_id, perm_key, enabled) VALUES (?, ?, ?)",
                    (m_id, perm_key, new_val)
                )
                bot.answer_callback_query(call.id, "✅ تم تحديث الصلاحية.")
            call.data = f"mod_perms_{m_id}"
            handle_callbacks(call)

        elif data == "add_mod" and is_owner(uid):
            with state_lock:
                user_states[uid] = {"step": "add_mod"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "👮‍♂️ أرسل آيدي الشخص لرفعه كمشرف:")

        elif data == "rem_mod" and is_owner(uid):
            with state_lock:
                user_states[uid] = {"step": "rem_mod"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "➖ أرسل آيدي المشرف لإزالته:")

        elif data == "broadcast_start" and (is_owner(uid) or mod_has_perm(uid, "can_broadcast")):
            with state_lock:
                user_states[uid] = {"step": "broadcast"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "📢 أرسل الرسالة ليتم إذاعتها لجميع الأعضاء المعتمدين (ستظهر تحت «رسالة من الإدارة»):")

        elif data == "ban_manage" and is_owner(uid):
            with state_lock:
                user_states[uid] = {"step": "ban_toggle"}
            bot.answer_callback_query(call.id)
            bot.send_message(uid, "🚫 أرسل آيدي العضو لحظره أو فك حظره:")

        elif data in ["toggle_maint", "toggle_prot", "toggle_mode", "toggle_cons", "toggle_approval"] and is_owner(uid):
            if data == "toggle_maint": set_setting("maintenance", "0" if get_setting("maintenance") == "1" else "1")
            elif data == "toggle_prot": set_setting("protect_content", "0" if get_setting("protect_content") == "1" else "1")
            elif data == "toggle_mode": set_setting("system_mode", "paid" if get_setting("system_mode") == "free" else "free")
            elif data == "toggle_cons": set_setting("consultations", "0" if get_setting("consultations") == "1" else "1")
            elif data == "toggle_approval": set_setting("require_approval", "0" if get_setting("require_approval") == "1" else "1")
            send_menu(uid, "✅ تم تحديث الإعداد بنجاح.", owner_menu(), call.id)

        elif data == "backup_db" and is_owner(uid):
            bot.answer_callback_query(call.id)
            with open(DB_FILE, "rb") as f:
                bot.send_document(uid, f, caption="💾 نسخة احتياطية لقاعدة بيانات البوت.")
            send_menu(uid, "👑 <b>لوحة تحكم المالك:</b>", owner_menu())

    except Exception as e:
        log_error(f"Callback({data}): {e}")

# ================= معالجة الرسائل =================
@bot.message_handler(content_types=['text', 'video', 'document', 'photo'])
def handle_messages(message):
    uid = message.from_user.id
    if is_banned(uid) or not is_approved_user(uid): return
    with state_lock:
        state = user_states.get(uid)
    if not state: return
    step = state.get("step")

    try:
        if step == "live_title" and (is_owner(uid) or mod_has_perm(uid, "can_alerts")) and message.text:
            with state_lock:
                state["live_title"] = message.text.strip()
                state["step"] = "live_target"
            markup = types.InlineKeyboardMarkup(row_width=1)
            markup.add(
                types.InlineKeyboardButton("📂 ربط بقسم أكاديمي", callback_data="live_link_type_section"),
                types.InlineKeyboardButton("🎬 ربط باستراتيجية راصد", callback_data="live_link_type_strategy"),
                types.InlineKeyboardButton("📖 ربط بدرس محدد", callback_data="live_link_type_lesson"),
                types.InlineKeyboardButton("🌐 بث عام بدون ربط", callback_data="live_link_type_general"),
            )
            bot.send_message(uid, "🎯 <b>اختر ما الذي ستشرحه في هذا البث المباشر:</b>", reply_markup=markup)

        elif step == "live_url" and (is_owner(uid) or mod_has_perm(uid, "can_alerts")) and message.text:
            raw = message.text.strip()
            with state_lock:
                state["stream_url"] = "" if raw.lower() in ("تلقائي", "auto") else extract_url(raw) or ""
                state["step"] = "live_notes"
            bot.send_message(uid, "📝 أرسل <b>ملاحظات البث</b> (أو اكتب <code>تخطي</code> ثم سيتم إطلاق البث وإشعار الأعضاء):")

        elif step == "live_notes" and (is_owner(uid) or mod_has_perm(uid, "can_alerts")) and message.text:
            raw = message.text.strip()
            with state_lock:
                state["notes"] = "" if raw in ("تخطي", "skip") else raw
                user_states.pop(uid, None)
            publish_live_session(uid, state)

        elif step == "edit_live_url" and (is_owner(uid) or mod_has_perm(uid, "can_alerts")) and message.text:
            lid = state["live_id"]
            raw = message.text.strip()
            with state_lock:
                user_states.pop(uid, None)
            row = db_query("SELECT session_token FROM live_sessions WHERE id=?", (lid,), fetchone=True)
            token_str = (row[0] if row and row[0] else secrets.token_hex(4))
            new_url = build_live_room_url(lid, token_str) if raw.lower() in ("تلقائي", "auto") else (extract_url(raw) or "")
            if not new_url:
                bot.send_message(uid, "❌ أرسل رابطاً صحيحاً أو اكتب <code>تلقائي</code>.", reply_markup=owner_menu() if is_owner(uid) else mod_menu(uid))
                return
            db_query("UPDATE live_sessions SET stream_url=?, session_token=?, is_live=1 WHERE id=?", (new_url, token_str, lid))
            bot.send_message(uid, f"✅ تم تحديث رابط البث #{lid}:\n<code>{new_url}</code>", reply_markup=owner_menu() if is_owner(uid) else mod_menu(uid))

        elif step == "broadcast_ai_topic" and (is_owner(uid) or mod_has_perm(uid, "can_broadcast")) and message.text:
            topic = message.text.strip()
            with state_lock:
                user_states.pop(uid, None)
            bot.send_message(uid, "⏳ <b>الذكاء الاصطناعي يصيغ رسالة الإذاعة الآن...</b>")

            def run_ai_broadcast():
                prompt = (
                    f"اكتب رسالة إذاعة عربية احترافية وقوية لأعضاء أكاديمية وبوت تداول حول الموضوع التالي:\n{topic}\n"
                    "اجعل الصياغة واضحة، ملهمة، ومباشرة دون مقدمات أو شرح خارجي."
                )
                draft, err = call_gemini_ai(prompt)
                final_body = draft.strip() if (draft and not err) else topic
                users = db_query("SELECT user_id FROM users WHERE is_banned=0 AND is_approved=1", fetch=True)
                sent = 0
                for (u,) in users:
                    try:
                        send_admin_header_message(u, final_body)
                        sent += 1
                    except Exception:
                        pass
                bot.send_message(
                    uid,
                    f"📢 تمت الإذاعة الذكية إلى <b>{sent}</b> عضو معتمد.",
                    reply_markup=owner_menu() if is_owner(uid) else mod_menu(uid)
                )

            threading.Thread(target=run_ai_broadcast, daemon=True).start()

        elif step == "custom_strat_interval" and is_owner(uid) and message.text:
            raw = message.text.strip()
            sid = state["strategy_id"]
            with state_lock:
                user_states.pop(uid, None)
            if not raw.isdigit() or int(raw) < 1:
                bot.send_message(uid, "❌ أرسل رقماً صحيحاً بالدقائق (مثال: <code>5</code>).", reply_markup=owner_menu())
                return
            sec = int(raw) * 60
            db_query("UPDATE strategies SET scan_interval_sec=? WHERE id=?", (sec, sid))
            bot.send_message(uid, f"✅ تم تحديث فحص الاستراتيجية إلى: <b>{format_interval(sec)}</b>", reply_markup=owner_menu())

        elif step == "custom_quiz_count" and message.text:
            raw = message.text.strip()
            with state_lock:
                user_states.pop(uid, None)
            if not raw.isdigit():
                bot.send_message(uid, "❌ أرسل رقماً صحيحاً فقط (مثال: <code>7</code>).", reply_markup=main_menu(uid))
                return
            question_count = max(1, min(MAX_CUSTOM_QUIZ_QUESTIONS, int(raw)))
            generate_and_start_ai_quiz(uid, question_count, state["q_cnt"], state["today"])

        elif step == "strat_name" and is_owner(uid) and message.text:
            with state_lock:
                user_states[uid] = {"step": "strat_mode", "strat_name": message.text.strip()}
            markup = types.InlineKeyboardMarkup(row_width=1)
            markup.add(
                types.InlineKeyboardButton("🔔 تنبيه شروط فقط (بدون شراء/بيع)", callback_data="set_strat_mode_alert_only"),
                types.InlineKeyboardButton("🎯 توصية دخول كاملة (شراء/بيع + أهداف)", callback_data="set_strat_mode_signal")
            )
            bot.send_message(uid, "⚙️ اختر <b>نوع التنبيه</b> المطلوب لهذه الاستراتيجية:", reply_markup=markup)

        elif step == "collect_batch" and is_owner(uid):
            target_count = state["target_count"]
            items = state["items"]
            entry = None

            if message.content_type in ["video", "document"]:
                file_id = message.video.file_id if message.content_type == "video" else message.document.file_id
                entry = {"kind": "telegram", "file_id": file_id}
            elif message.content_type == "text":
                url = extract_url(message.text)
                if not url:
                    bot.send_message(uid, "❌ أرسل فيديو مباشرة أو رابط فيديو صالح (مثل Google Drive).")
                    return
                entry = {"kind": "url", "url": url}
            else:
                bot.send_message(uid, "❌ أرسل فيديو أو ملف أو رابط فيديو صالح.")
                return

            with state_lock:
                items.append(entry)
                received = len(items)
            if received < target_count:
                bot.send_message(uid, f"📥 تم استلام الملف <b>{received}/{target_count}</b>. أرسل التالي:")
                return

            sname = state["strat_name"]
            smode = state["mode"]
            is_new = state.get("is_new_strategy", False)
            with state_lock:
                user_states.pop(uid, None)

            if is_new:
                default_scope = get_setting("scanner_scope") or "gold"
                db_query(
                    "INSERT INTO strategies (name, mode, scope, scan_interval_sec, rules_text, is_active, created_at) VALUES (?, ?, ?, ?, '', 1, ?)",
                    (sname, smode, default_scope, DEFAULT_INTERVAL_SECONDS, time.strftime("%Y-%m-%d %H:%M"))
                )
                row = db_query("SELECT last_insert_rowid()", fetchone=True)
                sid = row[0]
                start_lesson_num = 1
            else:
                sid = state["strategy_id"]
                max_row = db_query(
                    "SELECT COALESCE(MAX(lesson_number), 0) FROM strategy_lessons WHERE strategy_id=?",
                    (sid,),
                    fetchone=True
                )
                start_lesson_num = (max_row[0] if max_row else 0) + 1

            bot.send_message(
                uid,
                f"⏳ تم استلام <b>{target_count}/{target_count}</b> ملفات لاستراتيجية <b>{sname}</b>. جاري التحليل والدمج بالذكاء الاصطناعي..."
            )
            threading.Thread(
                target=process_batch_items_for_strategy,
                args=(uid, sid, sname, smode, list(items), start_lesson_num, is_new),
                daemon=True
            ).start()

        elif step == "lot_calc" and message.text:
            with state_lock:
                user_states.pop(uid, None)
            try:
                bal, risk, sl = map(float, message.text.split())
                risk_amt = bal * (risk / 100.0)
                lot = round(risk_amt / (sl * 10.0), 2)
                txt = f"🧮 <b>حاسبة اللوت:</b>\n💰 رأس المال: <b>{bal}$</b>\n⚠️ المخاطرة: <b>{round(risk_amt, 2)}$</b>\n✅ <b>اللوت المناسب: <code>{lot}</code></b>"
                bot.send_message(uid, txt, reply_markup=main_menu(uid))
            except Exception:
                bot.send_message(uid, "❌ صيغة غير صحيحة! مثال: <code>1000 1 20</code>", reply_markup=main_menu(uid))

        elif step == "redeem_guest_code" and is_owner(uid) and message.text:
            parts = message.text.strip().split()
            code = parts[0]
            target_uid = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else uid
            with state_lock:
                user_states.pop(uid, None)
            res = db_query("SELECT days, is_used FROM guest_codes WHERE code=?", (code,), fetchone=True)
            if not res or res[1] == 1:
                bot.send_message(uid, "❌ الكود غير صحيح أو مستخدم.", reply_markup=owner_menu())
            else:
                until = time.time() + (res[0] * 86400)
                db_query("UPDATE users SET is_approved=1, is_vip=1, vip_until=? WHERE user_id=?", (until, target_uid))
                db_query("UPDATE guest_codes SET is_used=1, used_by=? WHERE code=?", (target_uid, code))
                bot.send_message(uid, f"🎉 تم تفعيل الكود للآيدي <code>{target_uid}</code> لمدة <b>{res[0]} أيام</b>!", reply_markup=owner_menu())

        elif step == "search" and message.text:
            q = f"%{message.text}%"
            items = db_query("SELECT id, title FROM content WHERE title LIKE ? OR text_body LIKE ? LIMIT 15", (q, q), fetch=True)
            with state_lock:
                user_states.pop(uid, None)
            if not items:
                bot.send_message(uid, "❌ لا توجد نتائج.", reply_markup=main_menu(uid))
                return
            markup = types.InlineKeyboardMarkup(row_width=1)
            for cid, title in items:
                markup.add(types.InlineKeyboardButton(f"🔎 {title}", callback_data=f"get_item_{cid}"))
            markup.add(types.InlineKeyboardButton("🏠 القائمة الرئيسية", callback_data="back_home"))
            bot.send_message(uid, "🔍 <b>نتائج البحث:</b>", reply_markup=markup)

        elif step == "contact":
            with state_lock:
                user_states.pop(uid, None)
            info = f"📞 <b>استشارة من عضو:</b> {message.from_user.first_name} (<code>{uid}</code>)\n\n"
            reply_btn = types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("↩️ الرد على العضو", callback_data=f"reply_user_{uid}"))
            if message.text:
                bot.send_message(OWNER_ID, info + message.text, reply_markup=reply_btn)
            else:
                bot.forward_message(OWNER_ID, uid, message.message_id)
                bot.send_message(OWNER_ID, info, reply_markup=reply_btn)
            bot.send_message(uid, "✅ تم إرسال رسالتك للإدارة.", reply_markup=main_menu(uid))

        elif step == "reply_to_user" and is_owner(uid):
            tid = state["target_id"]
            with state_lock:
                user_states.pop(uid, None)
            try:
                send_admin_header_message(tid, message.text)
                bot.send_message(uid, "✅ تم إرسال ردك بنجاح.", reply_markup=owner_menu())
            except Exception:
                bot.send_message(uid, "❌ تعذر إرسال الرد.", reply_markup=owner_menu())

        elif step == "inspect_user" and is_owner(uid) and message.text:
            with state_lock:
                user_states.pop(uid, None)
            if message.text.isdigit():
                tid = int(message.text)
                u = db_query("SELECT first_name, username, is_banned, is_approved, is_vip, points, joined_at, last_active FROM users WHERE user_id=?", (tid,), fetchone=True)
                if u:
                    txt = (
                        f"📋 <b>معلومات العضو:</b>\n\n"
                        f"👤 الاسم: <b>{u[0]}</b> | @{u[1] or '-'}\n"
                        f"🆔 الآيدي: <code>{tid}</code>\n"
                        f"🛡 الاعتماد: <b>{'معتمد ✅' if u[3] == 1 else 'معلق ⏳'}</b>\n"
                        f"🏆 النقاط: <b>{u[5]}</b> | 💎 VIP: <b>{'✅' if u[4] == 1 else '❌'}</b>\n"
                        f"📅 الدخول: <b>{u[6]}</b> | 🕒 آخر نشاط: <b>{u[7] or '-'}</b>"
                    )
                    bot.send_message(uid, txt, reply_markup=owner_menu())
                else:
                    bot.send_message(uid, "❌ العضو غير مسجل.", reply_markup=owner_menu())

        elif step == "edit_points" and is_owner(uid) and message.text:
            with state_lock:
                user_states.pop(uid, None)
            try:
                tid, pts = map(int, message.text.split())
                db_query("UPDATE users SET points = points + ? WHERE user_id=?", (pts, tid))
                bot.send_message(uid, f"✅ تم تعديل نقاط <code>{tid}</code> بمقدار <b>{pts}</b>.", reply_markup=owner_menu())
            except Exception:
                bot.send_message(uid, "❌ صيغة غير صحيحة.", reply_markup=owner_menu())

        elif step == "toggle_vip_user" and is_owner(uid) and message.text:
            with state_lock:
                user_states.pop(uid, None)
            if message.text.isdigit():
                tid = int(message.text)
                cur = db_query("SELECT is_vip FROM users WHERE user_id=?", (tid,), fetchone=True)
                if cur:
                    nv = 0 if cur[0] == 1 else 1
                    db_query("UPDATE users SET is_vip=?, is_approved=1 WHERE user_id=?", (nv, tid))
                    bot.send_message(uid, "✅ تم تفعيل VIP." if nv == 1 else "❌ تم إلغاء VIP.", reply_markup=owner_menu())

        elif step == "edit_strategy" and is_owner(uid) and message.text:
            set_setting("strategy_rules", message.text)
            with state_lock:
                user_states.pop(uid, None)
            bot.send_message(uid, "✅ تم تحديث قواعد الاستراتيجية النصية!", reply_markup=unified_hub_menu())

        elif step == "set_dev_username" and is_owner(uid) and message.text:
            raw = message.text.strip()
            val = "" if raw in ["الغاء", "إلغاء"] else raw.lstrip("@")
            set_setting("dev_username", val)
            with state_lock:
                user_states.pop(uid, None)
            bot.send_message(uid, "✅ تم تحديث يوزر المطور/المالك.", reply_markup=owner_menu())

        elif step == "add_sys_key_name" and is_owner(uid) and message.text:
            with state_lock:
                user_states[uid] = {"step": "add_sys_key_val", "kname": message.text.strip()}
            bot.send_message(uid, "🔑 أرسل الآن <b>مفتاح Gemini API</b>:")

        elif step == "add_sys_key_val" and is_owner(uid) and message.text:
            try:
                db_query(
                    "INSERT INTO system_keys (key_name, key_value, status, last_refresh) VALUES (?, ?, 'active', ?)",
                    (state["kname"], message.text.strip(), time.strftime("%Y-%m-%d %H:%M"))
                )
                bot.send_message(uid, f"✅ تم حفظ وتنشيط المفتاح <b>{state['kname']}</b>!", reply_markup=owner_menu())
            except Exception:
                bot.send_message(uid, "⚠️ هذا المفتاح مسجل بالفعل.", reply_markup=owner_menu())
            with state_lock:
                user_states.pop(uid, None)

        elif step == "add_title" and (is_owner(uid) or mod_has_perm(uid, "can_content")) and message.text:
            with state_lock:
                user_states[uid]["title"] = message.text
                user_states[uid]["step"] = "add_body"
            bot.send_message(uid, "📤 أرسل الآن <b>الفيديو / الملف / الصورة / الشرح</b>:")

        elif step == "add_body" and (is_owner(uid) or mod_has_perm(uid, "can_content")):
            sec_id, title = state["sec_id"], state["title"]
            ctype, file_id, text_body = "text", "", ""
            if message.content_type == "video": ctype, file_id, text_body = "video", message.video.file_id, message.caption or ""
            elif message.content_type == "document": ctype, file_id, text_body = "document", message.document.file_id, message.caption or ""
            elif message.content_type == "photo": ctype, file_id, text_body = "photo", message.photo[-1].file_id, message.caption or ""
            else: ctype, text_body = "text", message.text
            db_query(
                "INSERT INTO content (section_id, title, content_type, file_id, text_body, added_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (sec_id, title, ctype, file_id, text_body, uid, time.strftime("%Y-%m-%d %H:%M"))
            )
            with state_lock:
                user_states.pop(uid, None)
            bot.send_message(uid, "✅ تم نشر المحتوى بنجاح!", reply_markup=unified_hub_menu() if is_owner(uid) else mod_menu(uid))

        elif step == "signal_alert" and (is_owner(uid) or mod_has_perm(uid, "can_alerts")) and message.text:
            with state_lock:
                user_states.pop(uid, None)
            msg_text = message.text
            def send_signals_bg():
                users = db_query("SELECT user_id FROM users WHERE is_banned=0 AND is_approved=1", fetch=True)
                sent = 0
                for (u,) in users:
                    try:
                        send_admin_header_message(u, f"⚡ <b>تنبيه فرصة تداول جديدة!</b>\n━━━━━━━━━━━━━━\n{msg_text}\n━━━━━━━━━━━━━━")
                        sent += 1
                    except Exception:
                        pass
                bot.send_message(uid, f"✅ تم الإرسال إلى <b>{sent}</b> عضو.", rep