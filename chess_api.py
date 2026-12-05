# -*- coding: utf-8 -*-
"""
chess_api.py — جلب البيانات من Lichess و Chess.com (APIs مجانية وعمومية، بلا مفاتيح).
"""
import logging
from dataclasses import dataclass, field
from urllib.parse import quote

import aiohttp
import chess

from config import USER_AGENT

log = logging.getLogger("abou.chess_api")
TIMEOUT = aiohttp.ClientTimeout(total=15)
HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json"}

# ترجمة أشهر مواضيع الألغاز
THEMES_AR = {
    "mateIn1": "مات في نقلة", "mateIn2": "مات في نقلتين", "mateIn3": "مات في 3 نقلات",
    "mateIn4": "مات في 4 نقلات", "mateIn5": "مات طويل", "mate": "كش مات",
    "fork": "شوكة", "pin": "تثبيت", "skewer": "سيخ", "sacrifice": "تضحية",
    "discoveredAttack": "هجوم مكشوف", "doubleCheck": "كش مزدوج", "deflection": "تحويل",
    "attraction": "جذب", "decoy": "إغراء", "hangingPiece": "قطعة سايبة",
    "trappedPiece": "قطعة محاصرة", "backRankMate": "مات الصف الأخير", "smotheredMate": "مات خنق",
    "promotion": "ترقية", "zugzwang": "تسوغسفانغ", "quietMove": "نقلة هادئة",
    "defensiveMove": "نقلة دفاعية", "kingsideAttack": "هجوم على جهة الملك",
    "opening": "افتتاح", "middlegame": "وسط اللعبة", "endgame": "نهاية",
    "crushing": "تفوق حاسم", "advantage": "أفضلية", "equality": "تعادل",
    "short": "قصير", "long": "طويل", "veryLong": "طويل بزاف", "oneMove": "نقلة وحدة",
}


@dataclass
class Puzzle:
    id: str
    rating: int
    fen: str
    white_to_move: bool
    solution_san: list[str]
    solution_uci: list[str] = field(default_factory=list)
    themes: list[str] = field(default_factory=list)
    last_move: str = ""

    @property
    def url(self) -> str:
        return f"https://lichess.org/training/{self.id}"

    @property
    def image_url(self) -> str:
        color = "white" if self.white_to_move else "black"
        url = f"https://lichess1.org/export/fen.gif?fen={quote(self.fen)}&color={color}"
        if self.last_move:
            url += f"&lastMove={self.last_move}"
        return url

    @property
    def themes_ar(self) -> str:
        names = [THEMES_AR[t] for t in self.themes if t in THEMES_AR]
        return " · ".join(names[:5]) or "—"


def parse_lichess_puzzle(data: dict) -> Puzzle:
    """يحوّل JSON تاع Lichess لـ Puzzle (يحسب الوضعية من الـ PGN)."""
    game, puzzle = data["game"], data["puzzle"]
    moves = game["pgn"].split()
    solution = puzzle["solution"]
    initial_ply = puzzle.get("initialPly", len(moves) - 1)

    # الوضعية = بعد نقلات الـ PGN. نجربو عدة احتمالات ونختارو اللي فيها أول نقلة حل قانونية
    board = None
    for count in (len(moves), initial_ply + 1, initial_ply):
        candidate = chess.Board()
        try:
            for san in moves[:count]:
                candidate.push_san(san)
        except ValueError:
            continue
        if chess.Move.from_uci(solution[0]) in candidate.legal_moves:
            board = candidate
            break
    if board is None:
        raise ValueError("ما قدرتش نحسب وضعية اللغز")

    last_move = board.peek().uci() if board.move_stack else ""
    sol_board = board.copy()
    sans = []
    for uci in solution:
        move = chess.Move.from_uci(uci)
        sans.append(sol_board.san(move))
        sol_board.push(move)

    return Puzzle(
        id=puzzle["id"], rating=int(puzzle.get("rating", 0)), fen=board.fen(),
        white_to_move=board.turn == chess.WHITE, solution_san=sans, solution_uci=list(solution),
        themes=puzzle.get("themes", []), last_move=last_move,
    )


async def fetch_daily_puzzle() -> Puzzle:
    async with aiohttp.ClientSession(timeout=TIMEOUT, headers=HEADERS) as session:
        async with session.get("https://lichess.org/api/puzzle/daily") as resp:
            resp.raise_for_status()
            data = await resp.json(content_type=None)
    return parse_lichess_puzzle(data)


PLATFORM_NAMES = {"chesscom": "Chess.com", "lichess": "Lichess"}


async def fetch_profile(platform: str, username: str) -> dict | None:
    """
    يرجع {username, text, rating} للتحقق من الكود وتحديد المستوى.
    text = النص اللي نقلّبو فيه على الكود (Location / Bio).
    rating = التصنيف الرئيسي: رابيد، وإلا بليتز، وإلا بولِت.
    """
    username = username.strip()
    async with aiohttp.ClientSession(timeout=TIMEOUT, headers=HEADERS) as session:
        if platform == "chesscom":
            base = f"https://api.chess.com/pub/player/{quote(username.lower())}"
            async with session.get(base) as resp:
                if resp.status in (404, 410):
                    return None
                resp.raise_for_status()
                prof = await resp.json(content_type=None)
            async with session.get(base + "/stats") as resp:
                stats = await resp.json(content_type=None) if resp.status == 200 else {}
            rating = None
            for key in ("chess_rapid", "chess_blitz", "chess_bullet"):
                rating = stats.get(key, {}).get("last", {}).get("rating")
                if rating:
                    break
            real_name = prof.get("url", "").rstrip("/").split("/")[-1] or username
            text = " ".join(str(prof.get(k, "")) for k in ("location", "name", "status"))
            return {"username": real_name, "text": text, "rating": rating}

        async with session.get(f"https://lichess.org/api/user/{quote(username)}") as resp:
            if resp.status == 404:
                return None
            resp.raise_for_status()
            d = await resp.json(content_type=None)
        if d.get("disabled") or d.get("closed"):
            return None
        profile = d.get("profile", {}) or {}
        text = " ".join(str(profile.get(k, "")) for k in ("bio", "location", "realName", "firstName", "lastName"))
        rating = None
        for key in ("rapid", "blitz", "bullet", "classical"):
            p = d.get("perfs", {}).get(key)
            if p and p.get("games", 0) > 0 and not p.get("prov"):
                rating = p.get("rating")
                break
        if rating is None:  # كامل مؤقتين (provisional)؟ ناخذو الرابيد كيما راهو
            p = d.get("perfs", {}).get("rapid") or d.get("perfs", {}).get("blitz") or {}
            rating = p.get("rating") if p.get("games", 0) > 0 else None
        return {"username": d.get("username", username), "text": text, "rating": rating}


async def create_open_challenge(limit_sec: int, increment: int, name: str = "ABOU CHESS") -> dict:
    """ينشئ مباراة مفتوحة في Lichess (بلا حساب). يرجع {url, white, black}."""
    form = {"clock.limit": str(limit_sec), "clock.increment": str(increment), "name": name}
    async with aiohttp.ClientSession(timeout=TIMEOUT, headers=HEADERS) as session:
        async with session.post("https://lichess.org/api/challenge/open", data=form) as resp:
            resp.raise_for_status()
            d = await resp.json(content_type=None)
    d = d.get("challenge", d) if "urlWhite" not in d else d
    url = d.get("url") or ""
    return {"url": url, "white": d.get("urlWhite") or url, "black": d.get("urlBlack") or url}


async def create_arena(token: str, name: str, clock_min: float, increment: int,
                       duration_min: int, wait_min: int, description: str = "") -> str:
    """ينشئ بطولة Arena في Lichess (يحتاج توكن). يرجع رابط البطولة."""
    form = {
        "name": name[:30], "clockTime": str(clock_min), "clockIncrement": str(increment),
        "minutes": str(duration_min), "waitMinutes": str(wait_min), "rated": "true",
        "description": description[:400],
    }
    headers = {**HEADERS, "Authorization": f"Bearer {token}"}
    async with aiohttp.ClientSession(timeout=TIMEOUT, headers=headers) as session:
        async with session.post("https://lichess.org/api/tournament", data=form) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"Lichess {resp.status}: {(await resp.text())[:200]}")
            d = await resp.json(content_type=None)
    return f"https://lichess.org/tournament/{d['id']}"


async def fetch_ratings(platform: str, username: str) -> dict | None:
    """يرجع dict فيه التصنيفات، أو None إذا اللاعب ما كانش."""
    username = username.strip()
    async with aiohttp.ClientSession(timeout=TIMEOUT, headers=HEADERS) as session:
        if platform == "chesscom":
            url = f"https://api.chess.com/pub/player/{quote(username.lower())}/stats"
            async with session.get(url) as resp:
                if resp.status == 404:
                    return None
                resp.raise_for_status()
                d = await resp.json(content_type=None)

            def last(key):
                return d.get(key, {}).get("last", {}).get("rating")

            return {
                "profile": f"https://www.chess.com/member/{username}",
                "رابيد": last("chess_rapid"), "بليتز": last("chess_blitz"),
                "بولِت": last("chess_bullet"), "يومي": last("chess_daily"),
                "ألغاز (أعلى)": d.get("tactics", {}).get("highest", {}).get("rating"),
            }

        url = f"https://lichess.org/api/user/{quote(username)}"
        async with session.get(url) as resp:
            if resp.status == 404:
                return None
            resp.raise_for_status()
            d = await resp.json(content_type=None)
        if d.get("disabled") or d.get("closed"):
            return None
        perfs = d.get("perfs", {})

        def rating(key):
            p = perfs.get(key)
            return p.get("rating") if p and p.get("games", 1) > 0 else None

        return {
            "profile": f"https://lichess.org/@/{d.get('username', username)}",
            "رابيد": rating("rapid"), "بليتز": rating("blitz"), "بولِت": rating("bullet"),
            "كلاسيك": rating("classical"), "ألغاز": rating("puzzle"),
        }
