# -*- coding: utf-8 -*-
"""
cogs/youtube_cog.py — تنبيه تلقائي بكل فيديو جديد في قناة اليوتيوب.
يستعمل RSS العمومي تاع يوتيوب (بلا API key).
يخدم غير إذا حطيت YOUTUBE_CHANNEL_ID في .env
"""
import logging
import xml.etree.ElementTree as ET

import aiohttp
import discord
from discord.ext import commands, tasks

import config
import storage
import texts

log = logging.getLogger("abou.youtube")
NS = {"atom": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}


def parse_feed(xml_text: str) -> list[dict]:
    """يرجع الفيديوهات من الأحدث للأقدم: [{id, title, url}]"""
    root = ET.fromstring(xml_text)
    videos = []
    for entry in root.findall("atom:entry", NS):
        vid = entry.findtext("yt:videoId", default="", namespaces=NS)
        title = entry.findtext("atom:title", default="", namespaces=NS)
        link = entry.find("atom:link", NS)
        url = link.get("href") if link is not None else f"https://youtu.be/{vid}"
        if vid:
            videos.append({"id": vid, "title": title, "url": url})
    return videos


class YouTubeCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.check_feed.change_interval(minutes=max(5, config.YOUTUBE_CHECK_MINUTES))
        self.check_feed.start()

    def cog_unload(self):
        self.check_feed.cancel()

    @tasks.loop(minutes=15)
    async def check_feed(self):
        url = f"https://www.youtube.com/feeds/videos.xml?channel_id={config.YOUTUBE_CHANNEL_ID}"
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
                async with s.get(url) as resp:
                    resp.raise_for_status()
                    videos = parse_feed(await resp.text())
        except Exception as e:
            log.warning("قراءة RSS فشلت: %s", e)
            return
        if not videos:
            return

        last_id = storage.load().get("last_video_id")
        if last_id is None:
            # أول تشغيل: نحفظو آخر فيديو بلا ما ننشرو (باش ما نفلودوش القناة)
            storage.set_value("last_video_id", videos[0]["id"])
            log.info("يوتيوب: أول تشغيل، آخر فيديو = %s", videos[0]["id"])
            return

        new = []
        for v in videos:
            if v["id"] == last_id:
                break
            new.append(v)
        if not new:
            return
        new = list(reversed(new[:5]))  # من الأقدم للأحدث، 5 على الأكثر

        for guild in self.bot.guilds:
            channel_id = storage.get_id("channels", "videos")
            channel = guild.get_channel(channel_id) if channel_id else None
            if channel is None:
                continue
            ping_id = storage.get_id("roles", "ping_videos")
            ping = f"<@&{ping_id}>" if ping_id else ""
            for v in new:
                try:
                    await channel.send(
                        texts.YT_NEW_VIDEO.format(ping=ping, title=v["title"], url=v["url"]),
                        allowed_mentions=discord.AllowedMentions(roles=True))
                except discord.HTTPException as e:
                    log.warning("ما قدرتش ننشر الفيديو: %s", e)
                    continue
                await self.bot.notify("video", f"🎥 تنشر في ديسكورد: **{v['title']}**")
        storage.set_value("last_video_id", videos[0]["id"])

    @check_feed.before_loop
    async def _wait_ready(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    if not config.YOUTUBE_CHANNEL_ID:
        log.info("YOUTUBE_CHANNEL_ID فارغ — تنبيهات اليوتيوب متوقفة")
        return
    await bot.add_cog(YouTubeCog(bot))
