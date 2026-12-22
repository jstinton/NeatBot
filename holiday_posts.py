"""Automatic holiday posts, on Chicago time. Mods can check them with /holiday-preview."""
import asyncio
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import commands


CHICAGO = ZoneInfo("America/Chicago")
ASSETS = Path(__file__).parent / "assets"
HOLIDAY_CHANNEL_ID = (os.getenv("HOLIDAY_CHANNEL_ID") or "").strip()
# Remembers what was posted, so a restart on the day does not post it twice.
STATE_PATH = Path(
    os.getenv(
        "HOLIDAY_STATE_PATH",
        "/data/holiday_posts.json" if Path("/data").exists() else Path(__file__).parent / "holiday_posts.json",
    )
)
MAX_SLEEP_SECONDS = 300
RETRY_SECONDS = 30


def christmas_post(year: int):
    tree = "\n".join([
        "⬛⬛⬛⬛🌟⬛⬛⬛⬛",
        "⬛⬛⬛⬛🎄⬛⬛⬛⬛",
        "⬛⬛⬛🎄🔴🎄⬛⬛⬛",
        "⬛⬛🎄🥃🎄🟡🎄⬛⬛",
        "⬛🎄🔵🎄🥃🎄🔴🎄⬛",
        "🎄🟡🎄🥃🎄🔵🎄🥃🎄",
        "⬛⬛⬛⬛🟫⬛⬛⬛⬛",
        "🎁🎁🎁🥃🟫🥃🎁🎁🎁",
    ])
    hello = discord.Embed(
        title="🎅🎄✨ MERRY CHRISTMAS, YOU MAGNIFICENT TATERS! ✨🎄🤶",
        description=(
            "🔔 **HO! HO! HO-LY SMOKES, IT'S CHRISTMAS!** 🔔\n\n"
            "Santa came down the rickhouse chimney at 3 AM smelling like charred oak and "
            "brown sugar. He skipped the milk. He skipped the cookies. He looked at your "
            "bar, whispered *\"nice shelf,\"* and shed a single barrel-proof tear. 🥹🥃\n\n"
            "Rudolph's nose? **Red wax.** 🔴\nThe sleigh? **Fully allocated.** 🛷\n"
            "The naughty list? **Everyone who paid triple secondary.** 📜"
        ),
        color=discord.Color.from_str("#C8102E"),
    )
    hello.set_image(url="attachment://christmas.gif")
    song = discord.Embed(
        title="🎶 The Twelve Pours of Christmas 🎶",
        description=(
            "*On the twelfth day of Christmas, my store guy sold to me…*\n\n"
            "🥁 **Twelve** taters tapping\n🎺 **Eleven** raffles rigging\n"
            "🕺 **Ten** lords a-sipping\n💃 **Nine** neat pours dancing\n"
            "🥛 **Eight** maids a-mashing\n🦢 **Seven** Staggs a-swimming\n"
            "🪿 **Six** geese a-proofing\n"
            "💍 ✨ **FIIIIIVE GOLDEN WAX TOPS!** ✨ 💍\n"
            "📞 **Four** calling stores\n🐔 **Three** French oak finishes\n"
            "🕊️ **Two** turtle dusties\n🍐 …and a **Pappy in a pear tree!** 🌳"
        ),
        color=discord.Color.from_str("#0B6E3B"),
    )
    toast = discord.Embed(
        title="🌟 Behold: The Bourbon Tree 🌟",
        description=(
            f"{tree}\n\n"
            "May your pours be heavy, your corks never crumble, and every box under the tree "
            "be *suspiciously bottle-shaped*. 🎁🍾\n\n"
            "Open the good one today. Share it with somebody you love. That's what it's for. ❤️\n\n"
            "**Merry Christmas from NeatBot and the whole Royal House of Juice!** 👑🥃🎄"
        ),
        color=discord.Color.from_str("#C9973A"),
    )
    toast.set_footer(text="🎅 Sip slow, stay merry, and let somebody else drive the sleigh.")
    return "❄️🎄🎁🥃🎅🔔 **IT'S CHRIIIIISTMAAAAAS!** 🔔🎅🥃🎁🎄❄️", [hello, song, toast], "christmas.gif"


def new_year_post(year: int):
    embed = discord.Embed(
        title=f"🎆🎇 HAPPY NEW YEAR! WELCOME TO {year}! 🎇🎆",
        description=(
            "💥 **BOOM!** 🎆 **CRACKLE!** 🎇 **POP!** 🍾\n\n"
            f"That's it! {year - 1} is a dead bottle. 🫗 Rinse the glass, crack the wax, and pour the "
            f"first dram of **{year}**! 🥃✨\n\n"
            "**Official New Year's resolutions:**\n"
            "🥇 Open the bottles. All of them.\n"
            "🥈 Never pay secondary again *(void after January 2)*\n"
            "🥉 Tell your spouse the real number *(optional)*\n\n"
            "To full glasses, honest flips, and MSRP miracles. **CHEERS, you beautiful taters!** 🥂🎉"
        ),
        color=discord.Color.from_str("#FFD24A"),
    )
    embed.set_image(url="attachment://new-year.gif")
    embed.set_footer(text="🎆 Happy New Year from NeatBot. Get home safe tonight.")
    return f"🎆🎇🎆 **3… 2… 1… HAPPY {year}!** 🎆🎇🎆", [embed], "new-year.gif"


def repeal_day_post(year: int):
    embed = discord.Embed(
        title="📰🥃 EXTRA! EXTRA! PROHIBITION IS OVER! 🥃📰",
        description=(
            f"On **December 5, 1933**, America admitted it had made a terrible mistake. That was "
            f"**{year - 1933} years ago today**, and we've been making up for lost time ever since.\n\n"
            "🚪 The secret knock is no longer required.\n"
            "🛁 Please stop using the bathtub.\n"
            "🕵️ You may now say \"bourbon\" at full volume.\n\n"
            "Pour one for everybody who had to settle for \"medicinal purposes.\" **Happy Repeal Day!** 🎉"
        ),
        color=discord.Color.from_str("#C9973A"),
    )
    return "🔔 **Repeal Day!** 🔔", [embed], None


def bourbon_day_post(year: int):
    embed = discord.Embed(
        title="🌽🥃 HAPPY NATIONAL BOURBON DAY! 🥃🌽",
        description=(
            "Today we honor America's native spirit: at least **51% corn**, new charred oak, and "
            "**100% of your disposable income**.\n\n"
            "**How to celebrate:**\n"
            "1️⃣ Pour something you love.\n"
            "2️⃣ Call exactly one person \"tater\" with affection.\n"
            "3️⃣ Do not explain mash bills to anyone who didn't ask.\n\n"
            "So… **what's in your glass?** 👇"
        ),
        color=discord.Color.from_str("#C9973A"),
    )
    return "🎉 **It's our day, taters!** 🎉", [embed], None


# key: (month, day, hour in Chicago, how late a missed post may still go out, builder)
HOLIDAYS = {
    "christmas": (12, 25, 8, timedelta(hours=12), christmas_post),
    "new-year": (1, 1, 0, timedelta(hours=2), new_year_post),
    "repeal-day": (12, 5, 17, timedelta(hours=5), repeal_day_post),
    "bourbon-day": (6, 14, 12, timedelta(hours=8), bourbon_day_post),
}


def due_time(key: str, year: int):
    month, day, hour, _, _ = HOLIDAYS[key]
    return datetime(year, month, day, hour, tzinfo=CHICAGO).astimezone(timezone.utc)


def due_posts(now: datetime):
    year = now.astimezone(CHICAGO).year
    return [
        (key, year) for key in HOLIDAYS
        if due_time(key, year) <= now < due_time(key, year) + HOLIDAYS[key][3]
    ]


def seconds_until_next(now: datetime):
    year = now.astimezone(CHICAGO).year
    upcoming = [due_time(key, y) for key in HOLIDAYS for y in (year, year + 1)]
    return min((when - now).total_seconds() for when in upcoming if when > now)


def post_channel(guild: discord.Guild):
    def usable(channel):
        allowed = channel.permissions_for(guild.me)
        return allowed.view_channel and allowed.send_messages and allowed.embed_links and allowed.attach_files

    if HOLIDAY_CHANNEL_ID.isdigit():
        channel = guild.get_channel(int(HOLIDAY_CHANNEL_ID))

        if channel and usable(channel):
            return channel

    # Exactly "general" once emoji and punctuation are gone, so "💬general" fits but "general-barrel-picks" does not.
    named = [channel for channel in guild.text_channels if re.sub(r"[^a-z0-9]", "", channel.name.lower()) == "general"]

    for channel in [*named, guild.system_channel]:
        if channel and usable(channel):
            return channel

    return None


class HolidayCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.task: Optional[asyncio.Task] = None
        self.posted = self.load_posted()

    def load_posted(self):
        try:
            return set(json.loads(STATE_PATH.read_text()))
        except (OSError, ValueError, TypeError):
            return set()

    def mark_posted(self, mark: str):
        self.posted.add(mark)

        try:
            STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = STATE_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(sorted(self.posted)))
            tmp.replace(STATE_PATH)
        except OSError as error:
            print(f"Could not save holiday post state: {error}")

    async def cog_load(self):
        self.task = asyncio.create_task(self.loop())

    async def cog_unload(self):
        if self.task:
            self.task.cancel()

    @staticmethod
    def message(key: str, year: int):
        content, embeds, image = HOLIDAYS[key][4](year)
        message = {"content": content, "embeds": embeds}

        if image:
            message["file"] = discord.File(ASSETS / image, filename=image)

        return message

    async def post_due(self, now: datetime):
        """Post whatever is due. Returns False if something should be retried."""
        finished = True

        for key, year in due_posts(now):
            for guild in self.bot.guilds:
                mark = f"{key}:{year}:{guild.id}"

                if mark in self.posted:
                    continue

                channel = post_channel(guild)

                if not channel:
                    print(f"No channel for the {key} post in {guild.name}. Set HOLIDAY_CHANNEL_ID.")
                    finished = False
                    continue

                try:
                    await channel.send(**self.message(key, year))
                except (discord.HTTPException, OSError) as error:
                    print(f"The {key} post failed in {guild.name}: {error}")
                    finished = False
                    continue

                self.mark_posted(mark)

        return finished

    async def loop(self):
        await self.bot.wait_until_ready()

        for guild in self.bot.guilds:
            channel = post_channel(guild)
            print(f"Holiday posts in {guild.name} go to: {'#' + channel.name if channel else 'NOWHERE, set HOLIDAY_CHANNEL_ID'}")

        while not self.bot.is_closed():
            finished = False

            try:
                finished = await self.post_due(datetime.now(timezone.utc))
            except Exception as error:
                print(f"Holiday post loop failed: {error!r}")

            wait = min(seconds_until_next(datetime.now(timezone.utc)), MAX_SLEEP_SECONDS if finished else RETRY_SECONDS)
            await asyncio.sleep(wait + 0.05)

    @app_commands.command(name="holiday-preview", description="Mods: privately preview an automatic holiday post.")
    @app_commands.choices(holiday=[
        app_commands.Choice(name="Christmas", value="christmas"),
        app_commands.Choice(name="New Year fireworks", value="new-year"),
        app_commands.Choice(name="Repeal Day", value="repeal-day"),
        app_commands.Choice(name="National Bourbon Day", value="bourbon-day"),
    ])
    @app_commands.default_permissions(manage_guild=True)
    async def holiday_preview(self, interaction: discord.Interaction, holiday: str):
        if not interaction.guild or not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("Only mods can preview holiday posts.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        now = datetime.now(timezone.utc)
        year = now.astimezone(CHICAGO).year

        if due_time(holiday, year) <= now:
            year += 1

        channel = post_channel(interaction.guild)
        where = channel.mention if channel else "**nowhere yet (set `HOLIDAY_CHANNEL_ID`)**"
        await interaction.followup.send(**self.message(holiday, year), ephemeral=True)
        await interaction.followup.send(
            f"This posts in {where} on {discord.utils.format_dt(due_time(holiday, year), 'F')}.", ephemeral=True
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(HolidayCog(bot))
