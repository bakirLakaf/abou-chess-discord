# -*- coding: utf-8 -*-
"""
cogs/voice_cog.py — الصوتيات:
  ➕ غرف "ادخل باش تخلق": تدخل للقناة → البوت يخلقلك غرفة خاصة ويدخّلك ليها
     وكي تفرغ تتحذف وحدها (غرفة عادية + غرفة 1vs1 بحد شخصين)
  📊 عدّادات: عدد الأعضاء والحسابات المربوطة (تتحدّث كل 10 دقايق)
"""
import logging

import discord
from discord.ext import commands, tasks

import storage
from helpers import get_channel
from server_layout import JOIN_TO_CREATE

log = logging.getLogger("abou.voice")


class VoiceCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.counters.start()

    def cog_unload(self):
        self.counters.cancel()

    # ---------- غرف مؤقتة ----------
    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState,
                                    after: discord.VoiceState):
        if member.bot:
            return
        # 1) دخل لقناة "أخلق غرفتك"
        if after.channel and after.channel != before.channel:
            for key, (name_tpl, limit) in JOIN_TO_CREATE.items():
                if after.channel.id == storage.get_id("channels", key):
                    await self._create_room(member, after.channel, name_tpl, limit)
                    break
        # 2) خرج من غرفة مؤقتة وبقات فارغة
        if before.channel and before.channel != after.channel:
            await self._cleanup(before.channel)

    async def _create_room(self, member: discord.Member, trigger: discord.VoiceChannel, name_tpl: str, limit: int):
        category = trigger.category
        overwrites = dict(category.overwrites) if category else {}
        # صاحب الغرفة يقدر يبدّل الاسم والحد ويطرد
        overwrites[member] = discord.PermissionOverwrite(view_channel=True, connect=True, speak=True,
                                                         manage_channels=True, move_members=True)
        try:
            room = await member.guild.create_voice_channel(
                name_tpl.format(name=member.display_name)[:95], category=category, overwrites=overwrites,
                user_limit=limit, reason="غرفة مؤقتة")
            await member.move_to(room, reason="غرفة مؤقتة")
        except discord.HTTPException as e:
            log.warning("ما قدرتش نخلق غرفة لـ %s: %s", member, e)
            return

        def _save(data):
            data["temp_voice"].append(room.id)
        storage.mutate(_save)
        log.info("غرفة مؤقتة: %s ← %s", room.name, member)

    async def _cleanup(self, channel: discord.abc.GuildChannel):
        temp = storage.load()["temp_voice"]
        if channel.id not in temp or getattr(channel, "members", None):
            return
        try:
            await channel.delete(reason="غرفة مؤقتة فارغة")
        except discord.NotFound:
            pass
        except discord.HTTPException as e:
            log.warning("ما قدرتش نحذف %s: %s", channel, e)
            return

        def _save(data):
            if channel.id in data["temp_voice"]:
                data["temp_voice"].remove(channel.id)
        storage.mutate(_save)

    @commands.Cog.listener()
    async def on_ready(self):
        """بعد إعادة التشغيل: نحذفو الغرف المؤقتة الفارغة اللي بقات."""
        for channel_id in list(storage.load()["temp_voice"]):
            channel = self.bot.get_channel(channel_id)
            if channel is None:
                def _drop(data, cid=channel_id):
                    if cid in data["temp_voice"]:
                        data["temp_voice"].remove(cid)
                storage.mutate(_drop)
            else:
                await self._cleanup(channel)

    # ---------- العدّادات ----------
    async def update_counters(self, guild: discord.Guild):
        humans = sum(1 for m in guild.members if not m.bot)
        linked = sum(1 for uid in storage.load()["links"] if guild.get_member(int(uid)))
        for key, name in (("stat_members", f"👥 الأعضاء: {humans}"), ("stat_linked", f"🔗 حسابات مربوطة: {linked}")):
            channel = get_channel(guild, key)
            if channel and channel.name != name:
                try:
                    await channel.edit(name=name, reason="عدّاد")
                except discord.HTTPException as e:
                    # ديسكورد يسمح بتبديل الاسم مرتين كل 10 دقايق برك
                    log.info("العدّاد %s ما تبدّلش درك: %s", key, e)

    @tasks.loop(minutes=10)
    async def counters(self):
        for guild in self.bot.guilds:
            await self.update_counters(guild)

    @counters.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(VoiceCog(bot))
