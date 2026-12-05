# -*- coding: utf-8 -*-
"""
cogs/telegram_cog.py — بوت Telegram للتحكم في السيرفر واستقبال الإشعارات.

  🔔 الإشعارات: دخول/خروج، تحقق، ربط حساب، تذاكر، AutoMod، أخطاء... (تقدر تطفي أي نوع)
  📊 الإحصائيات · 🧩 نشر اللغز · 🏆 بطل الأسبوع · 🏅 الترتيب · 📩 التذاكر
  📣 إعلان (نص ولا صورة) ينزل في قناة الإعلانات أو الدردشة العامة
  ↩️ رسائل التذاكر توصلك هنا، وكي ترد عليها الرد يروح للعضو في ديسكورد

بلا مكتبات زيادة: نستعملو Telegram Bot API مباشرة بـ aiohttp (long polling).
الأمان: غير الـ IDs اللي في TELEGRAM_ADMIN_IDS يقدرو يتحكمو.
"""
import asyncio
import datetime as dt
import html
import io
import logging
import re
import time

import aiohttp
import discord
from discord.ext import commands

import config
import storage
from helpers import get_channel, medal

log = logging.getLogger("abou.telegram")
API = "https://api.telegram.org/bot{token}/{method}"
FILE_API = "https://api.telegram.org/file/bot{token}/{path}"

# أنواع الإشعارات (تقدر تشعل/تطفي كل نوع من القائمة)
KINDS = {
    "join": "📥 دخول أعضاء",
    "leave": "📤 خروج أعضاء",
    "verify": "✅ التحقق",
    "link": "🔗 ربط الحسابات",
    "ticket": "📩 التذاكر",
    "automod": "🛡️ AutoMod",
    "puzzle": "🧩 اللغز والمسابقة",
    "video": "🎥 فيديوهات يوتيوب",
    "error": "⚠️ الأخطاء",
    "system": "⚙️ النظام",
}


def btn(text: str, data: str) -> dict:
    return {"text": text, "callback_data": data}


MENU = {"inline_keyboard": [
    [btn("📊 الإحصائيات", "m:stats"), btn("🔔 الإشعارات", "m:notify")],
    [btn("🧩 انشر اللغز درك", "m:puzzle"), btn("🏆 بطل الأسبوع", "m:weekly")],
    [btn("📣 إعلان", "m:announce"), btn("💬 رسالة للعامة", "m:general")],
    [btn("🏅 الترتيب", "m:top"), btn("📩 التذاكر", "m:tickets")],
    [btn("🔄 حدّث العدّادات والترتيب", "m:refresh")],
]}


class TelegramErrorHandler(logging.Handler):
    """يبعث الأخطاء (ERROR) لـ Telegram — مرة كل دقيقة على الأكثر."""

    def __init__(self, cog: "TelegramCog"):
        super().__init__(level=logging.ERROR)
        self.cog = cog
        self._last = 0.0

    def emit(self, record: logging.LogRecord):
        if record.name.startswith("abou.telegram") or time.time() - self._last < 60:
            return
        self._last = time.time()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        msg = record.getMessage()
        if record.exc_info and record.exc_info[1]:
            msg += f"\n{type(record.exc_info[1]).__name__}: {record.exc_info[1]}"
        loop.create_task(self.cog.notify("error", f"⚠️ **خطأ** ({record.name})\n{msg[:800]}"))


class TelegramCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.token = config.TELEGRAM_TOKEN
        self.admins = set(config.TELEGRAM_ADMIN_IDS)
        self.session: aiohttp.ClientSession | None = None
        self.task: asyncio.Task | None = None
        self.offset = 0
        self.pending: dict[int, dict] = {}            # chat_id -> إعلان في التحضير
        self.reply_map: dict[tuple[int, int], int] = {}  # (chat_id, tg_msg_id) -> thread_id
        self.error_handler = TelegramErrorHandler(self)

    # ================== التشغيل ==================
    async def cog_load(self):
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=70))
        self.task = asyncio.create_task(self._poll_loop())
        logging.getLogger("abou").addHandler(self.error_handler)

    async def cog_unload(self):
        logging.getLogger("abou").removeHandler(self.error_handler)
        if self.task:
            self.task.cancel()
        if self.session:
            await self.session.close()

    async def api(self, method: str, **params):
        """ينادي Telegram API ويرجع result (ولا None إذا فشل)."""
        if not self.session or self.session.closed:
            return None
        try:
            async with self.session.post(API.format(token=self.token, method=method), json=params) as r:
                data = await r.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            log.warning("Telegram %s: %s", method, e)
            return None
        if not data.get("ok"):
            log.warning("Telegram %s رفض: %s", method, data.get("description"))
            return None
        return data["result"]

    async def _poll_loop(self):
        await self.bot.wait_until_ready()
        await self.api("deleteWebhook")
        me = await self.api("getMe")
        if not me:
            log.error("TELEGRAM_TOKEN غالط ولا Telegram ما جاوبش — بوت Telegram متوقف")
            return
        log.info("📱 بوت Telegram متصل: @%s", me.get("username"))
        if not self.admins:
            log.warning("TELEGRAM_ADMIN_IDS فارغ — ابعث /start للبوت في Telegram باش تعرف ID تاعك")
        await self.notify("system", f"🟢 **البوت شعل** — {self.bot.user} · {len(self.bot.guilds)} سيرفر")

        while True:
            try:
                updates = await self.api("getUpdates", offset=self.offset, timeout=50,
                                         allowed_updates=["message", "callback_query"])
                if updates is None:
                    await asyncio.sleep(5)
                    continue
                for update in updates:
                    self.offset = update["update_id"] + 1
                    try:
                        await self._handle(update)
                    except Exception:
                        log.exception("معالجة رسالة Telegram فشلت")
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("حلقة Telegram")
                await asyncio.sleep(5)

    # ================== الإرسال ==================
    def _to_tg(self, text: str) -> str:
        """يحوّل نص ديسكورد (منشن، **bold**) لـ HTML تاع Telegram."""
        guild = self._guild()

        def user(m):
            u = self.bot.get_user(int(m.group(1)))
            return f"@{u.display_name}" if u else "@؟"

        def chan(m):
            c = self.bot.get_channel(int(m.group(1)))
            return f"#{c.name}" if c else "#؟"

        def role(m):
            r = guild.get_role(int(m.group(1))) if guild else None
            return f"@{r.name}" if r else "@؟"

        text = re.sub(r"<@!?(\d+)>", user, text)
        text = re.sub(r"<#(\d+)>", chan, text)
        text = re.sub(r"<@&(\d+)>", role, text)
        text = html.escape(text)
        return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text, flags=re.S)

    async def send(self, chat_id: int, text: str, markup: dict | None = None, html_ready: bool = False):
        params = {"chat_id": chat_id, "text": (text if html_ready else self._to_tg(text))[:4000],
                  "parse_mode": "HTML", "disable_web_page_preview": True}
        if markup:
            params["reply_markup"] = markup
        return await self.api("sendMessage", **params)

    async def notify(self, kind: str, text: str) -> list[tuple[int, int]]:
        """يبعث إشعار لكل الأدمن (إذا النوع مشعول). يرجع [(chat_id, message_id)]."""
        if not self.admins or not storage.load().get("tg_notify", {}).get(kind, True):
            return []
        sent = []
        for chat_id in self.admins:
            msg = await self.send(chat_id, text)
            if msg:
                sent.append((chat_id, msg["message_id"]))
        return sent

    async def relay_ticket(self, message: discord.Message):
        """رسالة جديدة في تذكرة → Telegram (والرد يرجع للتذكرة)."""
        text = message.content or "(النص ما يبانش — فعّل ENABLE_MESSAGE_CONTENT)"
        if message.attachments:
            text += "\n📎 " + " ".join(a.url for a in message.attachments[:3])
        sent = await self.notify("ticket", f"📩 **{message.channel.name}**\n**{message.author.display_name}:** "
                                           f"{text}\n\n↩️ رد على هذي الرسالة باش تجاوبو")
        for key in sent:
            self.reply_map[key] = message.channel.id
        if len(self.reply_map) > 500:  # ما نخليوش الذاكرة تكبر
            for key in list(self.reply_map)[:100]:
                self.reply_map.pop(key)

    # ================== أدوات ==================
    def _guild(self) -> discord.Guild | None:
        if config.GUILD_ID:
            g = self.bot.get_guild(config.GUILD_ID)
            if g:
                return g
        return self.bot.guilds[0] if self.bot.guilds else None

    def _name(self, guild: discord.Guild, uid: str) -> str:
        m = guild.get_member(int(uid))
        return m.display_name if m else uid

    async def _download_photo(self, file_id: str) -> bytes | None:
        info = await self.api("getFile", file_id=file_id)
        if not info:
            return None
        try:
            async with self.session.get(FILE_API.format(token=self.token, path=info["file_path"])) as r:
                return await r.read() if r.status == 200 else None
        except aiohttp.ClientError:
            return None

    # ================== استقبال ==================
    async def _handle(self, update: dict):
        if "callback_query" in update:
            await self._handle_callback(update["callback_query"])
            return
        msg = update.get("message")
        if not msg:
            return
        chat_id, user_id = msg["chat"]["id"], msg["from"]["id"]
        text = (msg.get("text") or msg.get("caption") or "").strip()

        if user_id not in self.admins:
            await self.send(chat_id, f"⛔ ماشي مسموحلك.\nالـ ID تاعك: <code>{user_id}</code>\n"
                                     f"إذا أنت صاحب البوت، حطّو في <code>TELEGRAM_ADMIN_IDS</code> وعاود شغّل البوت.",
                            html_ready=True)
            return

        if text.startswith("/start") or text.startswith("/menu"):
            self.pending.pop(chat_id, None)
            await self.send(chat_id, "♟️ **لوحة تحكم ABOU CHESS**\nاختار واش حاب دير:", MENU)
            return
        if text.startswith("/cancel"):
            self.pending.pop(chat_id, None)
            await self.send(chat_id, "❎ تلغى.", MENU)
            return
        if text.startswith("/id"):
            await self.send(chat_id, f"ID: <code>{user_id}</code>", html_ready=True)
            return

        # رد على رسالة تذكرة
        reply = msg.get("reply_to_message")
        if reply and (chat_id, reply["message_id"]) in self.reply_map:
            await self._reply_ticket(chat_id, self.reply_map[(chat_id, reply["message_id"])], text)
            return

        # إعلان في التحضير
        pending = self.pending.get(chat_id)
        if pending and pending.get("stage") == "waiting":
            photo_id = msg["photo"][-1]["file_id"] if msg.get("photo") else None
            if not text and not photo_id:
                await self.send(chat_id, "ابعث نص ولا صورة. /cancel للإلغاء")
                return
            pending.update(stage="preview", text=text, photo=photo_id)
            where = "📣 الإعلانات" if pending["action"] == "announce" else "💬 الدردشة العامة"
            preview = f"👀 **معاينة** ← {where}\n\n{text or '(صورة بلا نص)'}" + ("\n🖼️ + صورة" if photo_id else "")
            await self.send(chat_id, preview, {"inline_keyboard": [
                [btn("✅ انشر", "a:post"), btn("📢 انشر مع @everyone", "a:everyone")],
                [btn("❌ إلغاء", "a:cancel")],
            ]})
            return

        await self.send(chat_id, "اكتب /menu باش تشوف لوحة التحكم.")

    async def _reply_ticket(self, chat_id: int, thread_id: int, text: str):
        thread = self.bot.get_channel(thread_id)
        if thread is None:
            try:
                thread = await self.bot.fetch_channel(thread_id)
            except discord.HTTPException:
                thread = None
        if thread is None or not text:
            await self.send(chat_id, "⚠️ التذكرة ما راهيش موجودة.")
            return
        try:
            await thread.send(f"🛡️ **الإدارة:** {text}")
            await self.send(chat_id, "✅ الرد تبعث للتذكرة.")
        except discord.HTTPException as e:
            await self.send(chat_id, f"⚠️ ما قدرتش نبعث: {e}")

    async def _handle_callback(self, cq: dict):
        chat_id, user_id, data = cq["message"]["chat"]["id"], cq["from"]["id"], cq.get("data", "")
        await self.api("answerCallbackQuery", callback_query_id=cq["id"])
        if user_id not in self.admins:
            return
        guild = self._guild()
        if guild is None:
            await self.send(chat_id, "⚠️ البوت ماهوش في حتى سيرفر.")
            return

        if data == "m:stats":
            await self.send(chat_id, self._stats_text(guild), MENU)
        elif data == "m:notify":
            await self.send(chat_id, "🔔 **الإشعارات** — اضغط باش تشعل/تطفي:", self._notify_markup())
        elif data.startswith("n:"):
            kind = data[2:]

            def _toggle(d):
                prefs = d.setdefault("tg_notify", {})
                prefs[kind] = not prefs.get(kind, True)
            storage.mutate(_toggle)
            await self.api("editMessageReplyMarkup", chat_id=chat_id, message_id=cq["message"]["message_id"],
                           reply_markup=self._notify_markup())
        elif data == "m:puzzle":
            cog = self.bot.get_cog("ChessCog")
            ok, result = await cog._post_daily(guild, force=True) if cog else (False, "⚠️ ChessCog ماهوش محمّل")
            await self.send(chat_id, result, MENU)
        elif data == "m:weekly":
            await self.send(chat_id, "🏆 متأكد؟ البوت يعلن البطل ويرجّع نقاط الأسبوع **صفر**.",
                            {"inline_keyboard": [[btn("✅ إيه، أعلن", "w:yes"), btn("❌ لا", "w:no")]]})
        elif data == "w:yes":
            cog = self.bot.get_cog("ChessCog")
            await self.send(chat_id, await cog.announce_weekly(guild) if cog else "⚠️", MENU)
        elif data == "m:menu":
            await self.send(chat_id, "♟️ **لوحة تحكم ABOU CHESS**", MENU)
        elif data == "w:no":
            await self.send(chat_id, "❎ تلغى.", MENU)
        elif data in ("m:announce", "m:general"):
            self.pending[chat_id] = {"action": "announce" if data == "m:announce" else "general", "stage": "waiting"}
            await self.send(chat_id, "✍️ ابعث النص (ولا صورة مع تعليق).\n/cancel للإلغاء")
        elif data in ("a:post", "a:everyone"):
            await self._publish(chat_id, guild, everyone=data == "a:everyone")
        elif data == "a:cancel":
            self.pending.pop(chat_id, None)
            await self.send(chat_id, "❎ تلغى.", MENU)
        elif data == "m:top":
            await self.send(chat_id, self._top_text(guild), MENU)
        elif data == "m:tickets":
            await self.send(chat_id, self._tickets_text(guild), MENU)
        elif data == "m:refresh":
            for cog_name, method in (("VoiceCog", "update_counters"), ("AccountsCog", "update_leaderboard_message")):
                cog = self.bot.get_cog(cog_name)
                if cog:
                    asyncio.create_task(getattr(cog, method)(guild))
            await self.send(chat_id, "🔄 راهو يتحدّث (العدّادات ساعات تستنى 10 دقايق بسبب حدود ديسكورد).", MENU)

    async def _publish(self, chat_id: int, guild: discord.Guild, everyone: bool):
        pending = self.pending.pop(chat_id, None)
        if not pending or pending.get("stage") != "preview":
            await self.send(chat_id, "⌛ ما كاين حتى إعلان في التحضير.", MENU)
            return
        key = "announcements" if pending["action"] == "announce" else "general"
        channel = get_channel(guild, key)
        if channel is None:
            await self.send(chat_id, "⚠️ القناة ما راهيش موجودة — شغّل /setup.", MENU)
            return

        file = None
        if pending.get("photo"):
            data = await self._download_photo(pending["photo"])
            if data:
                file = discord.File(io.BytesIO(data), filename="image.jpg")

        content = "@everyone" if everyone else None
        mentions = discord.AllowedMentions(everyone=everyone)
        try:
            if key == "announcements":
                e = discord.Embed(title="📣 إعلان", description=pending["text"] or None, color=0xFF2BD6,
                                  timestamp=dt.datetime.now(dt.timezone.utc))
                if file:
                    e.set_image(url="attachment://image.jpg")
                e.set_footer(text="ABOU CHESS")
                await channel.send(content=content, embed=e, file=file or discord.utils.MISSING,
                                   allowed_mentions=mentions)
            else:
                body = ((content + "\n") if content else "") + (pending["text"] or "")
                await channel.send(content=body or None, file=file or discord.utils.MISSING,
                                   allowed_mentions=mentions)
        except discord.HTTPException as e:
            await self.send(chat_id, f"⚠️ النشر فشل: {e}", MENU)
            return
        await self.send(chat_id, f"✅ تنشر في #{channel.name}", MENU)

    # ================== النصوص ==================
    def _notify_markup(self) -> dict:
        prefs = storage.load().get("tg_notify", {})
        rows, row = [], []
        for kind, label in KINDS.items():
            row.append(btn(("✅ " if prefs.get(kind, True) else "❌ ") + label, f"n:{kind}"))
            if len(row) == 2:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        rows.append([btn("⬅️ رجوع", "m:menu")])
        return {"inline_keyboard": rows}

    def _stats_text(self, guild: discord.Guild) -> str:
        data = storage.load()
        humans = sum(1 for m in guild.members if not m.bot)
        member_role_id = data["roles"].get("member")
        verified = sum(1 for m in guild.members if not m.bot and any(r.id == member_role_id for r in m.roles))
        in_voice = sum(len(vc.members) for vc in guild.voice_channels)
        pz = data.get("puzzle", {})
        open_tickets = sum(1 for tid in data.get("tickets", {}).values()
                           if (t := guild.get_thread(tid)) and not t.archived)
        uptime = int(time.time() - getattr(self.bot, "started_at", time.time()))
        week_active = sum(1 for s in data["scores"].values() if s.get("week", 0) > 0)
        return (
            f"📊 **{guild.name}**\n\n"
            f"👥 الأعضاء: **{humans}** (متحققين: {verified})\n"
            f"🔗 حسابات مربوطة: **{len(data['links'])}**\n"
            f"🎙️ في الصوتي درك: **{in_voice}** · غرف مؤقتة: {len(data.get('temp_voice', []))}\n"
            f"🧩 لغز {pz.get('date', '—')}: **{len(pz.get('solvers', []))}** حلّوه\n"
            f"🏅 مشاركين في الألغاز هذا الأسبوع: **{week_active}**\n"
            f"📩 تذاكر مفتوحة: **{open_tickets}**\n\n"
            f"⏱️ يخدم من: {uptime // 3600}س {uptime % 3600 // 60}د · 📶 {round(self.bot.latency * 1000)}ms"
        )

    def _top_text(self, guild: discord.Guild) -> str:
        data = storage.load()
        lines = ["🧩 **الألغاز — هذا الأسبوع**"]
        rows = sorted(((u, s["week"]) for u, s in data["scores"].items() if s.get("week", 0) > 0),
                      key=lambda r: r[1], reverse=True)[:10]
        lines += [f"{medal(i)} {self._name(guild, u)} — {p}" for i, (u, p) in enumerate(rows)] or ["—"]
        for platform, label in (("chesscom", "♟️ Chess.com"), ("lichess", "🐴 Lichess")):
            lines.append(f"\n**{label}**")
            rows = sorted(((u, l["rating"]) for u, l in data["links"].items()
                           if l["platform"] == platform and l.get("rating")), key=lambda r: r[1], reverse=True)[:5]
            lines += [f"{medal(i)} {self._name(guild, u)} — {r}" for i, (u, r) in enumerate(rows)] or ["—"]
        return "\n".join(lines)

    def _tickets_text(self, guild: discord.Guild) -> str:
        tickets = storage.load().get("tickets", {})
        lines = []
        for uid, tid in tickets.items():
            t = guild.get_thread(tid)
            if t and not t.archived:
                lines.append(f"• {self._name(guild, uid)} — https://discord.com/channels/{guild.id}/{tid}")
        if not lines:
            return "📩 ما كاين حتى تذكرة مفتوحة 👌"
        return "📩 **التذاكر المفتوحة**\n" + "\n".join(lines) + "\n\n↩️ الرسائل الجديدة توصلك هنا، رد عليها باش تجاوب."

    # ================== أحداث ديسكورد ==================
    @commands.Cog.listener()
    async def on_automod_action(self, execution: discord.AutoModAction):
        member = execution.member or (execution.guild.get_member(execution.user_id) if execution.guild else None)
        name = member.display_name if member else str(execution.user_id)
        where = f"<#{execution.channel_id}>" if execution.channel_id else ""
        content = f"\n«{execution.content[:300]}»" if execution.content else ""
        if execution.action.type == discord.AutoModRuleActionType.block_message:
            await self.notify("automod", f"🛡️ **AutoMod** حجب رسالة من **{name}** {where}{content}")


async def setup(bot: commands.Bot):
    if not config.TELEGRAM_TOKEN:
        log.info("TELEGRAM_TOKEN فارغ — بوت Telegram متوقف")
        return
    await bot.add_cog(TelegramCog(bot))
