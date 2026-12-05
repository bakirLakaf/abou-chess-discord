# -*- coding: utf-8 -*-
"""
cogs/welcome_cog.py — الترحيب (مع بطاقة صورة)، زر التحقق، ولوحة اختيار الرتب.
الأزرار "دائمة" (persistent): تبقى تخدم حتى بعد إعادة تشغيل البوت.
"""
import asyncio
import logging

import discord
from discord.ext import commands

import storage
import texts
from server_layout import LEVEL_RANGES, LEVEL_ROLE_KEYS, PING_ROLE_KEYS, ROLES

log = logging.getLogger("abou.welcome")
ROLE_NAMES = {r["key"]: r["name"] for r in ROLES}


def get_role(guild: discord.Guild, key: str) -> discord.Role | None:
    role_id = storage.get_id("roles", key)
    return guild.get_role(role_id) if role_id else None


def channel_mention(key: str) -> str:
    channel_id = storage.get_id("channels", key)
    return f"<#{channel_id}>" if channel_id else f"#{key}"


async def set_level_role(member: discord.Member, level_key: str | None, reason: str) -> None:
    """يعطي رتبة مستوى وحدة ويحيّد الباقي."""
    guild = member.guild
    remove = [r for k in LEVEL_ROLE_KEYS if k != level_key
              for r in [get_role(guild, k)] if r and r in member.roles]
    if remove:
        await member.remove_roles(*remove, reason=reason)
    if level_key:
        role = get_role(guild, level_key)
        if role and role not in member.roles:
            await member.add_roles(role, reason=reason)


# ================== زر التحقق ==================
class VerifyView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label=texts.VERIFY_BUTTON, emoji="✅", style=discord.ButtonStyle.success,
                       custom_id="abou:verify")
    async def verify(self, interaction: discord.Interaction, button: discord.ui.Button):
        member = interaction.user
        role = get_role(interaction.guild, "member")
        if role is None:
            await interaction.response.send_message(texts.ROLE_MISSING, ephemeral=True)
            return
        if role in member.roles:
            await interaction.response.send_message(texts.VERIFY_ALREADY, ephemeral=True)
            return
        try:
            await member.add_roles(role, reason="تحقق")
        except discord.Forbidden:
            await interaction.response.send_message(
                "⛔ البوت ما يقدرش يعطي الرتبة. رتبة البوت لازم تكون فوق رتبة العضو.", ephemeral=True)
            return
        await interaction.response.send_message(
            texts.VERIFY_DONE.format(roles=channel_mention("roles"), link=channel_mention("link")),
            ephemeral=True)
        await interaction.client.log_event(f"✅ تحقق: {member.mention} ({member})", "verify")


# ================== لوحة الرتب ==================
class RoleButton(discord.ui.Button):
    def __init__(self, key: str, row: int, style: discord.ButtonStyle):
        name = ROLE_NAMES[key]
        emoji, _, label = name.partition(" ")
        if key in LEVEL_RANGES:
            label = f"{label} · {LEVEL_RANGES[key]}"
        super().__init__(label=label or name, emoji=emoji if label else None, style=style,
                         custom_id=f"abou:role:{key}", row=row)
        self.key = key

    async def callback(self, interaction: discord.Interaction):
        guild, member = interaction.guild, interaction.user
        member_role = get_role(guild, "member")
        if member_role and member_role not in member.roles:
            await interaction.response.send_message(texts.NEED_VERIFY, ephemeral=True)
            return

        role = get_role(guild, self.key)
        if role is None:
            await interaction.response.send_message(texts.ROLE_MISSING, ephemeral=True)
            return

        # المستوى مقفول إذا الحساب مربوط
        if self.key in LEVEL_ROLE_KEYS:
            link = storage.load()["links"].get(str(member.id))
            if link:
                await interaction.response.send_message(
                    texts.LEVEL_LOCKED.format(rating=link.get("rating") or "؟"), ephemeral=True)
                return

        try:
            if role in member.roles:
                await member.remove_roles(role, reason="لوحة الرتب")
                msg = texts.ROLE_REMOVED.format(role=role.name)
            elif self.key in LEVEL_ROLE_KEYS:
                await set_level_role(member, self.key, "لوحة الرتب")
                msg = texts.ROLE_ADDED.format(role=role.name)
            else:
                await member.add_roles(role, reason="لوحة الرتب")
                msg = texts.ROLE_ADDED.format(role=role.name)
        except discord.Forbidden:
            msg = "⛔ البوت ما يقدرش يبدّل الرتبة (رتبة البوت لازم تكون فوق)."
        await interaction.response.send_message(msg, ephemeral=True)


class RolesView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        styles = {"lvl_beginner": discord.ButtonStyle.success, "lvl_intermediate": discord.ButtonStyle.primary,
                  "lvl_advanced": discord.ButtonStyle.primary, "lvl_expert": discord.ButtonStyle.danger}
        # المستويات من الأضعف للأقوى، زوج في كل سطر
        for i, key in enumerate(reversed(LEVEL_ROLE_KEYS)):
            self.add_item(RoleButton(key, row=i // 2, style=styles.get(key, discord.ButtonStyle.primary)))
        for i, key in enumerate(PING_ROLE_KEYS):
            self.add_item(RoleButton(key, row=2 + i // 2, style=discord.ButtonStyle.secondary))


# ================== الترحيب ==================
class WelcomeCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def _card_file(self, member: discord.Member) -> discord.File | None:
        """يصنع بطاقة الترحيب (إذا فشلت نرجعو None ونرحّبو بالنص برك)."""
        try:
            from welcome_card import make_welcome_card
            try:
                avatar = await member.display_avatar.replace(size=256, format="png").read()
            except discord.HTTPException:
                avatar = None
            number = sum(1 for m in member.guild.members if not m.bot)
            buf = await asyncio.to_thread(make_welcome_card, member.display_name, number, avatar)
            return discord.File(buf, filename="welcome.png")
        except Exception:
            log.exception("بطاقة الترحيب فشلت")
            return None

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return
        channel_id = storage.get_id("channels", "welcome")
        channel = member.guild.get_channel(channel_id) if channel_id else None
        if channel is None:
            return
        card = await self._card_file(member)
        try:
            await channel.send(
                texts.MEMBER_JOIN.format(mention=member.mention, verify=channel_mention("verify")),
                file=card if card else discord.utils.MISSING,
                allowed_mentions=discord.AllowedMentions(users=True),
            )
        except discord.HTTPException as e:
            log.warning("ما قدرتش نرحّب بـ %s: %s", member, e)
        await self.bot.log_event(f"📥 دخل: {member.mention} ({member}) — الأعضاء: {member.guild.member_count}", "join")

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        await self.bot.log_event(f"📤 خرج: {member} — الأعضاء: {member.guild.member_count}", "leave")


async def setup(bot: commands.Bot):
    await bot.add_cog(WelcomeCog(bot))
