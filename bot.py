# -*- coding: utf-8 -*-
"""
bot.py — نقطة تشغيل بوت ABOU CHESS على Discord.
شغّلو بـ start_bot.bat (ويندوز) أو: python bot.py
"""
import asyncio
import logging
import os
import sys
import time
from logging.handlers import RotatingFileHandler

import discord
from aiohttp import web
from discord import app_commands
from discord.ext import commands

import config
import storage
import texts

# ---------- السجلات (Logs) ----------
os.makedirs(config.LOGS_DIR, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        RotatingFileHandler(os.path.join(config.LOGS_DIR, "bot.log"), maxBytes=2_000_000,
                            backupCount=3, encoding="utf-8"),
    ],
)
log = logging.getLogger("abou")

# على ويندوز، نخليو الكونسول يطبع العربية بلا أخطاء
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

COGS = [
    "cogs.welcome_cog", "cogs.setup_cog", "cogs.accounts_cog", "cogs.chess_cog",
    "cogs.voice_cog", "cogs.community_cog", "cogs.youtube_cog", "cogs.telegram_cog",
]


class AbouBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True  # لازم تفعّلها في Developer Portal (Server Members Intent)
        # اختياري: نص الرسائل (للتذاكر في Telegram) — لازم MESSAGE CONTENT INTENT في Developer Portal
        intents.message_content = config.ENABLE_MESSAGE_CONTENT
        super().__init__(command_prefix="!", intents=intents, help_command=None)
        self.started_at = time.time()
        self._web_runner: web.AppRunner | None = None

    async def setup_hook(self):
        # الأزرار الدائمة
        from cogs.accounts_cog import LinkPanelView
        from cogs.chess_cog import PuzzleView
        from cogs.community_cog import TicketCloseView, TicketPanelView
        from cogs.welcome_cog import RolesView, VerifyView
        for view in (VerifyView(), RolesView(), LinkPanelView(), PuzzleView(), TicketPanelView(), TicketCloseView()):
            self.add_view(view)

        for cog in COGS:
            try:
                await self.load_extension(cog)
                log.info("تحمّل: %s", cog)
            except Exception:
                log.exception("فشل تحميل %s", cog)

        self.tree.on_error = self.on_app_command_error

        # مزامنة أوامر /
        if config.GUILD_ID:
            guild = discord.Object(id=config.GUILD_ID)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("تزامن %d أمر مع السيرفر %s (فوري)", len(synced), config.GUILD_ID)
        else:
            synced = await self.tree.sync()
            log.info("تزامن %d أمر عالمي (يقدر ياخذ حتى ساعة باش يبان)", len(synced))

        await self.start_health_server()

    async def on_ready(self):
        log.info("✅ البوت متصل: %s (ID %s) — السيرفرات: %d", self.user, self.user.id, len(self.guilds))
        await self.change_presence(activity=discord.Game(name="♟️ ABOU CHESS | /help"))

    # ---------- إرسال حدث لقناة السجل ----------
    async def log_event(self, text: str, kind: str = "system"):
        """يكتب في قناة سجل البوت + يبعث إشعار Telegram."""
        channel_id = storage.get_id("channels", "logs")
        channel = self.get_channel(channel_id) if channel_id else None
        if channel is not None:
            try:
                await channel.send(text[:1900], allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                pass
        await self.notify(kind, text)

    async def notify(self, kind: str, text: str):
        """إشعار Telegram برك (إذا بوت Telegram مشعول)."""
        tg = self.get_cog("TelegramCog")
        if tg:
            try:
                await tg.notify(kind, text)
            except Exception:
                log.warning("إشعار Telegram فشل", exc_info=True)

    # ---------- أخطاء أوامر / ----------
    async def on_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.MissingPermissions):
            msg = texts.NOT_ADMIN
        elif isinstance(error, app_commands.CommandOnCooldown):
            msg = f"⏳ استنى {error.retry_after:.0f} ثانية."
        else:
            log.exception("خطأ في أمر /", exc_info=error)
            msg = texts.GENERIC_ERROR
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass

    # ---------- سيرفر فحص الحالة ----------
    async def start_health_server(self):
        """صفحة صغيرة على http://localhost:PORT تبيّن واش البوت يخدم (مفيدة للاستضافة)."""
        async def status(_request):
            return web.json_response({
                "bot": str(self.user) if self.user else None,
                "ready": self.is_ready(),
                "guilds": len(self.guilds),
                "latency_ms": round(self.latency * 1000) if self.is_ready() else None,
                "uptime_s": int(time.time() - self.started_at),
            })

        app = web.Application()
        app.router.add_get("/", status)
        self._web_runner = web.AppRunner(app)
        await self._web_runner.setup()
        try:
            await web.TCPSite(self._web_runner, "0.0.0.0", config.PORT).start()
            log.info("🌐 فحص الحالة: http://localhost:%s", config.PORT)
        except OSError as e:
            log.warning("البورت %s مستعمل، فحص الحالة متوقف (%s). البوت يخدم عادي.", config.PORT, e)

    async def close(self):
        tg = self.get_cog("TelegramCog")
        if tg:
            try:
                await asyncio.wait_for(tg.notify("system", "🔴 **البوت طفى**"), timeout=5)
            except Exception:
                pass
        if self._web_runner:
            await self._web_runner.cleanup()
        await super().close()


def main():
    if not config.DISCORD_TOKEN or config.DISCORD_TOKEN.startswith("PUT_"):
        print("❌ DISCORD_TOKEN فارغ. افتح ملف .env وحط التوكن تاع البوت.")
        sys.exit(1)
    bot = AbouBot()
    try:
        bot.run(config.DISCORD_TOKEN, log_handler=None)
    except discord.LoginFailure:
        print("❌ التوكن غالط. جيب توكن جديد من Developer Portal → Bot → Reset Token.")
        sys.exit(1)
    except discord.PrivilegedIntentsRequired:
        print("❌ لازم تفعّل 'SERVER MEMBERS INTENT' في Developer Portal → Bot → Privileged Gateway Intents.")
        if config.ENABLE_MESSAGE_CONTENT:
            print("   و 'MESSAGE CONTENT INTENT' (لأنك حاطّ ENABLE_MESSAGE_CONTENT=true)")
        sys.exit(1)


if __name__ == "__main__":
    main()
