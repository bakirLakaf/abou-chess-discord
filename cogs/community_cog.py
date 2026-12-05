# -*- coding: utf-8 -*-
"""
cogs/community_cog.py — حياة السيرفر:
  📩 تذاكر خاصة مع الإدارة (ثريد خاص)
  💡 الاقتراحات: تصويت 👍👎 + ثريد نقاش تلقائي
  🔍 حلل مباراتك: كل رسالة تاخذ ثريد
  ✨ بريلينت / 🎉 إنجازات: تفاعلات تلقائية
  📖 /help
"""
import logging

import discord
from discord import app_commands
from discord.ext import commands

import storage
import texts
from cogs.welcome_cog import get_role
from server_layout import NEON_CYAN

log = logging.getLogger("abou.community")


# ================== التذاكر ==================
class TicketPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="افتح تذكرة", emoji="📩", style=discord.ButtonStyle.primary, custom_id="abou:ticket:open")
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        member, channel = interaction.user, interaction.channel
        uid = str(member.id)
        existing_id = storage.load().setdefault("tickets", {}).get(uid)
        if existing_id:
            thread = interaction.guild.get_thread(existing_id)
            if thread and not thread.archived:
                await interaction.response.send_message(texts.TICKET_EXISTS.format(thread=thread.mention), ephemeral=True)
                return

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            thread = await channel.create_thread(name=f"🎫 {member.display_name}"[:90],
                                                 type=discord.ChannelType.private_thread,
                                                 invitable=False, auto_archive_duration=10080)
            await thread.add_user(member)
        except discord.HTTPException as e:
            log.warning("التذكرة فشلت: %s", e)
            await interaction.followup.send(texts.GENERIC_ERROR, ephemeral=True)
            return

        staff = " ".join(r.mention for k in ("mod", "admin") if (r := get_role(interaction.guild, k)))
        await thread.send(texts.TICKET_WELCOME.format(user=member.mention, staff=staff or "الإدارة"),
                          view=TicketCloseView(),
                          allowed_mentions=discord.AllowedMentions(users=True, roles=True))

        def _save(data):
            data.setdefault("tickets", {})[uid] = thread.id
        storage.mutate(_save)
        await interaction.followup.send(texts.TICKET_OPENED.format(thread=thread.mention), ephemeral=True)
        await interaction.client.log_event(f"📩 تذكرة جديدة من {member.mention}: {thread.mention}", "ticket")


class TicketCloseView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="سكّر التذكرة", emoji="🔒", style=discord.ButtonStyle.danger, custom_id="abou:ticket:close")
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button):
        thread = interaction.channel
        if not isinstance(thread, discord.Thread):
            return
        await interaction.response.send_message(texts.TICKET_CLOSED)

        def _save(data):
            tickets = data.setdefault("tickets", {})
            for uid, tid in list(tickets.items()):
                if tid == thread.id:
                    tickets.pop(uid)
        storage.mutate(_save)
        try:
            await thread.edit(archived=True, locked=True)
        except discord.HTTPException:
            pass


# ================== الـ Cog ==================
class CommunityCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return
        # رسالة في تذكرة → Telegram
        if isinstance(message.channel, discord.Thread):
            if message.channel.id in storage.load().get("tickets", {}).values():
                tg = self.bot.get_cog("TelegramCog")
                if tg:
                    await tg.relay_ticket(message)
            return
        if not isinstance(message.channel, discord.TextChannel):
            return
        channels = storage.load()["channels"]
        cid = message.channel.id
        try:
            if cid == channels.get("suggestions"):
                await message.add_reaction("👍")
                await message.add_reaction("👎")
                await message.create_thread(name=f"💬 اقتراح {message.author.display_name}"[:90],
                                            auto_archive_duration=4320)
            elif cid == channels.get("analysis"):
                await message.create_thread(name=f"🔍 مباراة {message.author.display_name}"[:90],
                                            auto_archive_duration=4320)
            elif cid == channels.get("brilliant"):
                await message.add_reaction("✨")
                await message.add_reaction("🔥")
            elif cid == channels.get("achievements"):
                await message.add_reaction("🎉")
        except discord.HTTPException:
            pass

    @app_commands.command(name="help", description="كل أوامر بوت ABOU CHESS")
    async def help(self, interaction: discord.Interaction):
        e = discord.Embed(title=texts.HELP_TITLE, color=NEON_CYAN)
        e.add_field(name="♟️ للجميع", inline=False,
                    value="\n".join(f"`{c}` — {d}" for c, d in texts.HELP_COMMANDS))
        if interaction.user.guild_permissions.manage_guild if interaction.guild else False:
            e.add_field(name="🛡️ للإدارة", inline=False,
                        value="\n".join(f"`{c}` — {d}" for c, d in texts.HELP_ADMIN))
        e.set_footer(text="🎙️ ادخل لـ ➕ أخلق غرفتك ولا ➕ أخلق غرفة 1vs1 والبوت يخلقلك غرفة خاصة")
        await interaction.response.send_message(embed=e, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(CommunityCog(bot))
