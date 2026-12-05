# -*- coding: utf-8 -*-
"""
cogs/setup_cog.py — الأمر /setup اللي يبني السيرفر كامل ويصلّحو.
- يخلق/يحدّث الرتب (الاسم، اللون، الترتيب)
- يخلق/يحدّث الفئات والقنوات (الاسم، الصلاحيات، الترتيب، حد الأشخاص)
- ينشر اللوحات: القوانين، الترحيب، التحقق، الرتب، ربط الحساب، التذاكر
- يضبط الأمان (AutoMod + مستوى التحقق) وقناة AFK
تقدر تعاودو بلا مشكل: ما يخلقش حاجة مكررة.
"""
import asyncio
import logging
import os

import discord
from discord import app_commands
from discord.ext import commands

import config
import storage
import texts
from server_layout import (CATEGORIES, DEFAULT_DISCORD_NAMES, GOLD, NEON_CYAN, NEON_MAGENTA,
                           ROLES, VOICE_LIMITS)

log = logging.getLogger("abou.setup")
P = discord.PermissionOverwrite


# ---------- الصلاحيات ----------
def role_permissions(kind: str) -> discord.Permissions:
    if kind == "admin":
        return discord.Permissions(administrator=True)
    if kind == "mod":
        return discord.Permissions(
            kick_members=True, ban_members=True, moderate_members=True,
            manage_messages=True, manage_threads=True, manage_nicknames=True,
            mute_members=True, deafen_members=True, move_members=True,
            view_audit_log=True,
        )
    return discord.Permissions.none()


def build_overwrites(guild: discord.Guild, access: str, roles: dict) -> dict:
    """يبني صلاحيات القناة حسب نوع الوصول (شوف server_layout.py)."""
    everyone = guild.default_role
    member, mod, admin = roles["member"], roles["mod"], roles["admin"]

    staff = P(view_channel=True, send_messages=True, read_message_history=True,
              connect=True, speak=True, manage_messages=True, send_messages_in_threads=True)
    bot_perms = P(view_channel=True, send_messages=True, embed_links=True, attach_files=True,
                  read_message_history=True, manage_messages=True, create_public_threads=True,
                  create_private_threads=True, send_messages_in_threads=True, manage_threads=True,
                  connect=True, manage_channels=True, move_members=True)

    ow = {guild.me: bot_perms, admin: staff, mod: staff}
    hidden = P(view_channel=False)
    read_only = dict(send_messages=False, add_reactions=True, create_public_threads=False,
                     create_private_threads=False)

    if access == "everyone_read":
        ow[everyone] = P(view_channel=True, read_message_history=True, **read_only)
        ow[member] = P(view_channel=True, **read_only)
    elif access == "verify":
        ow[everyone] = P(view_channel=True, read_message_history=True, send_messages=False,
                         add_reactions=False, create_public_threads=False)
        ow[member] = hidden  # يختفي بعد التحقق
    elif access == "members":
        ow[everyone] = hidden
        ow[member] = P(view_channel=True, send_messages=True, read_message_history=True,
                       connect=True, speak=True, stream=True, use_voice_activation=True)
    elif access == "members_read":
        ow[everyone] = hidden
        ow[member] = P(view_channel=True, read_message_history=True, **read_only)
    elif access == "members_threads":
        ow[everyone] = hidden
        ow[member] = P(view_channel=True, read_message_history=True, send_messages_in_threads=True,
                       **read_only)
    elif access == "members_listen":
        ow[everyone] = hidden
        ow[member] = P(view_channel=True, connect=True, speak=False, stream=False)
    elif access == "stat":
        ow[everyone] = hidden
        ow[member] = P(view_channel=True, connect=False)
    elif access == "staff":
        ow[everyone] = hidden
        ow[member] = hidden
    else:
        raise ValueError(f"نوع وصول غير معروف: {access}")
    return ow


def _normalize_text_name(name: str) -> str:
    """ديسكورد يحوّل أسماء القنوات النصية: حروف صغيرة والفراغ يولي '-'."""
    return name.lower().replace(" ", "-")


class ResetConfirmView(discord.ui.View):
    """تأكيد /reset — دقيقة وحدة، ولصاحب الأمر برك."""

    def __init__(self, cog: "SetupCog", owner_id: int):
        super().__init__(timeout=60)
        self.cog = cog
        self.owner_id = owner_id

    @discord.ui.button(label="إيه، احذف كلش وعاود ابني", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(texts.RESET_OWNER_ONLY, ephemeral=True)
            return
        self.stop()
        await interaction.response.edit_message(content=texts.RESET_RUNNING, view=None)
        guild, owner = interaction.guild, interaction.user
        try:
            report = await self.cog.full_reset(guild, owner)
        except Exception:
            log.exception("/reset فشل")
            report = ["⚠️ صرا خطأ في الوسط — اكتب /setup باش تكمّل البناء (شوف logs/bot.log)"]
        # القناة اللي كتبت فيها تحذفت، نبعثو النتيجة في الخاص + سجل البوت
        text = texts.RESET_DONE + "\n" + "\n".join(report)
        try:
            await owner.send(text)
        except discord.HTTPException:
            pass
        await self.cog.bot.log_event(f"♻️ {owner.mention} عاود بنى السيرفر من الصفر\n" + "\n".join(report), "system")

    @discord.ui.button(label="لا، إلغاء", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.edit_message(content="❎ تلغى. ما تحذف والو.", view=None)


class SetupCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ================== الأمر /setup ==================
    @app_commands.command(name="setup", description="بناء/تصليح السيرفر كامل (رتب، قنوات، قوانين، تحقق)")
    @app_commands.describe(delete_defaults="حذف القنوات الافتراضية تاع ديسكورد (general...) — للسيرفر الجديد برك")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def setup(self, interaction: discord.Interaction, delete_defaults: bool = False):
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message(texts.NOT_ADMIN, ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        try:
            report = await self.build(guild, interaction.user, delete_defaults, interaction.channel)
        except discord.Forbidden:
            log.exception("صلاحيات ناقصة أثناء /setup")
            await interaction.followup.send(texts.NO_PERMS, ephemeral=True)
            return
        except Exception:
            log.exception("خطأ أثناء /setup")
            await interaction.followup.send(texts.GENERIC_ERROR + " (شوف logs/bot.log)", ephemeral=True)
            return

        summary = "✅ **السيرفر واجد!**\n" + "\n".join(report[-30:])
        await interaction.followup.send(summary[:1900], ephemeral=True)
        await self.bot.log_event(f"🛠️ {interaction.user.mention} شغّل /setup", "system")

    # ================== البناء (مشترك بين /setup و /reset) ==================
    async def build(self, guild: discord.Guild, invoker: discord.abc.User | None,
                    delete_defaults: bool = False, current_channel=None) -> list[str]:
        state = storage.load()
        report: list[str] = []

        roles = await self._ensure_roles(guild, state, report)
        self._persist(state)
        channels = await self._ensure_channels(guild, state, roles, report)
        self._persist(state)

        await self._post_panels(guild, state, channels)
        self._persist(state)

        await self._configure_guild(guild, channels, report)
        await self._ensure_automod(guild, roles, channels, report)

        # المؤسس ياخذ رتبة الإدارة + العضو
        if isinstance(invoker, discord.Member):
            try:
                await invoker.add_roles(roles["admin"], roles["member"], reason="ABOU setup")
            except discord.HTTPException:
                report.append("⚠️ ما قدرتش نعطيك رتبة الإدارة (رتبة البوت لازم تكون فوق).")

        if delete_defaults:
            await self._delete_defaults(guild, state, current_channel, report)
        self._persist(state)

        # تحديث العدّادات والترتيب في الخلفية (تبديل أسماء القنوات عندو حد في ديسكورد)
        for cog_name, method in (("VoiceCog", "update_counters"), ("AccountsCog", "update_leaderboard_message")):
            cog = self.bot.get_cog(cog_name)
            if cog:
                asyncio.create_task(self._safe(getattr(cog, method)(guild), f"{cog_name}.{method}"))

        if not report:
            report.append("كلش كان في بلاصتو، حدّثت الصلاحيات واللوحات.")
        return report

    # ================== الأمر /reset ==================
    @app_commands.command(name="reset", description="⚠️ يحذف كل القنوات والرتب ويعاود يبني السيرفر من الصفر")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def reset(self, interaction: discord.Interaction):
        if interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message(texts.RESET_OWNER_ONLY, ephemeral=True)
            return
        await interaction.response.send_message(texts.RESET_WARNING, view=ResetConfirmView(self, interaction.user.id),
                                                ephemeral=True)

    async def full_reset(self, guild: discord.Guild, owner: discord.Member) -> list[str]:
        """يحذف كلش ويعاود يبني. الحسابات المربوطة والنقاط يبقاو."""
        me = guild.me
        deleted_channels = deleted_roles = 0

        # 1) القنوات (العادية قبل، الفئات من بعد)
        for channel in sorted(guild.channels, key=lambda c: isinstance(c, discord.CategoryChannel)):
            try:
                await channel.delete(reason=f"ABOU reset by {owner}")
                deleted_channels += 1
            except discord.HTTPException as e:
                log.warning("ما قدرتش نحذف %s: %s", channel, e)

        # 2) الرتب (ماشي @everyone، ماشي رتب البوتات، ماشي اللي فوق البوت)
        for role in list(guild.roles):
            if role.is_default() or role.managed or role >= me.top_role:
                continue
            try:
                await role.delete(reason=f"ABOU reset by {owner}")
                deleted_roles += 1
            except discord.HTTPException as e:
                log.warning("ما قدرتش نحذف الرتبة %s: %s", role, e)

        # 3) قواعد AutoMod تاعنا (تنبيهاتها كانت رايحة للقناة القديمة) — تتعاود تتخلق
        try:
            for rule in await guild.fetch_automod_rules():
                if rule.name.startswith("ABOU"):
                    await rule.delete(reason="ABOU reset")
        except discord.HTTPException as e:
            log.warning("حذف AutoMod فشل: %s", e)

        # نستناو شوية باش ديسكورد يحدّث الكاش (وما نلقاوش قنوات/رتب محذوفة بالاسم)
        await asyncio.sleep(3)

        # 4) ننساو IDs القديمة (نخليو الحسابات المربوطة والنقاط)
        def _clear(data):
            for key in ("roles", "channels", "categories", "messages", "tickets", "pending_links"):
                data[key] = {}
            data["puzzle"] = {}
            data["temp_voice"] = []
        storage.mutate(_clear)

        # 5) نعاودو نبنيو
        await self.build(guild, owner)

        # 6) نرجّعو رتب الحسابات المربوطة
        restored = 0
        from cogs.welcome_cog import get_role, set_level_role
        for uid, link in storage.load()["links"].items():
            member = guild.get_member(int(uid))
            if member is None:
                continue
            try:
                extra = [r for r in (get_role(guild, "member"), get_role(guild, "linked")) if r]
                if extra:
                    await member.add_roles(*extra, reason="ABOU reset")
                await set_level_role(member, link.get("level"), "ABOU reset")
                restored += 1
            except discord.HTTPException:
                pass

        return [f"🗑️ تحذفو {deleted_channels} قناة و {deleted_roles} رتبة",
                "🏗️ السيرفر تبنى من جديد",
                f"🔗 رجّعت الرتب لـ {restored} حساب مربوط"]

    @staticmethod
    def _persist(state: dict):
        """نحفظو غير الأقسام تاع /setup، باش ما نمسحوش بيانات تكتبت في نفس الوقت (ربط، نقاط...)."""
        def _merge(data):
            for key in ("roles", "channels", "categories"):
                data[key] = state[key]
            data["messages"].update(state["messages"])
        storage.mutate(_merge)

    @staticmethod
    async def _safe(coro, name: str):
        try:
            await coro
        except Exception:
            log.exception("%s فشل", name)

    # ================== الرتب ==================
    async def _ensure_roles(self, guild: discord.Guild, state, report) -> dict:
        roles: dict[str, discord.Role] = {}
        # نخلقو من الأسفل للأعلى باش الترتيب يخرج صحيح
        for spec in reversed(ROLES):
            role = guild.get_role(state["roles"].get(spec["key"]) or 0)
            if role is None:
                role = discord.utils.get(guild.roles, name=spec["name"])
            colour = discord.Colour(spec["color"])
            mentionable = spec.get("mentionable", False)
            if role is None:
                role = await guild.create_role(
                    name=spec["name"], colour=colour, hoist=spec["hoist"], mentionable=mentionable,
                    permissions=role_permissions(spec["perms"]), reason="ABOU setup")
                report.append(f"➕ رتبة: {role.name}")
            elif (role.name, role.colour, role.hoist, role.mentionable) != (spec["name"], colour, spec["hoist"], mentionable):
                old = role.name
                try:
                    await role.edit(name=spec["name"], colour=colour, hoist=spec["hoist"],
                                    mentionable=mentionable, reason="ABOU setup")
                    report.append(f"✏️ رتبة: {old} ← {spec['name']}" if old != spec["name"] else f"✏️ رتبة: {old}")
                except discord.Forbidden:
                    report.append(f"⚠️ ما قدرتش نبدّل الرتبة {old} (فوق رتبة البوت)")
            roles[spec["key"]] = role
            state["roles"][spec["key"]] = role.id

        # الترتيب: كيما في server_layout.py، تحت رتبة البوت مباشرة
        top = guild.me.top_role.position
        positions = {}
        pos = top - 1
        for spec in ROLES:
            role = roles[spec["key"]]
            if role.position < top and pos > 0:
                positions[role] = pos
                pos -= 1
        current = {r: r.position for r in positions}
        if positions and current != positions:
            try:
                await guild.edit_role_positions(positions=positions, reason="ABOU setup")
                report.append("↕️ رتّبت الرتب")
            except discord.HTTPException as e:
                log.warning("ترتيب الرتب فشل: %s", e)

        # @everyone ما يقدرش يدير منشن @everyone (حماية من السبام)
        perms = guild.default_role.permissions
        if perms.mention_everyone:
            perms.update(mention_everyone=False)
            await guild.default_role.edit(permissions=perms, reason="ABOU setup")
            report.append("🔒 منعت @everyone من منشن الجميع")
        return roles

    # ================== الفئات والقنوات ==================
    async def _ensure_channels(self, guild: discord.Guild, state, roles, report) -> dict:
        channels: dict[str, discord.abc.GuildChannel] = {}
        for cat_index, cat_spec in enumerate(CATEGORIES):
            cat_ow = build_overwrites(guild, cat_spec.get("access", "members"), roles)

            category = guild.get_channel(state["categories"].get(cat_spec["key"]) or 0)
            if category is None:
                category = discord.utils.get(guild.categories, name=cat_spec["name"])
            if category is None:
                category = await guild.create_category(cat_spec["name"], overwrites=cat_ow, reason="ABOU setup")
                report.append(f"📁 فئة: {category.name}")
            else:
                await category.edit(name=cat_spec["name"], overwrites=cat_ow, reason="ABOU setup")
            state["categories"][cat_spec["key"]] = category.id

            for key, kind, name, access, topic in cat_spec["channels"]:
                ow = build_overwrites(guild, access, roles)
                channel = guild.get_channel(state["channels"].get(key) or 0)
                if channel is None:
                    if access == "stat":
                        # العدّاد اسمو يتبدّل (👥 الأعضاء: 12) — نقلّبو بالبداية قبل ":"
                        prefix = name.split(":")[0]
                        channel = next((c for c in category.channels if c.name.split(":")[0] == prefix), None)
                    else:
                        lookup = _normalize_text_name(name) if kind == "text" else name
                        channel = discord.utils.get(category.channels, name=lookup)

                limit = VOICE_LIMITS.get(key, 0)
                if channel is None:
                    if kind == "text":
                        channel = await guild.create_text_channel(
                            name, category=category, overwrites=ow, topic=topic, reason="ABOU setup")
                    else:
                        channel = await guild.create_voice_channel(
                            name, category=category, overwrites=ow, user_limit=limit, reason="ABOU setup")
                    report.append(f"➕ قناة: {channel.name}")
                else:
                    kwargs = {"overwrites": ow, "category": category, "reason": "ABOU setup"}
                    if access != "stat":  # العدّادات أسماؤها تتبدّل وحدها
                        kwargs["name"] = name
                    if kind == "text" and topic:
                        kwargs["topic"] = topic
                    if kind == "voice":
                        kwargs["user_limit"] = limit
                    await channel.edit(**kwargs)

                channels[key] = channel
                state["channels"][key] = channel.id

        await self._fix_order(guild, state, report)

        # وضع بطيء ضد السبام
        for key, delay in (("general", 3), ("suggestions", 30), ("find_opponent", 10)):
            try:
                if channels[key].slowmode_delay != delay:
                    await channels[key].edit(slowmode_delay=delay)
            except (discord.HTTPException, KeyError):
                pass
        return channels

    async def _fix_order(self, guild: discord.Guild, state, report):
        """يرتّب الفئات والقنوات كيما في server_layout.py."""
        cat_positions = {}
        for i, cat_spec in enumerate(CATEGORIES):
            cat = guild.get_channel(state["categories"].get(cat_spec["key"]) or 0)
            if cat is not None:
                cat_positions[cat] = i
        changed = False
        try:
            # الفئات: إذا الترتيب غالط، نحرّكوهم واحد واحد للآخر بالترتيب الصحيح
            desired = sorted(cat_positions, key=cat_positions.get)
            current = sorted(desired, key=lambda c: c.position)
            if current != desired:
                for cat in desired:
                    await cat.move(end=True)
                    await asyncio.sleep(0.7)  # نخليو الكاش يتحدّث
                changed = True
            # القنوات داخل كل فئة (النصية وحدها والصوتية وحدها)
            for cat_spec in CATEGORIES:
                cat = guild.get_channel(state["categories"].get(cat_spec["key"]) or 0)
                if cat is None:
                    continue
                for kind, cls in (("text", discord.TextChannel), ("voice", discord.VoiceChannel)):
                    wanted = [guild.get_channel(state["channels"].get(k) or 0)
                              for k, t, *_ in cat_spec["channels"] if t == kind]
                    wanted = [c for c in wanted if c is not None]
                    siblings = [c for c in cat.channels if isinstance(c, cls)]
                    if siblings[:len(wanted)] != wanted:
                        for i, ch in enumerate(wanted):
                            await ch.move(beginning=True, offset=i, category=cat, sync_permissions=False)
                            await asyncio.sleep(0.7)
                        changed = True
        except discord.HTTPException as e:
            log.warning("ترتيب القنوات فشل: %s", e)
        if changed:
            report.append("↕️ رتّبت الفئات والقنوات")

    # ================== الرسائل الثابتة ==================
    async def _upsert(self, state, key, channel, *, embeds=None, view=None, content=None):
        """يعدّل الرسالة إذا كانت موجودة، وإلا يبعث وحدة جديدة."""
        ref = state["messages"].get(key)
        if ref and ref[0] == channel.id:
            try:
                msg = await channel.fetch_message(ref[1])
                await msg.edit(content=content, embeds=embeds or [], view=view)
                return msg
            except discord.NotFound:
                pass
        msg = await channel.send(content=content, embeds=embeds or [], view=view)
        state["messages"][key] = [channel.id, msg.id]
        return msg

    async def _post_panels(self, guild: discord.Guild, state, channels):
        # استيراد هنا باش ما يصراش استيراد دائري
        from cogs.accounts_cog import LinkPanelView
        from cogs.community_cog import TicketPanelView
        from cogs.welcome_cog import RolesView, VerifyView

        m = {k: c.mention for k, c in channels.items()}

        # 1) القوانين
        rules = discord.Embed(title=texts.RULES_TITLE, color=NEON_MAGENTA)
        for i, (title, body) in enumerate(texts.RULES, 1):
            rules.add_field(name=f"{i}. {title}", value=body, inline=False)
        rules.set_footer(text=texts.RULES_FOOTER)
        await self._upsert(state, "rules", channels["rules"], embeds=[rules])

        # 2) الترحيب + المستويات + الروابط
        welcome = discord.Embed(
            title=texts.WELCOME_INFO_TITLE,
            description=texts.WELCOME_INFO_DESC.format(rules=m["rules"], verify=m["verify"],
                                                       roles=m["roles"], link=m["link"]),
            color=NEON_CYAN,
        )
        if guild.icon:
            welcome.set_thumbnail(url=guild.icon.url)
        levels = discord.Embed(title=texts.LEVELS_GUIDE_TITLE, description=texts.LEVELS_GUIDE, color=GOLD)
        embeds = [welcome, levels]
        links = []
        if config.YOUTUBE_URL:
            links.append(f"▶️ [YouTube]({config.YOUTUBE_URL})")
        if config.FACEBOOK_URL:
            links.append(f"📘 [Facebook]({config.FACEBOOK_URL})")
        if links:
            embeds.append(discord.Embed(title=texts.LINKS_TITLE, description="\n".join(links), color=NEON_MAGENTA))
        await self._upsert(state, "welcome", channels["welcome"], embeds=embeds)

        # 3) زر التحقق
        verify = discord.Embed(title=texts.VERIFY_TITLE,
                               description=texts.VERIFY_DESC.format(rules=m["rules"]), color=0x2ECC71)
        await self._upsert(state, "verify", channels["verify"], embeds=[verify], view=VerifyView())

        # 4) لوحة الرتب
        panel = discord.Embed(title=texts.ROLES_TITLE, description=texts.ROLES_DESC.format(link=m["link"]),
                              color=NEON_CYAN)
        await self._upsert(state, "roles", channels["roles"], embeds=[panel], view=RolesView())

        # 5) ربط الحساب
        link = discord.Embed(title=texts.LINK_TITLE, description=texts.LINK_DESC, color=0x3DDC84)
        await self._upsert(state, "link", channels["link"], embeds=[link], view=LinkPanelView())

        # 6) التذاكر
        ticket = discord.Embed(title=texts.TICKET_TITLE, description=texts.TICKET_DESC, color=NEON_MAGENTA)
        await self._upsert(state, "tickets", channels["tickets"], embeds=[ticket], view=TicketPanelView())

    # ================== إعدادات السيرفر ==================
    async def _configure_guild(self, guild: discord.Guild, channels, report):
        kwargs = {
            "verification_level": discord.VerificationLevel.medium,  # الحساب لازم يكون عمره 5 دقايق+
            "default_notifications": discord.NotificationLevel.only_mentions,
            "explicit_content_filter": discord.ContentFilter.all_members,
            "system_channel": channels["logs"],
            "afk_channel": channels["voice_afk"],
            "afk_timeout": 900,
            "reason": "ABOU setup",
        }
        flags = discord.SystemChannelFlags()
        flags.join_notifications = False  # البوت يرحّب بنفسو
        flags.guild_reminder_notifications = False
        kwargs["system_channel_flags"] = flags

        if config.SERVER_NAME and guild.name != config.SERVER_NAME:
            kwargs["name"] = config.SERVER_NAME
        if os.path.exists(config.ICON_PATH):
            with open(config.ICON_PATH, "rb") as f:
                kwargs["icon"] = f.read()
        try:
            await guild.edit(**kwargs)
            report.append("⚙️ إعدادات الأمان، الإشعارات وAFK تضبطو")
        except discord.HTTPException as e:
            log.warning("guild.edit فشل: %s", e)
            report.append("⚠️ ما قدرتش نبدّل بعض إعدادات السيرفر (الأيقونة كبيرة؟)")

    # ================== AutoMod ==================
    async def _ensure_automod(self, guild: discord.Guild, roles, channels, report):
        try:
            existing = await guild.fetch_automod_rules()
        except discord.HTTPException:
            report.append("⚠️ ما قدرتش نقرا قواعد AutoMod")
            return
        names = {r.name for r in existing}
        types = {r.trigger.type for r in existing}
        exempt = [roles["admin"], roles["mod"]]
        alert = discord.AutoModRuleAction(channel_id=channels["logs"].id)

        rules = [
            ("ABOU • روابط الدعوة",
             discord.AutoModTrigger(type=discord.AutoModRuleTriggerType.keyword,
                                    regex_patterns=[r"discord(?:\.gg|(?:app)?\.com/invite)/\S+"]),
             "روابط الدعوة لسيرفرات أخرى ممنوعة هنا."),
            ("ABOU • منشن جماعي",
             discord.AutoModTrigger(type=discord.AutoModRuleTriggerType.mention_spam, mention_limit=5),
             "بزاف منشن في رسالة وحدة."),
            ("ABOU • سبام",
             discord.AutoModTrigger(type=discord.AutoModRuleTriggerType.spam),
             "الرسالة تشبه السبام."),
        ]
        for name, trigger, message in rules:
            if name in names:
                continue
            # ديسكورد يسمح بقاعدة وحدة برك من نوع spam و mention_spam
            if trigger.type in (discord.AutoModRuleTriggerType.spam,
                                discord.AutoModRuleTriggerType.mention_spam) and trigger.type in types:
                continue
            try:
                await guild.create_automod_rule(
                    name=name,
                    event_type=discord.AutoModRuleEventType.message_send,
                    trigger=trigger,
                    actions=[discord.AutoModRuleAction(custom_message=message), alert],
                    enabled=True,
                    exempt_roles=exempt,
                    reason="ABOU setup",
                )
                report.append(f"🛡️ AutoMod: {name}")
            except discord.HTTPException as e:
                log.warning("AutoMod %s فشل: %s", name, e)

    # ================== حذف القنوات الافتراضية ==================
    async def _delete_defaults(self, guild, state, current_channel, report):
        ours = set(state["channels"].values()) | set(state["categories"].values())
        skipped_current = False
        for channel in list(guild.channels):
            if isinstance(channel, discord.CategoryChannel) or channel.id in ours:
                continue
            if channel.name.lower() in DEFAULT_DISCORD_NAMES:
                if current_channel and channel.id == current_channel.id:
                    skipped_current = True
                    continue
                await channel.delete(reason="ABOU setup: default channel")
                report.append(f"🗑️ حذفت: {channel.name}")
        for category in list(guild.categories):
            if category.id in ours or category.channels:
                continue
            if category.name.lower() in DEFAULT_DISCORD_NAMES:
                await category.delete(reason="ABOU setup: default category")
                report.append(f"🗑️ حذفت الفئة: {category.name}")
        if skipped_current:
            report.append("ℹ️ ما حذفتش القناة اللي كتبت فيها الأمر — احذفها بيدك.")



async def setup(bot: commands.Bot):
    await bot.add_cog(SetupCog(bot))
