"""Monthly allocation seasons: a fresh leaderboard on the 1st, with a crown for last month's winner.

Nothing is reset or deleted. A season is only a date range over the same allocation records.
A period is a year (2026) or a month (202701).
"""
import asyncio
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from holiday_posts import post_channel

CHICAGO = ZoneInfo("America/Chicago")
FIRST_SEASON = 202701  # before this, the tracker runs on the yearly board alone
POST_HOUR = 10
LATEST_POST = timedelta(days=3)  # how late a missed post may still go out
CHECK_SECONDS = 300
GOLD = "#C9973A"
MEDALS = ("🥇", "🥈", "🥉")


def is_season(period: int):
    return period > 9999


def month_of(when: datetime):
    local = when.astimezone(CHICAGO)
    return local.year * 100 + local.month


def current_period(when: Optional[datetime] = None):
    """This month's season, or the year if seasons haven't started yet."""
    month = month_of(when or datetime.now(timezone.utc))
    return month if month >= FIRST_SEASON else month // 100


def next_season(season: int):
    return season + 1 if season % 100 < 12 else season + 89


def previous_period(season: int):
    if season <= FIRST_SEASON:
        return season // 100 - 1

    return season - 1 if season % 100 > 1 else season - 89


def season_start(season: int, hour: int = 0):
    return datetime(season // 100, season % 100, 1, hour, tzinfo=CHICAGO).astimezone(timezone.utc)


def period_name(period: int):
    return f"{datetime(period // 100, period % 100, 1):%B %Y} Season" if is_season(period) else str(period)


def period_filter(period: int):
    """SQL condition and values that pick one period's allocations."""
    if not is_season(period):
        return "year = ?", (period,)

    # created_at is always saved in UTC in one format, so it compares correctly as text.
    return "created_at >= ? AND created_at < ?", (
        season_start(period).isoformat(), season_start(next_season(period)).isoformat()
    )


async def standings(db_path, guild_id: int, period: int):
    """[(user_id, total)], best first."""
    where, values = period_filter(period)

    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute(
            f"SELECT user_id, COUNT(*) AS total FROM allocations WHERE guild_id = ? AND {where} "
            "GROUP BY user_id ORDER BY total DESC, MAX(id)",
            (str(guild_id), *values),
        )
        return [(row[0], row[1]) for row in await cursor.fetchall()]


async def top_bottle(db_path, guild_id: int, period: int):
    where, values = period_filter(period)

    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute(
            f"SELECT bottle_name, COUNT(*) AS total FROM allocations WHERE guild_id = ? AND {where} "
            "GROUP BY bottle_name ORDER BY total DESC, bottle_name LIMIT 1",
            (str(guild_id), *values),
        )
        return await cursor.fetchone()


def champions(rows):
    """Everyone tied for first."""
    return [user_id for user_id, total in rows if total == rows[0][1]]


async def crowns(db_path, guild_id: int, user_id: int, now: Optional[datetime] = None):
    """Finished seasons this member won, oldest first."""
    won, season, current = [], FIRST_SEASON, current_period(now)

    while season < current:
        rows = await standings(db_path, guild_id, season)

        if rows and str(user_id) in champions(rows):
            won.append(season)

        season = next_season(season)

    return won


def podium(rows):
    lines = []

    for user_id, total in rows:
        place = sum(other > total for _, other in rows)  # ties share a place

        if place > 2 or len(lines) == 10:
            break

        lines.append(f"{MEDALS[place]} <@{user_id}> with **{total}**")

    return "\n".join(lines)


async def season_post(db_path, guild_id: int, season: int):
    """The post that opens a season and crowns the winner of the one before."""
    last = previous_period(season)
    rows = await standings(db_path, guild_id, last)
    embed = discord.Embed(color=discord.Color.from_str(GOLD))

    if season == FIRST_SEASON:
        embed.title = "🏁🥃 ALLOCATION SEASONS START TODAY! 🥃🏁"
        intro = (
            "The allocation tracker now runs in **monthly seasons**. Everybody starts at zero on the 1st, "
            "and whoever logs the most bottles that month wears the crown. 👑\n\n"
            "Yearly totals still count too, so no bottle goes to waste."
        )
    else:
        embed.title = f"👑🥃 {period_name(season).upper()} IS OPEN! 🥃👑"
        intro = "The board is wiped, the crown is up for grabs, and everybody's back to zero. **Go get it.**"

    embed.description = intro

    if rows:
        winners = champions(rows)
        crowned = " and ".join(f"<@{user_id}>" for user_id in winners[:5])
        title = "champion" if len(winners) == 1 else "co-champions"
        embed.add_field(
            name=f"🏆 {period_name(last)} {title}",
            value=f"{crowned}! Please bow, or at least offer a pour.\n\n{podium(rows)}",
            inline=False,
        )
        total = sum(count for _, count in rows)
        bottle = await top_bottle(db_path, guild_id, last)
        embed.add_field(name="📦 Server haul", value=f"{total} bottle{'s' if total != 1 else ''}", inline=True)
        embed.add_field(name="❤️ Most logged", value=f"{bottle[0]} ×{bottle[1]}", inline=True)

    if season % 100 == 1 and season != FIRST_SEASON:
        year = season // 100 - 1
        year_rows = await standings(db_path, guild_id, year)

        if year_rows:
            embed.add_field(name=f"🎖️ {year} yearly podium", value=podium(year_rows), inline=False)

    embed.set_footer(text="Post a bottle in the allocation tracker or use /alloc-add to get on the board.")
    return {"content": f"🥃 **The {period_name(season)} is open!**", "embed": embed}


class SeasonCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.task: Optional[asyncio.Task] = None

    async def cog_load(self):
        async with aiosqlite.connect(self.bot.allocation_db_path) as db:
            await db.execute(
                "CREATE TABLE IF NOT EXISTS allocation_season_posts "
                "(guild_id TEXT NOT NULL, season INTEGER NOT NULL, PRIMARY KEY (guild_id, season))"
            )
            await db.commit()

        self.task = asyncio.create_task(self.loop())

    async def cog_unload(self):
        if self.task:
            self.task.cancel()

    async def post_due(self, now: datetime):
        season = month_of(now)
        due = season_start(season, POST_HOUR)

        if season < FIRST_SEASON or not due <= now < due + LATEST_POST:
            return

        db_path = self.bot.allocation_db_path

        for guild in self.bot.guilds:
            key = (str(guild.id), season)

            async with aiosqlite.connect(db_path) as db:
                cursor = await db.execute("SELECT 1 FROM allocation_season_posts WHERE guild_id = ? AND season = ?", key)
                posted = await cursor.fetchone()

            # A server that has never logged a bottle doesn't need to hear about seasons.
            if posted or not await self.uses_tracker(guild.id):
                continue

            channel = post_channel(guild)

            if not channel:
                print(f"No channel for the allocation season post in {guild.name}. Set HOLIDAY_CHANNEL_ID.")
                continue

            try:
                await channel.send(**await season_post(db_path, guild.id, season))
            except discord.HTTPException as error:
                print(f"The allocation season post failed in {guild.name}: {error}")
                continue

            async with aiosqlite.connect(db_path) as db:
                await db.execute("INSERT OR IGNORE INTO allocation_season_posts VALUES (?, ?)", key)
                await db.commit()

    async def uses_tracker(self, guild_id: int):
        async with aiosqlite.connect(self.bot.allocation_db_path) as db:
            cursor = await db.execute("SELECT 1 FROM allocations WHERE guild_id = ? LIMIT 1", (str(guild_id),))
            return await cursor.fetchone() is not None

    async def loop(self):
        await self.bot.wait_until_ready()

        while not self.bot.is_closed():
            try:
                await self.post_due(datetime.now(timezone.utc))
            except Exception as error:
                print(f"Allocation season loop failed: {error!r}")

            await asyncio.sleep(CHECK_SECONDS)

    @app_commands.command(name="season-preview", description="Mods: privately preview the next allocation season post.")
    @app_commands.default_permissions(manage_guild=True)
    async def season_preview(self, interaction: discord.Interaction):
        if not interaction.guild or not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("Only mods can preview the season post.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        now = datetime.now(timezone.utc)
        season = max(month_of(now), FIRST_SEASON)

        if season_start(season, POST_HOUR) <= now:
            season = next_season(season)

        channel = post_channel(interaction.guild)
        where = channel.mention if channel else "**nowhere yet (set `HOLIDAY_CHANNEL_ID`)**"
        await interaction.followup.send(
            **await season_post(self.bot.allocation_db_path, interaction.guild.id, season), ephemeral=True
        )
        await interaction.followup.send(
            f"This posts in {where} on {discord.utils.format_dt(season_start(season, POST_HOUR), 'F')}, "
            "with the standings as they are then.",
            ephemeral=True,
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(SeasonCog(bot))
