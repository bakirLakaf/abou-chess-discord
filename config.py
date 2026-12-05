# -*- coding: utf-8 -*-
"""
config.py — قراءة الإعدادات من ملف .env
كل الإعدادات الحساسة (التوكن) تبقى في .env وليس داخل الكود.
"""
import os
from dotenv import load_dotenv

load_dotenv()


def _get_int(name: str, default: int | None = None) -> int | None:
    """يقرأ رقم من متغيرات البيئة، ويرجع القيمة الافتراضية إذا كان فارغ أو غلط."""
    value = os.getenv(name, "").strip()
    if not value:
        return default
    try:
        return int(value)
    except ValueError:
        print(f"[تحذير] القيمة {name}={value!r} ليست رقم، استعملنا {default}")
        return default


# ===== أساسي =====
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
# ID تاع السيرفر: يخلي أوامر / تظهر فورًا بدل ما تستنى حتى ساعة
GUILD_ID = _get_int("GUILD_ID")

# ===== هوية السيرفر =====
SERVER_NAME = os.getenv("SERVER_NAME", "ABOU CHESS").strip()
YOUTUBE_URL = os.getenv("YOUTUBE_URL", "").strip()
FACEBOOK_URL = os.getenv("FACEBOOK_URL", "https://facebook.com/abouchess").strip()

# ===== لغز اليوم =====
TIMEZONE = os.getenv("TIMEZONE", "Africa/Algiers").strip()
DAILY_PUZZLE_HOUR = _get_int("DAILY_PUZZLE_HOUR", 20)
DAILY_PUZZLE_MINUTE = _get_int("DAILY_PUZZLE_MINUTE", 0)

# ===== تنبيهات اليوتيوب =====
YOUTUBE_CHANNEL_ID = os.getenv("YOUTUBE_CHANNEL_ID", "").strip()
YOUTUBE_CHECK_MINUTES = _get_int("YOUTUBE_CHECK_MINUTES", 15)

# ===== Lichess (اختياري) =====
# توكن Lichess بصلاحية tournament:write — باش /tournament يخلق بطولة Arena حقيقية
LICHESS_TOKEN = os.getenv("LICHESS_TOKEN", "").strip()

# ===== مسابقة الألغاز =====
# نهار إعلان بطل الأسبوع: 0=الاثنين ... 4=الجمعة ... 6=الأحد
WEEKLY_RESET_DAY = _get_int("WEEKLY_RESET_DAY", 4)
WEEKLY_RESET_HOUR = _get_int("WEEKLY_RESET_HOUR", 21)

# ===== Telegram (اختياري) — التحكم والإشعارات =====
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "").strip()
# IDs تاع الأشخاص المسموحلهم (مفصولين بفاصلة). البوت يعطيك ID تاعك كي تبعثلو /start
TELEGRAM_ADMIN_IDS = [int(x) for x in os.getenv("TELEGRAM_ADMIN_IDS", "").replace(" ", "").split(",")
                      if x.lstrip("-").isdigit()]

# قراءة نص الرسائل (لازم تفعّل MESSAGE CONTENT INTENT في Developer Portal)
# يخلي رسائل التذاكر توصلك كاملة في Telegram
ENABLE_MESSAGE_CONTENT = os.getenv("ENABLE_MESSAGE_CONTENT", "false").strip().lower() in ("1", "true", "yes")

# ===== سيرفر فحص الحالة (Health check) =====
PORT = _get_int("PORT", 5000)

# ===== مسارات =====
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
LOGS_DIR = os.path.join(BASE_DIR, "logs")
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
ICON_PATH = os.path.join(ASSETS_DIR, "icon.png")
WELCOME_BG_PATH = os.path.join(ASSETS_DIR, "welcome_bg.png")  # اختياري: خلفية بطاقة الترحيب
FONTS_DIR = os.path.join(ASSETS_DIR, "fonts")

USER_AGENT = "AbouChessDiscordBot/1.0 (+discord bot)"
