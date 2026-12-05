# -*- coding: utf-8 -*-
"""
server_layout.py — هيكلة السيرفر كاملة (الرتب + الفئات + القنوات).
حاب تبدّل اسم ولا لون؟ بدّل هنا وعاود /setup — البوت يطبّق التغييرات.

ملاحظة مهمة: "key" هو المعرّف الداخلي، لا تبدّلوش بعد أول /setup.

أنواع الوصول (access):
  everyone_read   : يشوفها الجميع (حتى قبل التحقق) بلا كتابة
  verify          : تظهر غير للي ما تحققش، وتختفي بعد التحقق
  members         : للأعضاء، قراءة وكتابة (أو دخول وكلام في الصوتي)
  members_read    : للأعضاء، قراءة برك
  members_threads : قراءة برك + الكتابة داخل الثريدات (ألغاز، تذاكر)
  members_listen  : صوتي: الأعضاء يسمعو برك، الإدارة تهدر
  stat            : صوتي مقفول يبيّن رقم (عدّاد)
  staff           : للإدارة والمشرفين برك
"""

# ألوان هوية ABOU CHESS (نيون)
NEON_CYAN = 0x00E5FF
NEON_MAGENTA = 0xFF2BD6
NEON_GREEN = 0x39FF14
GOLD = 0xFFC400

# ===== المستويات حسب التصنيف =====
# (key, أدنى تصنيف) — مرتبة من الأعلى للأسفل
LEVELS = [
    ("lvl_expert", 1900),
    ("lvl_advanced", 1400),
    ("lvl_intermediate", 1000),
    ("lvl_beginner", 0),
]
LEVEL_ROLE_KEYS = [k for k, _ in LEVELS]
# نص الزر في لوحة الرتب
LEVEL_RANGES = {
    "lvl_beginner": "أقل من 1000",
    "lvl_intermediate": "من 1000 لـ 1400",
    "lvl_advanced": "من 1400 لـ 1900",
    "lvl_expert": "فوق 1900",
}

# ===== الرتب (من الأعلى للأسفل — البوت يرتّبها هكذا) =====
ROLES = [
    {"key": "admin", "name": "👑 الإدارة", "color": NEON_MAGENTA, "hoist": True, "perms": "admin"},
    {"key": "mod", "name": "🛡️ مشرف", "color": NEON_CYAN, "hoist": True, "perms": "mod"},
    {"key": "champion", "name": "🏆 بطل الأسبوع", "color": GOLD, "hoist": True, "perms": "none"},
    # المستويات: hoist=True باش قائمة الأعضاء تتقسم حسب المستوى
    {"key": "lvl_expert", "name": "🔴 وزير", "color": 0xFF3B5C, "hoist": True, "perms": "none"},
    {"key": "lvl_advanced", "name": "🟣 رخ", "color": 0xB15CFF, "hoist": True, "perms": "none"},
    {"key": "lvl_intermediate", "name": "🔵 حصان", "color": 0x3D9BFF, "hoist": True, "perms": "none"},
    {"key": "lvl_beginner", "name": "🟢 بيدق", "color": 0x3DDC84, "hoist": True, "perms": "none"},
    {"key": "linked", "name": "✅ حساب مربوط", "color": 0, "hoist": False, "perms": "none"},
    {"key": "member", "name": "♟️ عضو", "color": 0, "hoist": False, "perms": "none"},
    # رتب التنبيهات (اختيارية)
    {"key": "ping_videos", "name": "🔔 تنبيهات الفيديوهات", "color": 0, "hoist": False, "perms": "none", "mentionable": True},
    {"key": "ping_puzzle", "name": "🧩 تنبيه لغز اليوم", "color": 0, "hoist": False, "perms": "none", "mentionable": True},
    {"key": "ping_tournaments", "name": "🏆 تنبيهات البطولات", "color": 0, "hoist": False, "perms": "none", "mentionable": True},
    {"key": "ping_challenges", "name": "⚔️ تنبيه التحديات", "color": 0, "hoist": False, "perms": "none", "mentionable": True},
]
PING_ROLE_KEYS = ["ping_videos", "ping_puzzle", "ping_tournaments", "ping_challenges"]

# ===== الفئات والقنوات =====
# كل قناة: (key, type, name, access, topic)   type = text | voice
CATEGORIES = [
    {
        "key": "cat_stats",
        "name": "📊 الإحصائيات",
        "access": "members",
        "channels": [
            # الاسم الحقيقي يتبدّل وحدو كل شوية (عدّاد)
            ("stat_members", "voice", "👥 الأعضاء: …", "stat", None),
            ("stat_linked", "voice", "🔗 حسابات مربوطة: …", "stat", None),
        ],
    },
    {
        "key": "cat_info",
        "name": "📌 ABOU CHESS",
        "access": "members",
        "channels": [
            ("welcome", "text", "👋・الترحيب", "everyone_read", "مرحبا بك في عائلة ABOU CHESS ♟️"),
            ("rules", "text", "📜・القوانين", "everyone_read", "اقرأ القوانين قبل كل شيء"),
            ("verify", "text", "✅・التحقق", "verify", "اضغط الزر باش تفتح السيرفر"),
            ("announcements", "text", "📣・الإعلانات", "members_read", "أخبار السيرفر والقناة"),
            ("videos", "text", "🎥・فيديوهات-القناة", "members_read", "كل فيديو جديد ينزل هنا تلقائيًا"),
            ("roles", "text", "🎭・اختر-رتبتك", "members_read", "اختر مستواك والتنبيهات اللي تحبها"),
            ("link", "text", "🔗・اربط-حسابك", "members_read", "اربط chess.com أو lichess ومستواك يتحدد وحدو"),
            ("tickets", "text", "📩・تواصل-مع-الإدارة", "members_threads", "عندك مشكل؟ افتح تذكرة خاصة"),
        ],
    },
    {
        "key": "cat_chat",
        "name": "💬 الدردشة",
        "access": "members",
        "channels": [
            ("general", "text", "💬・الدردشة-العامة", "members", "دردشة عامة — بالاحترام"),
            ("media", "text", "🖼️・صور-وميمز", "members", "ميمز الشطرنج وصوركم"),
            ("achievements", "text", "🎉・إنجازات", "members", "طلعت في التصنيف؟ ربحت بطولة؟ شاركنا!"),
            ("suggestions", "text", "💡・اقتراحات", "members", "اقتراحات للفيديوهات والسيرفر — صوّتو 👍👎"),
            ("bot_commands", "text", "🤖・أوامر-البوت", "members", "اكتب /help باش تشوف كل الأوامر"),
        ],
    },
    {
        "key": "cat_chess",
        "name": "♟️ الشطرنج",
        "access": "members",
        "channels": [
            ("puzzle", "text", "🧩・لغز-اليوم", "members_threads", "لغز كل يوم — جاوب بالزر واربح نقاط 🏅"),
            ("leaderboard", "text", "🏅・ترتيب-السيرفر", "members_read", "يتحدّث وحدو: التصنيفات ونقاط الألغاز"),
            ("find_opponent", "text", "⚔️・تحديات", "members", "/challenge ينشئ مباراة Lichess فورًا"),
            ("analysis", "text", "🔍・حلل-مباراتك", "members", "حط رابط مباراتك — كل مباراة تاخذ ثريد"),
            ("brilliant", "text", "✨・نقلات-بريلينت", "members", "شاركنا أحسن نقلاتك"),
            ("learn", "text", "📚・تعلم-الشطرنج", "members", "افتتاحات، نهايات، كتب ونصائح"),
        ],
    },
    {
        "key": "cat_tournaments",
        "name": "🏆 البطولات",
        "access": "members",
        "channels": [
            ("tournament_news", "text", "📋・إعلانات-البطولات", "members_read", "مواعيد وروابط البطولات"),
            ("tournament_register", "text", "📝・التسجيل", "members", "سجّل اسمك وحسابك هنا"),
            ("tournament_results", "text", "📊・النتائج", "members_read", "نتائج البطولات والفائزين"),
            ("hall_of_fame", "text", "👑・قاعة-الأبطال", "members_read", "أبطال الأسبوع والبطولات"),
        ],
    },
    {
        "key": "cat_voice",
        "name": "🔊 الصوتيات",
        "access": "members",
        "channels": [
            ("voice_general", "voice", "🎙️ الدردشة العامة", "members", None),
            ("voice_play", "voice", "🎮 لعب جماعي 1", "members", None),
            ("voice_play2", "voice", "🎮 لعب جماعي 2", "members", None),
            ("voice_watch", "voice", "📺 نتفرجو مباراة", "members", None),
            ("voice_lesson", "voice", "🎓 حصة تعليمية", "members_listen", None),
            ("voice_create", "voice", "➕ أخلق غرفتك", "members", None),
            ("voice_afk", "voice", "💤 AFK", "members_listen", None),
        ],
    },
    {
        "key": "cat_1v1",
        "name": "⚔️ غرف 1vs1",
        "access": "members",
        "channels": [
            ("v1v1_create", "voice", "➕ أخلق غرفة 1vs1", "members", None),
            ("v1v1_1", "voice", "⚔️ 1vs1 • 1", "members", None),
            ("v1v1_2", "voice", "⚔️ 1vs1 • 2", "members", None),
            ("v1v1_3", "voice", "⚔️ 1vs1 • 3", "members", None),
            ("v1v1_4", "voice", "⚔️ 1vs1 • 4", "members", None),
        ],
    },
    {
        "key": "cat_staff",
        "name": "🛡️ الإدارة",
        "access": "staff",
        "channels": [
            ("staff_chat", "text", "🛡️・نقاش-الإدارة", "staff", "خاص بالإدارة والمشرفين"),
            ("logs", "text", "📝・سجل-البوت", "staff", "سجل الأحداث: دخول، تحقق، أخطاء"),
            ("staff_voice", "voice", "🛡️ اجتماع الإدارة", "staff", None),
        ],
    },
]

# حد عدد الأشخاص في الغرف الصوتية (القنوات غير المذكورة = بلا حد)
VOICE_LIMITS = {"v1v1_1": 2, "v1v1_2": 2, "v1v1_3": 2, "v1v1_4": 2}

# غرف "اضغط باش تخلق": key -> (اسم الغرفة الجديدة، حد الأشخاص)
JOIN_TO_CREATE = {
    "voice_create": ("🎙️ غرفة {name}", 0),
    "v1v1_create": ("⚔️ {name} يستنى خصم", 2),
}

# أسماء القنوات الافتراضية اللي ديسكورد يخلقها في السيرفر الجديد (تتحذف غير إذا طلبت)
DEFAULT_DISCORD_NAMES = {
    "general", "عام", "général",
    "text channels", "voice channels", "القنوات النصية", "القنوات الصوتية",
    "salons textuels", "salons vocaux",
}


def level_for_rating(rating: int | None) -> str | None:
    """يرجع key تاع المستوى حسب التصنيف."""
    if rating is None:
        return None
    for key, minimum in LEVELS:
        if rating >= minimum:
            return key
    return "lvl_beginner"
