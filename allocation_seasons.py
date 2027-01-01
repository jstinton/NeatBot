"""Monthly allocation seasons: a fresh leaderboard on the 1st, and a very dry memo about last month's winner.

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
GRAY = "#8A8D91"
REVIEWS = ("Meets expectations.", "Approaching expectations.", "Has been spoken to.")
# One per month, so nobody sees the same reward twice in a year.
REWARDS = (
    "A certificate has been printed. The printer was low on toner, so parts of it are implied.",
    "They have been awarded the good parking spot. It is currently being used for storage.",
    "Their photo will be displayed in the break room, facing the wall, until a frame arrives.",
    "They may leave 15 minutes early on Friday, provided they arrive 15 minutes early on Friday.",
    "There is a sheet cake in the conference room. It is left over from someone else's retirement.",
    "They have been given a second monitor. It does not turn on, but it does show initiative.",
    "A gift card was approved. It has a balance of $3.12 and we are told it still works.",
    "They have been selected to lead a new committee. This is the reward.",
    "Their chair will be replaced with a chair from the other conference room.",
    "They will receive a branded lanyard. Previous winners are asked to return theirs.",
    "A round of applause was scheduled, but the room was double-booked.",
    "They have been added to an additional weekly meeting in recognition of their efforts.",
)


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


def bottles(count: int):
    return f"{count} bottle{'' if count == 1 else 's'}"


def short_name(period: int):
    return period_name(period).replace(" Season", "")


def rankings(rows):
    lines = []

    for user_id, total in rows:
        place = sum(other > total for _, other in rows)  # ties share a place

        if place > 2 or len(lines) == 10:
            break

        lines.append(f"{place + 1}. <@{user_id}>, {bottles(total)}. {REVIEWS[place]}")

    return "\n".join(lines)


def recognition(rows, period: int):
    """The award paragraph. It should read like nobody wanted to write it."""
    when = short_name(period)

    if not rows:
        return (
            f"No bottles were logged in {when}. The award therefore goes to the plant by the printer, "
            "which also logged no bottles but had better attendance."
        )

    winners = champions(rows)
    total = bottles(rows[0][1])

    if len(winners) > 1:
        names = ", ".join(f"<@{user_id}>" for user_id in winners[:5])
        return (
            f"The following hunters each logged {total} in {when}: {names}.\n\n"
            "The budget allowed for one certificate. Please work out a schedule."
        )

    return (
        f"Management would like to recognize <@{winners[0]}>, who logged {total} in {when}. "
        f"This was sufficient.\n\n{REWARDS[period % 100 % len(REWARDS)]}"
    )


async def season_post(db_path, guild_id: int, season: int):
    """The memo that names last month's winner and opens the new season."""
    last = previous_period(season)
    rows = await standings(db_path, guild_id, last)
    award = "Hunter of the Month" if is_season(last) else "Hunter of the Year"
    lines = [
        "**TO:** All hunters",
        "**FROM:** NeatBot, Allocation Performance Management",
        f"**RE:** {award}, {short_name(last)}",
        "",
        recognition(rows, last),
    ]

    if season == FIRST_SEASON:
        lines += [
            "",
            "Separately, the allocation tracker is moving to monthly reviews, effective today. Totals return to zero "
            "on the 1st, and one hunter will be recognized each month. Yearly totals are still being kept. "
            "There was a meeting about this. You were optional.",
        ]

    embed = discord.Embed(title=f"MEMO: {award}", description="\n".join(lines), color=discord.Color.from_str(GRAY))

    if rows:
        item, count = await top_bottle(db_path, guild_id, last)
        embed.add_field(name="Performance rankings", value=rankings(rows), inline=False)
        embed.add_field(name="Department output", value=bottles(sum(total for _, total in rows)), inline=True)
        embed.add_field(name="Most processed item", value=f"{item} ({count})", inline=True)

    if season % 100 == 1 and season != FIRST_SEASON:
        year = season // 100 - 1
        year_rows = await standings(db_path, guild_id, year)

        if year_rows:
            embed.add_field(name=f"Annual review, {year}", value=rankings(year_rows), inline=False)

    embed.add_field(
        name="Next review period",
        value=f"{short_name(season)} is now open. All totals are zero. This is not a reflection of your value.",
        inline=False,
    )
    embed.set_footer(text="This memo was sent to everyone. Please do not reply all.")
    return {"content": f"Please see the attached memo regarding {award}.", "embed": embed}


def final_standings(board: discord.Embed, rows, year: int):
    """Turns the yearly leaderboard into the post that closes the year."""
    winners = champions(rows)
    names = ", ".join(f"<@{user_id}>" for user_id in winners[:5])
    verb = "tie for the year" if len(winners) > 1 else "takes the year"
    board.title = f"🏁 {year} Is Closed: Final Standings"
    board.description = (
        f"👑 {names} {verb} with **{bottles(rows[0][1])}**.\n\n"
        f"**Server Total:** {bottles(sum(total for _, total in rows))} from "
        f"{len(rows)} hunter{'' if len(rows) == 1 else 's'}"
    )
    latest = next((i for i, field in enumerate(board.fields) if field.name == "Latest Allocations"), None)

    if latest is not None:
        board.remove_field(latest)

    board.set_footer(text=f"Every {year} bottle is saved. See it any time with /alloc-leaderboard year:{year}")
    return board


def kickoff(year: int):
    return discord.Embed(
        title=f"🥃 {year} Is Open",
        description=(
            f"The {year} count started at zero on January 1. Post your bottle here and hit Confirm, same as always.\n\n"
            "**Monthly seasons:** the board starts over on the 1st, and each month's top hunter earns a crown.\n"
            f"**The long game:** every bottle also counts toward the {year} total.\n\n"
            "Happy hunting."
        ),
        color=discord.Color.from_str("#C9973A"),
    )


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

    async def tracker_channel(self, guild):
        """The tracker channel, preferring the one that last had a leaderboard."""
        usable = []

        for channel in guild.text_channels:
            allowed = channel.permissions_for(guild.me)

            if self.bot.is_tracker_channel(channel) and (
                allowed.view_channel and allowed.send_messages and allowed.embed_links
            ):
                usable.append(channel)

        async with aiosqlite.connect(self.bot.allocation_db_path) as db:
            cursor = await db.execute(
                "SELECT channel_id FROM allocation_tracker_state WHERE guild_id = ? ORDER BY updated_at DESC",
                (str(guild.id),),
            )
            recent = [row[0] for row in await cursor.fetchall()]

        for channel_id in recent:
            for channel in usable:
                if str(channel.id) == channel_id:
                    return channel

        return usable[0] if usable else None

    async def turn_year(self, now: datetime):
        """In January, close last year and open the new one in the tracker channel, once."""
        season = month_of(now)
        year = season // 100

        if season < FIRST_SEASON or season % 100 != 1 or now < season_start(season, POST_HOUR):
            return

        db_path = self.bot.allocation_db_path

        for guild in self.bot.guilds:
            # Saved under the year (2027), so it can't collide with the monthly memo (202701).
            key = (str(guild.id), year)

            async with aiosqlite.connect(db_path) as db:
                cursor = await db.execute("SELECT 1 FROM allocation_season_posts WHERE guild_id = ? AND season = ?", key)
                posted = await cursor.fetchone()

            rows = [] if posted else await standings(db_path, guild.id, year - 1)

            if not rows:
                continue

            channel = await self.tracker_channel(guild)

            if not channel:
                print(f"No usable allocation tracker channel for the {year} kickoff in {guild.name}.")
                continue

            closing = final_standings(await self.bot.allocation_leaderboard_embed(guild.id, year - 1), rows, year - 1)

            try:
                await channel.send(embeds=[closing, kickoff(year)])
            except discord.HTTPException as error:
                print(f"The {year} allocation kickoff failed in {guild.name}: {error}")
                continue

            # Saved before the board and the channel name, so trouble with those can't post it twice.
            async with aiosqlite.connect(db_path) as db:
                await db.execute("INSERT OR IGNORE INTO allocation_season_posts VALUES (?, ?)", key)
                await db.commit()

            try:
                await self.bot.update_allocation_leaderboard(channel, season)
            except discord.HTTPException as error:
                print(f"The {year} leaderboard failed in {guild.name}: {error}")

            await self.bot.update_allocation_channel_name(channel, guild.id, year)

    async def uses_tracker(self, guild_id: int):
        async with aiosqlite.connect(self.bot.allocation_db_path) as db:
            cursor = await db.execute("SELECT 1 FROM allocations WHERE guild_id = ? LIMIT 1", (str(guild_id),))
            return await cursor.fetchone() is not None

    async def loop(self):
        await self.bot.wait_until_ready()

        while not self.bot.is_closed():
            for job in (self.post_due, self.turn_year):
                try:
                    await job(datetime.now(timezone.utc))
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
