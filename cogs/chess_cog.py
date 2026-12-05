# -*- coding: utf-8 -*-
"""
cogs/chess_cog.py — الشطرنج:
  🧩 مسابقة لغز اليوم (زر جاوب ← نقاط ← بطل الأسبوع)
  ⚔️ /challenge  : مباراة Lichess حقيقية فورًا
  🏆 /tournament : إعلان/إنشاء بطولة Arena (إدارة)
  📊 /rating /top /puzzle
"""
import datetime as dt
import logging
import re
import time
from zoneinfo import ZoneInfo

import aiohttp
import chess
import discord
from discord import app_commands
from discord.ext import commands, tasks

import config
import storage
import texts
from chess_api import Puzzle, create_arena, create_open_challenge, fetch_daily_puzzle, fetch_ratings
from cogs.welcome_cog import get_role
from helpers import get_channel, medal
from server_layout import GOLD, NEON_CYAN, NEON_GREEN, NEON_MAGENTA

log = logging.getLogger("abou.chess")

try:
    TZ = ZoneInfo(config.TIMEZONE)
except Exception:  # tzdata ناقص أو اسم غلط
    log.warning("المنطقة الزمنية %s غير معروفة، استعملنا UTC+1", config.TIMEZONE)
    TZ = dt.timezone(dt.timedelta(hours=1))

PUZZLE_TIME = dt.time(hour=config.DAILY_PUZZLE_HOUR, minute=config.DAILY_PUZZLE_MINUTE, tzinfo=TZ)
WEEKLY_TIME = dt.time(hour=config.WEEKLY_RESET_HOUR, minute=0, tzinfo=TZ)
POINTS = [5, 3, 2]   # الأول، الثاني، الثالث — والباقي 1
MAX_TRIES = 3

TIME_CONTROLS = {
    "1+0": (60, 0, "بولِت 1+0"),
    "3+0": (180, 0, "بليتز 3+0"),
    "3+2": (180, 2, "بليتز 3+2"),
    "5+0": (300, 0, "بليتز 5+0"),
    "10+0": (600, 0, "رابيد 10+0"),
    "15+10": (900, 10, "رابيد 15+10"),
}
TC_CHOICES = [app_commands.Choice(name=v[2], value=k) for k, v in TIME_CONTROLS.items()]


def today_str() -> str:
    return dt.datetime.now(TZ).strftime("%Y-%m-%d")


# ================== فحص الجواب ==================
def parse_answer(fen: str, text: str) -> chess.Move | None:
    """يحوّل جواب العضو لنقلة (يقبل Nf3 / nf3 / g1f3 / O-O / 0-0)."""
    board = chess.Board(fen)
    cleaned = re.sub(r"[+#!?\s]", "", text.strip()).replace("0-0-0", "O-O-O").replace("0-0", "O-O")
    if not cleaned:
        return None
    for candidate in (cleaned, cleaned[:1].upper() + cleaned[1:]):
        try:
            return board.parse_san(candidate)
        except ValueError:
            pass
    try:
        return board.parse_uci(cleaned.lower())
    except ValueError:
        return None


def is_correct(fen: str, solution_uci: str, move: chess.Move) -> bool:
    """صحيح إذا هي نقلة الحل، ولا إذا كانت كش مات (حتى ولو ماشي نفس النقلة)."""
    if move == chess.Move.from_uci(solution_uci):
        return True
    board = chess.Board(fen)
    board.push(move)
    return board.is_checkmate()


def puzzle_embed(p: Puzzle, date: str | None = None) -> discord.Embed:
    side = "⚪ الأبيض يلعب" if p.white_to_move else "⚫ الأسود يلعب"
    e = discord.Embed(title=texts.PUZZLE_TITLE.format(date=date or today_str()), url=p.url, color=NEON_GREEN)
    e.description = texts.PUZZLE_DESC.format(side=side)
    e.add_field(name="📈 التصنيف", value=str(p.rating))
    e.add_field(name="🏷️ الموضوع", value=p.themes_ar)
    e.set_image(url=p.image_url)
    e.set_footer(text="المصدر: Lichess Daily Puzzle")
    return e


# ================== أزرار اللغز ==================
class AnswerModal(discord.ui.Modal, title="🎯 جاوب على لغز اليوم"):
    answer = discord.ui.TextInput(label=texts.PUZZLE_ANSWER_LABEL, placeholder=texts.PUZZLE_ANSWER_PLACEHOLDER,
                                  min_length=2, max_length=10)

    async def on_submit(self, interaction: discord.Interaction):
        uid = str(interaction.user.id)
        text = str(self.answer.value)
        result: dict = {}

        def _check(data):
            pz = data["puzzle"]
            if not pz:
                result["msg"] = texts.PUZZLE_OLD
                return
            if uid in pz["solvers"]:
                result["msg"] = texts.PUZZLE_ALREADY
                return
            tries = pz["attempts"].get(uid, 0)
            if uid in pz["gave_up"] or tries >= MAX_TRIES:
                result["msg"] = texts.PUZZLE_NO_TRIES
                return
            move = parse_answer(pz["fen"], text)
            if move is None:
                result["msg"] = texts.PUZZLE_INVALID.format(move=text)
                return  # النقلة غير القانونية ما تتحسبش محاولة
            if is_correct(pz["fen"], pz["solution"][0], move):
                rank = len(pz["solvers"])
                points = POINTS[rank] if rank < len(POINTS) else 1
                pz["solvers"].append(uid)
                sc = data["scores"].setdefault(uid, {"week": 0, "total": 0, "solved": 0})
                sc["week"] += points
                sc["total"] += points
                sc["solved"] += 1
                result.update(msg=texts.PUZZLE_CORRECT.format(
                    move=chess.Board(pz["fen"]).san(move), points=points, week=sc["week"]),
                    rank=rank, count=len(pz["solvers"]), thread=pz.get("thread_id"))
                return
            pz["attempts"][uid] = tries + 1
            left = MAX_TRIES - tries - 1
            result["msg"] = (texts.PUZZLE_WRONG.format(left=left) if left > 0
                             else texts.PUZZLE_WRONG_LAST.format(solution=" ".join(pz["solution_san"])))

        storage.mutate(_check)
        await interaction.response.send_message(result["msg"], ephemeral=True)

        # إعلان أول 3 في الثريد
        if result.get("rank") is not None and result["rank"] < 3 and result.get("thread"):
            thread = interaction.guild.get_thread(result["thread"])
            if thread:
                try:
                    await thread.send(texts.PUZZLE_FIRST_SOLVER.format(
                        medal=medal(result["rank"]), mention=interaction.user.mention, count=result["count"]),
                        allowed_mentions=discord.AllowedMentions.none())
                except discord.HTTPException:
                    pass


class PuzzleView(discord.ui.View):
    def __init__(self, url: str | None = None):
        super().__init__(timeout=None)
        if url:
            self.add_item(discord.ui.Button(label="Lichess", emoji="🔗", url=url))

    def _is_current(self, interaction: discord.Interaction) -> bool:
        ref = storage.load()["puzzle"].get("message")
        return bool(ref) and ref[1] == interaction.message.id

    @discord.ui.button(label="جاوب", emoji="🎯", style=discord.ButtonStyle.success, custom_id="abou:puzzle:answer")
    async def answer(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._is_current(interaction):
            await interaction.response.send_message(texts.PUZZLE_OLD, ephemeral=True)
            return
        await interaction.response.send_modal(AnswerModal())

    @discord.ui.button(label="شوف الحل", emoji="👀", style=discord.ButtonStyle.secondary, custom_id="abou:puzzle:reveal")
    async def reveal(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._is_current(interaction):
            await interaction.response.send_message(texts.PUZZLE_OLD, ephemeral=True)
            return
        uid = str(interaction.user.id)

        def _give_up(data):
            pz = data["puzzle"]
            if uid not in pz["solvers"] and uid not in pz["gave_up"]:
                pz["gave_up"].append(uid)
            return " ".join(pz["solution_san"])
        solution = storage.mutate(_give_up)
        await interaction.response.send_message(texts.PUZZLE_GAVE_UP.format(solution=solution), ephemeral=True)


# ================== الـ Cog ==================
class ChessCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._challenge_cooldown: dict[int, float] = {}
        self.daily_puzzle.start()
        self.weekly_check.start()

    def cog_unload(self):
        self.daily_puzzle.cancel()
        self.weekly_check.cancel()

    # ---------- /rating ----------
    @app_commands.command(name="rating", description="شوف تصنيف لاعب في chess.com أو lichess")
    @app_commands.describe(platform="المنصة", username="اسم المستخدم")
    @app_commands.choices(platform=[
        app_commands.Choice(name="Chess.com", value="chesscom"),
        app_commands.Choice(name="Lichess", value="lichess"),
    ])
    async def rating(self, interaction: discord.Interaction, platform: app_commands.Choice[str], username: str):
        await interaction.response.defer(thinking=True)
        try:
            data = await fetch_ratings(platform.value, username)
        except (aiohttp.ClientError, TimeoutError) as e:
            log.warning("rating فشل: %s", e)
            await interaction.followup.send(f"⚠️ {platform.name} ما جاوبش درك، جرّب بعد شوية.")
            return
        if data is None:
            await interaction.followup.send(f"❌ ما لقيتش اللاعب **{username}** في {platform.name}.")
            return
        profile = data.pop("profile")
        e = discord.Embed(title=f"♟️ {username} — {platform.name}", url=profile, color=NEON_CYAN)
        shown = 0
        for name, value in data.items():
            if value:
                e.add_field(name=name, value=f"**{value}**")
                shown += 1
        if not shown:
            e.description = "ما عندوش تصنيف مازال (ما لعبش مباريات مصنّفة)."
        await interaction.followup.send(embed=e)

    # ---------- /puzzle ----------
    @app_commands.command(name="puzzle", description="لغز اليوم")
    async def puzzle(self, interaction: discord.Interaction):
        pz = storage.load()["puzzle"]
        if pz.get("message") and interaction.guild:
            ch_id, msg_id = pz["message"]
            link = f"https://discord.com/channels/{interaction.guild.id}/{ch_id}/{msg_id}"
            await interaction.response.send_message(
                f"🧩 لغز اليوم ({pz.get('date')}) هنا — جاوب بالزر واربح نقاط: {link}", ephemeral=True)
            return
        await interaction.response.defer(thinking=True, ephemeral=True)
        try:
            p = await fetch_daily_puzzle()
        except Exception as e:
            log.warning("puzzle فشل: %s", e)
            await interaction.followup.send("⚠️ ما قدرتش نجيب اللغز درك، جرّب بعد شوية.", ephemeral=True)
            return
        await interaction.followup.send(embed=puzzle_embed(p), ephemeral=True)

    # ---------- /top ----------
    @app_commands.command(name="top", description="ترتيب نقاط الألغاز")
    @app_commands.choices(period=[
        app_commands.Choice(name="هذا الأسبوع", value="week"),
        app_commands.Choice(name="كل الوقت", value="total"),
    ])
    @app_commands.guild_only()
    async def top(self, interaction: discord.Interaction, period: app_commands.Choice[str] | None = None):
        key = period.value if period else "week"
        scores = storage.load()["scores"]
        rows = [(uid, s) for uid, s in scores.items() if s.get(key, 0) > 0]
        rows.sort(key=lambda r: r[1][key], reverse=True)
        title = "🧩 نقاط الألغاز — " + ("هذا الأسبوع" if key == "week" else "كل الوقت")
        e = discord.Embed(title=title, color=GOLD)
        e.description = ("\n".join(f"{medal(i)} <@{uid}> — **{s[key]}** نقطة · ✅ {s.get('solved', 0)}"
                                   for i, (uid, s) in enumerate(rows[:15]))
                         or "حتى واحد ما حلّ مازال 🧩")
        await interaction.response.send_message(embed=e)

    # ---------- /post_puzzle (إدارة) ----------
    @app_commands.command(name="post_puzzle", description="(إدارة) انشر لغز اليوم في قناة الألغاز درك")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def post_puzzle(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        ok, msg = await self._post_daily(interaction.guild, force=True)
        await interaction.followup.send(msg, ephemeral=True)

    # ---------- النشر التلقائي ----------
    @tasks.loop(time=PUZZLE_TIME)
    async def daily_puzzle(self):
        for guild in self.bot.guilds:
            ok, msg = await self._post_daily(guild)
            log.info("لغز اليوم (%s): %s", guild.name, msg)

    @daily_puzzle.before_loop
    async def _wait_ready(self):
        await self.bot.wait_until_ready()

    async def _post_daily(self, guild: discord.Guild, force: bool = False) -> tuple[bool, str]:
        channel = get_channel(guild, "puzzle")
        if channel is None:
            return False, "⚠️ قناة الألغاز ما راهيش موجودة — شغّل /setup."
        try:
            p = await fetch_daily_puzzle()
        except Exception as e:
            log.warning("جلب اللغز فشل: %s", e)
            await self.bot.log_event(f"⚠️ لغز اليوم ما تنشرش: {e}", "error")
            return False, "⚠️ Lichess ما جاوبش، جرّب بعد شوية."

        old = storage.load()["puzzle"]
        if not force and old.get("id") == p.id:
            return False, "اللغز هذا تنشر من قبل."

        # حل لغز البارح في الثريد تاعو
        if old.get("thread_id") and old.get("id") != p.id:
            thread = guild.get_thread(old["thread_id"])
            if thread:
                try:
                    await thread.send(texts.PUZZLE_YESTERDAY.format(
                        solution=" ".join(old.get("solution_san", [])), count=len(old.get("solvers", []))))
                except discord.HTTPException:
                    pass

        date = today_str()
        ping = get_role(guild, "ping_puzzle")
        msg = await channel.send(content=ping.mention if ping else None, embed=puzzle_embed(p, date),
                                 view=PuzzleView(p.url), allowed_mentions=discord.AllowedMentions(roles=True))
        thread_id = None
        try:
            thread = await msg.create_thread(name=texts.PUZZLE_THREAD.format(date=date[5:]),
                                             auto_archive_duration=1440)
            await thread.send(texts.PUZZLE_THREAD_HINT)
            thread_id = thread.id
        except discord.HTTPException as e:
            log.warning("ما قدرتش نخلق ثريد: %s", e)

        same = old.get("id") == p.id  # إعادة نشر نفس اللغز: نحتفظو بالنقاط

        def _save(data):
            data["last_puzzle_id"] = p.id
            data["puzzle"] = {
                "id": p.id, "fen": p.fen, "solution": p.solution_uci, "solution_san": p.solution_san,
                "date": date, "message": [channel.id, msg.id], "thread_id": thread_id,
                "solvers": old.get("solvers", []) if same else [],
                "attempts": old.get("attempts", {}) if same else {},
                "gave_up": old.get("gave_up", []) if same else [],
            }
        storage.mutate(_save)
        await self.bot.notify("puzzle", f"🧩 تنشر لغز {date} (تصنيف {p.rating}) — لغز البارح حلّوه {len(old.get('solvers', []))} أعضاء")
        return True, f"✅ تنشر اللغز في #{channel.name}"

    # ---------- بطل الأسبوع ----------
    @tasks.loop(time=WEEKLY_TIME)
    async def weekly_check(self):
        now = dt.datetime.now(TZ)
        if now.weekday() != config.WEEKLY_RESET_DAY:
            return
        if storage.load().get("last_weekly_reset") == now.strftime("%Y-%m-%d"):
            return
        for guild in self.bot.guilds:
            await self.announce_weekly(guild)

    @weekly_check.before_loop
    async def _wait_ready2(self):
        await self.bot.wait_until_ready()

    async def announce_weekly(self, guild: discord.Guild) -> str:
        scores = storage.load()["scores"]
        rows = [(uid, s["week"]) for uid, s in scores.items()
                if s.get("week", 0) > 0 and guild.get_member(int(uid))]
        rows.sort(key=lambda r: r[1], reverse=True)

        e = discord.Embed(title=texts.WEEKLY_TITLE, color=GOLD)
        if rows:
            e.description = "\n".join(f"{medal(i)} <@{uid}> — **{pts}** نقطة" for i, (uid, pts) in enumerate(rows[:3]))
            winner = guild.get_member(int(rows[0][0]))
            e.set_thumbnail(url=winner.display_avatar.url)
            champion = get_role(guild, "champion")
            if champion:
                try:
                    for m in list(champion.members):
                        if m != winner:
                            await m.remove_roles(champion, reason="بطل أسبوع جديد")
                    await winner.add_roles(champion, reason="بطل الأسبوع")
                except discord.Forbidden:
                    pass
            e.set_footer(text="النقاط رجعت صفر — الأسبوع الجديد بدا! 🧩")
        else:
            e.description = texts.WEEKLY_EMPTY

        for key in ("hall_of_fame", "announcements"):
            ch = get_channel(guild, key)
            if ch:
                try:
                    await ch.send(embed=e)
                except discord.HTTPException:
                    pass

        def _reset(data):
            for s in data["scores"].values():
                s["week"] = 0
            data["last_weekly_reset"] = dt.datetime.now(TZ).strftime("%Y-%m-%d")
        storage.mutate(_reset)
        winner_text = f"<@{rows[0][0]}> ({rows[0][1]} نقطة)" if rows else "حتى واحد"
        await self.bot.notify("puzzle", f"🏆 بطل الأسبوع: {winner_text}")
        return "✅ تعلن بطل الأسبوع ورجعت النقاط صفر."

    @app_commands.command(name="weekly_winner", description="(إدارة) أعلن بطل الأسبوع درك وصفّر النقاط")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def weekly_winner(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.followup.send(await self.announce_weekly(interaction.guild), ephemeral=True)

    # ---------- /challenge ----------
    @app_commands.command(name="challenge", description="⚔️ أنشئ مباراة Lichess فورية (مفتوحة ولا ضد عضو)")
    @app_commands.describe(time_control="نظام الوقت", opponent="الخصم (فارغ = تحدي مفتوح للجميع)")
    @app_commands.choices(time_control=TC_CHOICES)
    @app_commands.guild_only()
    async def challenge(self, interaction: discord.Interaction, time_control: app_commands.Choice[str],
                        opponent: discord.Member | None = None):
        now = time.monotonic()
        last = self._challenge_cooldown.get(interaction.user.id, 0)
        if now - last < 60:
            await interaction.response.send_message(
                texts.CHALLENGE_COOLDOWN.format(sec=int(60 - (now - last))), ephemeral=True)
            return
        if opponent and (opponent.bot or opponent == interaction.user):
            await interaction.response.send_message("😅 اختار خصم حقيقي.", ephemeral=True)
            return
        await interaction.response.defer(thinking=True)
        limit, inc, label = TIME_CONTROLS[time_control.value]
        try:
            game = await create_open_challenge(limit, inc, name=f"ABOU CHESS • {interaction.user.display_name}"[:30])
        except Exception as e:
            log.warning("challenge فشل: %s", e)
            await interaction.followup.send("⚠️ Lichess ما جاوبش، جرّب بعد دقيقة.")
            return
        self._challenge_cooldown[interaction.user.id] = now

        author = interaction.user.mention
        e = discord.Embed(title=texts.CHALLENGE_TITLE.format(tc=label), color=NEON_MAGENTA,
                          description=(texts.CHALLENGE_VS.format(author=author, opponent=opponent.mention)
                                       if opponent else texts.CHALLENGE_OPEN.format(author=author))
                          + "\n\n" + texts.CHALLENGE_VOICE)
        e.set_footer(text=texts.CHALLENGE_FOOTER)
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="العب بالأبيض", emoji="⚪", url=game["white"]))
        view.add_item(discord.ui.Button(label="العب بالأسود", emoji="⚫", url=game["black"]))
        if game["url"]:
            view.add_item(discord.ui.Button(label="تفرّج", emoji="👀", url=game["url"]))

        if opponent:
            content, mentions = opponent.mention, discord.AllowedMentions(users=True)
        else:
            ping = get_role(interaction.guild, "ping_challenges")
            content, mentions = (ping.mention if ping else None), discord.AllowedMentions(roles=True)
        await interaction.followup.send(content=content, embed=e, view=view, allowed_mentions=mentions)

    # ---------- /tournament (إدارة) ----------
    @app_commands.command(name="tournament", description="(إدارة) أنشئ بطولة Arena في Lichess وأعلن عليها")
    @app_commands.describe(time_control="نظام الوقت", duration="مدة البطولة بالدقايق",
                           start_in="تبدا بعد كم دقيقة", title="اسم البطولة")
    @app_commands.choices(time_control=TC_CHOICES)
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def tournament(self, interaction: discord.Interaction, time_control: app_commands.Choice[str],
                         duration: app_commands.Range[int, 20, 360] = 60,
                         start_in: app_commands.Range[int, 1, 1440] = 30,
                         title: str = "ABOU CHESS"):
        if not config.LICHESS_TOKEN:
            await interaction.response.send_message(
                "⚠️ لازم توكن Lichess. أخلقو من هنا (علّم **tournament:write**):\n"
                "https://lichess.org/account/oauth/token/create?scopes[]=tournament:write&description=ABOU+CHESS+Bot\n"
                "وحطّو في `.env` → `LICHESS_TOKEN=...` وعاود شغّل البوت.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        limit, inc, label = TIME_CONTROLS[time_control.value]
        try:
            url = await create_arena(config.LICHESS_TOKEN, title, limit / 60, inc, duration, start_in,
                                     description="بطولة سيرفر ABOU CHESS على Discord ♟️")
        except Exception as e:
            log.warning("tournament فشل: %s", e)
            await interaction.followup.send(f"⚠️ Lichess رفض: {e}", ephemeral=True)
            return

        start = int(time.time()) + start_in * 60
        e = discord.Embed(title=f"🏆 بطولة {title} — {label}", url=url, color=GOLD)
        e.description = (f"🕒 تبدا: <t:{start}:F> (<t:{start}:R>)\n⏱️ المدة: **{duration}** دقيقة\n"
                         f"🎯 النظام: **Arena** — كل ما تربح تلعب مباراة جديدة!\n\n🔗 **سجّل هنا:** {url}")
        e.set_footer(text="لازم حساب Lichess باش تشارك")
        channel = get_channel(interaction.guild, "tournament_news")
        ping = get_role(interaction.guild, "ping_tournaments")
        if channel:
            await channel.send(content=ping.mention if ping else None, embed=e,
                               allowed_mentions=discord.AllowedMentions(roles=True))
        await interaction.followup.send(f"✅ البطولة تخلقت: {url}", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(ChessCog(bot))
