# -*- coding: utf-8 -*-
"""helpers.py — دوال صغيرة مشتركة بين الـ cogs."""
import discord

import storage

MEDALS = ["🥇", "🥈", "🥉"]


def medal(i: int) -> str:
    """i يبدا من 0."""
    return MEDALS[i] if i < 3 else f"`{i + 1}.`"


def get_channel(guild: discord.Guild, key: str):
    channel_id = storage.get_id("channels", key)
    return guild.get_channel(channel_id) if channel_id else None


async def upsert_message(key: str, channel: discord.abc.Messageable, *, content=None, embeds=None, view=None):
    """يعدّل رسالة محفوظة بالـ key، وإلا يبعث وحدة جديدة ويحفظها."""
    ref = storage.load()["messages"].get(key)
    if ref and ref[0] == channel.id:
        try:
            msg = await channel.fetch_message(ref[1])
            await msg.edit(content=content, embeds=embeds or [], view=view)
            return msg
        except discord.NotFound:
            pass
    msg = await channel.send(content=content, embeds=embeds or [], view=view)

    def _save(data):
        data["messages"][key] = [channel.id, msg.id]
    storage.mutate(_save)
    return msg
