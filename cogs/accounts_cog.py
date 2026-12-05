# -*- coding: utf-8 -*-
"""
cogs/accounts_cog.py — ربط حسابات Chess.com / Lichess.
  - لوحة "اربط حسابك" (زرّين ← نافذة اسم المستخدم ← كود تحقق في البروفايل)
  - /link /unlink /profile /leaderboard
  - تحديث التصنيفات والمستويات كل 12 ساعة + إعلان كي يطلع عضو لمستوى أعلى
  - رسالة "ترتيب السيرفر" تتحدّث وحدها
"""
import asyncio
import datetime as dt
import logging
import random

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

import storage
import texts
from chess_api import PLATFORM_NAMES, fetch_profile
from cogs.welcome_cog import ROLE_NAMES, get_role, set_level_role
from helpers import get_channel, medal, upsert_message
from server_layout import GOLD, LEVEL_ROLE_KEYS, NEON_CYAN, level_for_rating

log = logging.getLogger("abou.accounts")

PROFILE_URLS = {"chesscom": "https://www.chess.com/member/{u}", "lichess": "https://lichess.org/@/{u}"}
PLATFORM_CHOICES = [
    app_commands.Choice(name="Chess.com", value="chesscom"),
    app_commands.Choice(name="Lichess", value="lichess"),
]


def level_rank(key: str | None) -> int:
    """رقم أكبر = مستوى أعلى."""
    return len(LEVEL_ROLE_KEYS) - LEVEL_ROLE_KEYS.index(key) if key in LEVEL_ROLE_KEYS else 0


# ================== خطوات الربط ==================
async def start_link(interaction: discord.Interaction, platform: str, username: str):
    """الخطوة 1: نتأكدو الحساب كاين، نعطيو كود."""
    await interaction.response.defer(ephemeral=True, thinking=True)
    username = username.strip().lstrip("@")
    try:
        prof = await fetch_profile(platform, username)
    except (aiohttp.ClientError, asyncio.TimeoutError):
        await interaction.followup.send(f"⚠️ {PLATFORM_NAMES[platform]} ما جاوبش درك، جرّب بعد شوية.", ephemeral=True)
        return
    if prof is None:
        await interaction.followup.send(texts.LINK_NOT_FOUND.format(
            username=username, platform=PLATFORM_NAMES[platform]), ephemeral=True)
        return

    uid = str(interaction.user.id)
    real = prof["username"]
    links = storage.load()["links"]
    for other_id, link in links.items():
        if other_id != uid and link["platform"] == platform and link["username"].lower() == real.lower():
            await interaction.followup.send(texts.LINK_TAKEN, ephemeral=True)
            return

    # إذا عندو طلب قديم لنفس الحساب، نعاودو نفس الكود (باش ما يبدّلش البروفايل مرة أخرى)
    old = storage.load()["pending_links"].get(uid)
    if old and old["platform"] == platform and old["username"].lower() == real.lower():
        code = old["code"]
    else:
        code = f"ABOU-{random.randint(1000, 9999)}"

    def _save(data):
        data["pending_links"][uid] = {"platform": platform, "username": real, "code": code}
    storage.mutate(_save)

    e = discord.Embed(title=f"🔗 {real} — {PLATFORM_NAMES[platform]}",
                      description=texts.LINK_INSTRUCTIONS[platform].format(code=code), color=NEON_CYAN)
    await interaction.followup.send(embed=e, view=ConfirmLinkView(), ephemeral=True)


# الأعضاء اللي البوت راهو يتأكدلهم في الخلفية (باش ما نعاودوش نفس الخدمة)
_checking: set[str] = set()
CHECK_EVERY_SEC = 60      # Chess.com: نعاودو نشوفو كل دقيقة
CHECK_MAX_TRIES = 12      # ... حتى 12 دقيقة (توكن الرد يعيش 15 دقيقة)


async def _try_link(guild: discord.Guild, member: discord.Member) -> tuple[str, str]:
    """
    يحاول يربط الحساب مرة وحدة.
    يرجع (الحالة، الرسالة): ok | missing | error | expired
    """
    uid = str(member.id)
    pending = storage.load()["pending_links"].get(uid)
    if not pending:
        return "expired", "⌛ الطلب انتهى. عاود اضغط زر الربط."
    platform, username, code = pending["platform"], pending["username"], pending["code"]
    try:
        prof = await fetch_profile(platform, username)
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return "error", "⚠️ المنصة ما جاوبتش، نعاود نجرّب."
    if prof is None or code.lower() not in prof["text"].lower():
        check = (f"https://api.chess.com/pub/player/{username.lower()}" if platform == "chesscom"
                 else f"https://lichess.org/api/user/{username}")
        return "missing", texts.LINK_CODE_MISSING.format(code=code, check=check)

    rating = prof["rating"]
    level = level_for_rating(rating)

    def _save(data):
        data["pending_links"].pop(uid, None)
        data["links"][uid] = {"platform": platform, "username": prof["username"], "rating": rating,
                              "level": level, "linked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    storage.mutate(_save)

    try:
        linked_role = get_role(guild, "linked")
        if linked_role:
            await member.add_roles(linked_role, reason="ربط حساب")
        await set_level_role(member, level, "ربط حساب")
    except discord.Forbidden:
        log.warning("ما قدرتش نعطي رتب الربط لـ %s", member)

    return "ok", texts.LINK_DONE.format(username=prof["username"], platform=PLATFORM_NAMES[platform],
                                        rating=rating or "بلا تصنيف", level=ROLE_NAMES.get(level, "—"))


async def confirm_link(interaction: discord.Interaction):
    """الخطوة 2: نقلّبو على الكود. إذا Chess.com مازال ما تحدّثش، البوت يعاود وحدو كل دقيقة."""
    uid = str(interaction.user.id)
    if uid in _checking:
        await interaction.response.send_message(texts.LINK_ALREADY_CHECKING, ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    guild, member, bot = interaction.guild, interaction.user, interaction.client

    status, msg = await _try_link(guild, member)
    if status == "ok":
        await interaction.followup.send(msg, ephemeral=True)
        await _announce_link(bot, member)
        return
    pending = storage.load()["pending_links"].get(uid)
    if status == "expired" or not pending or pending["platform"] != "chesscom":
        # Lichess يتحدّث فورًا: ما نستناوش
        await interaction.followup.send(msg, ephemeral=True)
        return

    # Chess.com: نستناو في الخلفية بلاصة ما العضو يضغط 20 مرة
    waiting = await interaction.followup.send(texts.LINK_WAITING.format(code=pending["code"], minutes=CHECK_MAX_TRIES),
                                              ephemeral=True, wait=True)
    _checking.add(uid)
    asyncio.create_task(_background_check(bot, guild, member, waiting))


async def _background_check(bot, guild: discord.Guild, member: discord.Member, waiting: discord.WebhookMessage):
    uid = str(member.id)
    try:
        for attempt in range(1, CHECK_MAX_TRIES + 1):
            await asyncio.sleep(CHECK_EVERY_SEC)
            status, msg = await _try_link(guild, member)
            if status == "ok":
                await _safe_edit(waiting, msg)
                await _announce_link(bot, member)
                return
            if status == "expired":
                await _safe_edit(waiting, msg)
                return
            if attempt % 3 == 0:  # نحدّثو الرسالة كل 3 دقايق باش العضو يعرف بلي راهو يخدم
                pending = storage.load()["pending_links"].get(uid, {})
                await _safe_edit(waiting, texts.LINK_WAITING_PROGRESS.format(
                    code=pending.get("code", "؟"), done=attempt, total=CHECK_MAX_TRIES))
        await _safe_edit(waiting, texts.LINK_GAVE_UP)
    finally:
        _checking.discard(uid)


async def _safe_edit(message: discord.WebhookMessage, content: str):
    try:
        await message.edit(content=content)
    except discord.HTTPException:
        pass  # توكن الرد انتهى ولا الرسالة تحذفت


async def _announce_link(bot, member: discord.Member):
    link = storage.load()["links"].get(str(member.id), {})
    await bot.log_event(
        f"🔗 {member.mention} ربط {PLATFORM_NAMES.get(link.get('platform'), '?')}: "
        f"**{link.get('username')}** ({link.get('rating')})", "link")
    try:  # نحدّثو عدّاد الحسابات المربوطة
        cog = bot.get_cog("VoiceCog")
        if cog:
            asyncio.create_task(cog.update_counters(member.guild))
    except Exception:
        pass


class UsernameModal(discord.ui.Modal):
    def __init__(self, platform: str):
        super().__init__(title=f"اربط حساب {PLATFORM_NAMES[platform]}")
        self.platform = platform
        self.username = discord.ui.TextInput(label="اسم المستخدم", placeholder="مثال: AbouChess",
                                             min_length=2, max_length=30)
        self.add_item(self.username)

    async def on_submit(self, interaction: discord.Interaction):
        await start_link(interaction, self.platform, str(self.username.value))


class ConfirmLinkView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=3600)

    @discord.ui.button(label="أكّد", emoji="✅", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await confirm_link(interaction)


class LinkPanelView(discord.ui.View):
    """لوحة ثابتة في قناة اربط حسابك."""
    def __init__(self):
        super().__init__(timeout=None)

    async def _open(self, interaction: discord.Interaction, platform: str):
        member_role = get_role(interaction.guild, "member")
        if member_role and member_role not in interaction.user.roles:
            await interaction.response.send_message(texts.NEED_VERIFY, ephemeral=True)
            return
        await interaction.response.send_modal(UsernameModal(platform))

    @discord.ui.button(label="Chess.com", emoji="♟️", style=discord.ButtonStyle.success, custom_id="abou:link:chesscom")
    async def chesscom(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._open(interaction, "chesscom")

    @discord.ui.button(label="Lichess", emoji="🐴", style=discord.ButtonStyle.secondary, custom_id="abou:link:lichess")
    async def lichess(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._open(interaction, "lichess")

    @discord.ui.button(label="فك الربط", emoji="🔓", style=discord.ButtonStyle.danger, custom_id="abou:link:unlink")
    async def unlink(self, interaction: discord.Interaction, button: discord.ui.Button):
        await do_unlink(interaction)


async def do_unlink(interaction: discord.Interaction):
    uid = str(interaction.user.id)

    def _remove(data):
        return data["links"].pop(uid, None)
    old = storage.mutate(_remove)
    if not old:
        await interaction.response.send_message(texts.NOT_LINKED, ephemeral=True)
        return
    try:
        role = get_role(interaction.guild, "linked")
        if role:
            await interaction.user.remove_roles(role, reason="فك الربط")
    except discord.Forbidden:
        pass
    await interaction.response.send_message(texts.UNLINK_DONE, ephemeral=True)


# ================== الـ Cog ==================
class AccountsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.refresh_ratings.start()
        self.leaderboard_loop.start()

    def cog_unload(self):
        self.refresh_ratings.cancel()
        self.leaderboard_loop.cancel()

    # ---------- الأوامر ----------
    @app_commands.command(name="link", description="اربط حسابك في chess.com ولا lichess")
    @app_commands.describe(platform="المنصة", username="اسم المستخدم")
    @app_commands.choices(platform=PLATFORM_CHOICES)
    @app_commands.guild_only()
    async def link(self, interaction: discord.Interaction, platform: app_commands.Choice[str], username: str):
        await start_link(interaction, platform.value, username)

    @app_commands.command(name="unlink", description="فك ربط حسابك")
    @app_commands.guild_only()
    async def unlink(self, interaction: discord.Interaction):
        await do_unlink(interaction)

    @app_commands.command(name="profile", description="بطاقة عضو: الحساب، المستوى، نقاط الألغاز")
    @app_commands.describe(member="العضو (فارغ = أنت)")
    @app_commands.guild_only()
    async def profile(self, interaction: discord.Interaction, member: discord.Member | None = None):
        member = member or interaction.user
        data = storage.load()
        link = data["links"].get(str(member.id))
        score = data["scores"].get(str(member.id), {})

        e = discord.Embed(title=f"♟️ {member.display_name}", color=member.colour if member.colour.value else NEON_CYAN)
        e.set_thumbnail(url=member.display_avatar.url)
        if link:
            url = PROFILE_URLS[link["platform"]].format(u=link["username"])
            e.add_field(name="🔗 الحساب", value=f"[{link['username']}]({url}) · {PLATFORM_NAMES[link['platform']]}", inline=False)
            e.add_field(name="📈 التصنيف", value=f"**{link.get('rating') or '—'}**")
            e.add_field(name="🎖️ المستوى", value=ROLE_NAMES.get(link.get("level"), "—"))
        else:
            level = next((ROLE_NAMES[k] for k in LEVEL_ROLE_KEYS
                          if (r := get_role(interaction.guild, k)) and r in member.roles), "—")
            e.add_field(name="🔗 الحساب", value="ما ربطش حسابو", inline=False)
            e.add_field(name="🎖️ المستوى", value=level)
        e.add_field(name="🧩 نقاط الأسبوع", value=str(score.get("week", 0)))
        e.add_field(name="🏅 كل النقاط", value=str(score.get("total", 0)))
        e.add_field(name="✅ ألغاز محلولة", value=str(score.get("solved", 0)))
        if member.joined_at:
            e.set_footer(text=f"عضو من {member.joined_at:%Y-%m-%d}")
        await interaction.response.send_message(embed=e)

    @app_commands.command(name="leaderboard", description="ترتيب السيرفر حسب التصنيف")
    @app_commands.choices(platform=PLATFORM_CHOICES)
    @app_commands.guild_only()
    async def leaderboard(self, interaction: discord.Interaction, platform: app_commands.Choice[str]):
        await interaction.response.send_message(embed=self.rating_embed(interaction.guild, platform.value, 15))

    # ---------- بناء الترتيب ----------
    def rating_embed(self, guild: discord.Guild, platform: str, limit: int = 10) -> discord.Embed:
        links = storage.load()["links"]
        rows = [(uid, l) for uid, l in links.items()
                if l["platform"] == platform and l.get("rating") and guild.get_member(int(uid))]
        rows.sort(key=lambda r: r[1]["rating"], reverse=True)
        icon = "♟️" if platform == "chesscom" else "🐴"
        e = discord.Embed(title=f"{icon} ترتيب {PLATFORM_NAMES[platform]}", color=NEON_CYAN)
        if not rows:
            e.description = f"حتى واحد ما ربط حساب {PLATFORM_NAMES[platform]} مازال. كون الأول! 🔗"
        else:
            e.description = "\n".join(f"{medal(i)} <@{uid}> — **{l['rating']}** · {l['username']}"
                                      for i, (uid, l) in enumerate(rows[:limit]))
        return e

    def puzzle_embed(self, guild: discord.Guild, limit: int = 10) -> discord.Embed:
        scores = storage.load()["scores"]
        rows = [(uid, s) for uid, s in scores.items() if s.get("week", 0) > 0 and guild.get_member(int(uid))]
        rows.sort(key=lambda r: r[1]["week"], reverse=True)
        e = discord.Embed(title="🧩 نقاط الألغاز — هذا الأسبوع", color=GOLD)
        e.description = ("\n".join(f"{medal(i)} <@{uid}> — **{s['week']}** نقطة"
                                   for i, (uid, s) in enumerate(rows[:limit]))
                         or "حتى واحد ما حلّ مازال هذا الأسبوع 🧩")
        e.set_footer(text=f"آخر تحديث: {dt.datetime.now():%Y-%m-%d %H:%M}")
        return e

    async def update_leaderboard_message(self, guild: discord.Guild):
        channel = get_channel(guild, "leaderboard")
        if channel is None:
            return
        embeds = [self.rating_embed(guild, "chesscom"), self.rating_embed(guild, "lichess"), self.puzzle_embed(guild)]
        await upsert_message("leaderboard", channel, embeds=embeds)

    @tasks.loop(minutes=30)
    async def leaderboard_loop(self):
        for guild in self.bot.guilds:
            try:
                await self.update_leaderboard_message(guild)
            except Exception:
                log.exception("تحديث الترتيب فشل")

    @leaderboard_loop.before_loop
    async def _wait1(self):
        await self.bot.wait_until_ready()

    # ---------- تحديث التصنيفات ----------
    @tasks.loop(hours=12)
    async def refresh_ratings(self):
        links = storage.load()["links"]
        for guild in self.bot.guilds:
            achievements = get_channel(guild, "achievements")
            for uid, link in list(links.items()):
                member = guild.get_member(int(uid))
                if member is None:
                    continue
                try:
                    prof = await fetch_profile(link["platform"], link["username"])
                except Exception as e:
                    log.warning("تحديث %s فشل: %s", link["username"], e)
                    await asyncio.sleep(2)
                    continue
                await asyncio.sleep(1.5)  # باش ما نثقلوش على الـ API
                if prof is None or not prof["rating"]:
                    continue
                rating, new_level, old_level = prof["rating"], level_for_rating(prof["rating"]), link.get("level")

                def _save(data, uid=uid, rating=rating, new_level=new_level):
                    if uid in data["links"]:
                        data["links"][uid]["rating"] = rating
                        data["links"][uid]["level"] = new_level
                storage.mutate(_save)

                if new_level != old_level:
                    try:
                        await set_level_role(member, new_level, "تحديث التصنيف")
                    except discord.Forbidden:
                        continue
                    if level_rank(new_level) > level_rank(old_level) and achievements:
                        await achievements.send(texts.LEVEL_UP.format(
                            mention=member.mention, level=ROLE_NAMES[new_level], rating=rating,
                            platform=PLATFORM_NAMES[link["platform"]]))
        log.info("تحديث التصنيفات كمل (%d حساب)", len(links))

    @refresh_ratings.before_loop
    async def _wait2(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(60)  # نخليو البوت يكمّل التشغيل


async def setup(bot: commands.Bot):
    await bot.add_cog(AccountsCog(bot))
