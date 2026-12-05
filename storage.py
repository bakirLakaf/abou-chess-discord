# -*- coding: utf-8 -*-
"""
storage.py — حفظ بيانات البوت في ملف JSON بسيط (data/state.json).
فيه: IDs تاع القنوات والرتب، الحسابات المربوطة، نقاط الألغاز...
ملاحظة: كل عملية قراءة→تعديل→حفظ تكون بلا await في الوسط، باش ما يصراش تضارب.
"""
import json
import os
import threading

from config import DATA_DIR

STATE_FILE = os.path.join(DATA_DIR, "state.json")
_lock = threading.Lock()

_DEFAULT = {
    "roles": {},          # key -> role_id
    "channels": {},       # key -> channel_id
    "categories": {},     # key -> category_id
    "messages": {},       # key -> [channel_id, message_id]
    "last_puzzle_id": None,
    "last_video_id": None,
    # الحسابات المربوطة: user_id -> {platform, username, rating, level}
    "links": {},
    # روابط في انتظار التأكيد: user_id -> {platform, username, code}
    "pending_links": {},
    # اللغز الحالي للمسابقة
    "puzzle": {},         # {id, fen, solution, date, solvers: [ids], attempts: {uid: n}, gave_up: [ids]}
    # النقاط: user_id -> {"week": n, "total": n, "solved": n}
    "scores": {},
    "last_weekly_reset": None,
    # الغرف الصوتية المؤقتة
    "temp_voice": [],
    # التذاكر المفتوحة: user_id -> thread_id
    "tickets": {},
}


def _fresh() -> dict:
    return json.loads(json.dumps(_DEFAULT))


def load() -> dict:
    """يقرأ الحالة من الملف (أو يرجع حالة فارغة إذا الملف ما كانش أو فاسد)."""
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(STATE_FILE):
        return _fresh()
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        # الملف فاسد: نحتفظو بنسخة ونبداو من جديد
        os.replace(STATE_FILE, STATE_FILE + ".broken")
        return _fresh()
    for key, value in _DEFAULT.items():
        data.setdefault(key, json.loads(json.dumps(value)))
    return data


def save(data: dict) -> None:
    """يكتب الحالة بطريقة آمنة (ملف مؤقت ثم استبدال)."""
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with _lock:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, STATE_FILE)


def get_id(section: str, key: str) -> int | None:
    return load().get(section, {}).get(key)


def set_value(key: str, value) -> None:
    data = load()
    data[key] = value
    save(data)


def mutate(fn):
    """يقرا الحالة، يطبّق fn(data) عليها، يحفظ، ويرجع نتيجة fn."""
    data = load()
    result = fn(data)
    save(data)
    return result
