import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import aiosqlite
import discord
import pytest

import test_fixes  # noqa: F401  sets a test token and temp databases before bot is imported
import allocation_seasons as s
import bot

UTC = timezone.utc
JAN = datetime(2027, 1, 1, 6, tzinfo=UTC)  # midnight in Chicago
FEB = datetime(2027, 2, 1, 6, tzinfo=UTC)
APR = datetime(2027, 4, 1, 5, tzinfo=UTC)  # daylight saving time has started
SECOND = timedelta(seconds=1)


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "allocations.db"
    monkeypatch.setattr(bot, "ALLOCATION_DB_PATH", path)
    asyncio.run(bot.init_allocation_db())
    return path


def log(path, *finds, guild="9"):
    """finds: (user_id, when) or (user_id, when, bottle)"""
    async def run():
        async with aiosqlite.connect(path) as conn:
            for user, when, *bottle in finds:
                await conn.execute(
                    "INSERT INTO allocations (guild_id, channel_id, user_id, username, bottle_name, original_message, "
                    "message_id, created_at, year) VALUES (?, '1', ?, ?, ?, '', '1', ?, ?)",
                    (guild, user, f"User{user}", bottle[0] if bottle else "Stagg", when.isoformat(), bot.allocation_year(when)),
                )
            await conn.commit()

    asyncio.run(run())


def test_seasons_start_in_january_and_turn_over_at_chicago_midnight():
    assert s.current_period(JAN - SECOND) == 2026
    assert s.current_period(JAN) == 202701
    assert s.current_period(FEB - SECOND) == 202701
    assert s.current_period(FEB) == 202702
    assert s.current_period(APR - SECOND) == 202703
    assert s.current_period(APR) == 202704


def test_season_order():
    assert s.next_season(202712) == 202801 and s.previous_period(202801) == 202712
    assert s.previous_period(202702) == 202701 and s.previous_period(202701) == 2026
    assert s.period_name(202701) == "January 2027 Season" and s.period_name(2026) == "2026"


def test_each_find_counts_in_one_season_and_the_whole_year(db):
    log(db, ("1", JAN - SECOND), ("1", JAN), ("1", FEB - SECOND), ("1", FEB - SECOND / 2), ("1", FEB), ("2", FEB + SECOND))
    counts = {p: asyncio.run(bot.allocation_total_count(9, p)) for p in (2026, 202701, 202702, 202703, 2027)}
    assert counts == {2026: 1, 202701: 3, 202702: 2, 202703: 0, 2027: 5}


def test_a_new_season_starts_everyone_at_zero_but_keeps_the_year(db):
    log(db, *[("1", JAN)] * 5, ("2", FEB))
    rank, row, leader = asyncio.run(bot.allocation_rank_context(9, 2, 202702))
    assert (rank, row["total"], leader["user_id"]) == (1, 1, "2")
    assert asyncio.run(bot.allocation_user_stats(9, 1, 202702))[0] == 0

    embed = asyncio.run(bot.allocation_leaderboard_embed(9, 202702))
    board = {field.name: field.value for field in embed.fields}
    assert "February 2027 Season" in embed.title
    assert "User1" not in board["Top Hunters"] and "User1 — 5" in board["2027 So Far (6)"]
    assert "2027 total: 1 (#2)" in asyncio.run(bot.allocation_logged_text(9, 2, 202702))


def test_the_yearly_board_is_unchanged(db):
    log(db, ("1", JAN - SECOND))
    embed = asyncio.run(bot.allocation_leaderboard_embed(9, 2026))
    assert embed.title == "🥃 2026 Allocation Tracker" and len(embed.fields) == 3
    assert "total:" not in asyncio.run(bot.allocation_logged_text(9, 1, 2026))


def test_ties_share_the_crown_and_the_current_season_has_none(db):
    log(db, ("1", JAN), ("2", JAN + SECOND), ("1", FEB), ("2", FEB), ("2", FEB))
    march = datetime(2027, 3, 5, tzinfo=UTC)
    assert asyncio.run(s.crowns(db, 9, 1, march)) == [202701]
    assert asyncio.run(s.crowns(db, 9, 2, march)) == [202701, 202702]
    assert asyncio.run(s.crowns(db, 9, 2, FEB + SECOND)) == [202701]
    assert asyncio.run(s.crowns(db, 9, 3, march)) == []


def test_ranking_ties():
    assert s.rankings([("1", 5), ("2", 5), ("3", 4), ("4", 1)]).splitlines() == [
        "1. <@1>, 5 bottles. Meets expectations.", "1. <@2>, 5 bottles. Meets expectations.",
        "3. <@3>, 4 bottles. Has been spoken to.",
    ]


def memo(db, season):
    embed = asyncio.run(s.season_post(db, 9, season))["embed"]
    assert len(embed) < 6000 and all(len(field.value) <= 1024 for field in embed.fields)
    return embed.title, embed.description, {field.name: field.value for field in embed.fields}


def test_memo_recognizes_the_last_period(db):
    log(db, ("1", JAN - SECOND), ("2", JAN), ("2", JAN, "Weller 12 Year"), ("2", JAN, "Weller 12 Year"), ("3", JAN, "Weller 12 Year"))
    title, text, _ = memo(db, 202701)
    assert title == "MEMO: Hunter of the Year" and "<@1>, who logged 1 bottle in 2026" in text and "monthly reviews" in text

    title, text, fields = memo(db, 202702)
    assert title == "MEMO: Hunter of the Month" and "<@2>, who logged 3 bottles in January 2027" in text
    assert "monthly reviews" not in text
    assert fields["Department output"] == "4 bottles" and fields["Most processed item"] == "Weller 12 Year (3)"
    assert fields["Next review period"].startswith("February 2027 is now open")


def test_memo_for_a_tie_a_quiet_month_and_a_new_year(db):
    log(db, ("1", JAN), ("4", JAN), ("2", datetime(2027, 12, 5, tzinfo=UTC)))
    assert "<@1>, <@4>" in memo(db, 202702)[1]
    assert "plant by the printer" in memo(db, 202704)[1]
    _, text, fields = memo(db, 202801)
    assert "<@2>" in text and "Annual review, 2027" in fields


def test_every_month_has_its_own_reward():
    assert len({s.recognition([("1", 3)], 202700 + month) for month in range(1, 13)}) == 12
    assert len({s.REWARDS[month % len(s.REWARDS)] for month in range(1, 13)}) == 12


def test_monthly_post_goes_out_once_and_retries(db):
    log(db, ("1", JAN - SECOND))
    channel = MagicMock(send=AsyncMock(side_effect=discord.HTTPException(MagicMock(status=500), "oops")))
    channel.name = "💬general"
    guild = MagicMock(id=9, text_channels=[channel], system_channel=None)
    quiet = MagicMock(id=10, text_channels=[channel], system_channel=None)
    fake = MagicMock(guilds=[guild, quiet], allocation_db_path=db)
    fake.wait_until_ready = AsyncMock()
    fake.is_closed.return_value = True

    async def run():
        cog = s.SeasonCog(fake)
        await cog.cog_load()
        ten = JAN + timedelta(hours=10)
        await cog.post_due(ten - SECOND)
        assert channel.send.await_count == 0
        await cog.post_due(ten)
        channel.send.side_effect = None
        await cog.post_due(ten + SECOND)
        assert channel.send.await_count == 2

        again = s.SeasonCog(fake)  # after a restart
        await again.cog_load()
        await again.post_due(ten + timedelta(hours=1))
        await again.post_due(ten + timedelta(days=5))
        assert channel.send.await_count == 2

    asyncio.run(run())


def test_january_closes_the_year_in_the_tracker_channel_once(db, monkeypatch):
    log(db, ("1", JAN - SECOND), ("1", JAN - SECOND, "Weller 12 Year"), ("2", JAN - SECOND), ("2", JAN))
    monkeypatch.setattr(bot, "_allocation_channel_rename_at", {})

    def channel(id, name):
        made = MagicMock(spec=discord.TextChannel, id=id)
        made.name = name
        made.send = AsyncMock(return_value=MagicMock(id=77))
        made.edit = AsyncMock()
        return made

    general, old, tracker = channel(1, "general"), channel(2, "allocation-tracker-old"), channel(3, "🔢allocation-tracker-3")
    guild = MagicMock(id=9, text_channels=[general, old, tracker])
    for each in guild.text_channels:
        each.guild = guild
    fake = MagicMock(guilds=[guild, MagicMock(id=10, text_channels=[general])], allocation_db_path=db)
    fake.wait_until_ready = AsyncMock()
    fake.is_closed.return_value = True
    fake.is_tracker_channel = bot.is_allocation_tracker_channel
    for name in ("allocation_leaderboard_embed", "update_allocation_leaderboard", "update_allocation_channel_name"):
        setattr(fake, name, getattr(bot, name))

    async def run():
        await bot.save_tracker_message_id(9, 3, 2026, 5)
        cog = s.SeasonCog(fake)
        await cog.cog_load()
        ten = JAN + timedelta(hours=10)
        await cog.turn_year(ten - SECOND)
        assert tracker.send.await_count == 0

        tracker.send.side_effect = discord.HTTPException(MagicMock(status=500), "oops")
        await cog.turn_year(ten)
        tracker.send.side_effect = None
        tracker.send.reset_mock()
        await cog.turn_year(ten + timedelta(days=9))  # a late deploy still gets it
        await cog.turn_year(ten + timedelta(days=10))
        await cog.turn_year(FEB + timedelta(hours=10))

    asyncio.run(run())
    assert tracker.send.await_count == 2  # the post, then the January board
    closing, opening = tracker.send.await_args_list[0].kwargs["embeds"]
    assert closing.title.startswith("🏁 2026 Is Closed") and "<@1> takes the year with **2 bottles**" in closing.description
    assert "3 bottles from 2 hunters" in closing.description
    assert [field.name for field in closing.fields] == ["Top Hunters", "Top Bottles"]
    assert opening.title == "🥃 2027 Is Open"
    assert "January 2027 Season" in tracker.send.await_args_list[1].kwargs["embed"].title
    tracker.edit.assert_awaited_once_with(name="🔢allocation-tracker-1")
    general.send.assert_not_awaited()
    old.send.assert_not_awaited()


def test_board_choice():
    assert bot.allocation_period_choice(None, None, JAN) == 202701
    assert bot.allocation_period_choice(2026, None, JAN) == 2026
    assert bot.allocation_period_choice(None, "last", FEB) == 202701
    assert bot.allocation_period_choice(None, None, JAN - SECOND) == 2026
    assert bot.allocation_period_choice(None, "last", JAN - SECOND) == 2025


def test_old_and_new_leaderboard_buttons_both_work():
    pattern = bot.AllocationLeaderboardButton.__discord_ui_compiled_template__
    assert pattern.fullmatch("alloc_leaderboard:2026")["year"] == "2026"
    assert pattern.fullmatch("alloc_leaderboard:202701")["year"] == "202701"


def test_confirming_a_find_uses_the_season(db, monkeypatch):
    log(db, ("7", JAN))
    monkeypatch.setattr(bot.seasons, "current_period", lambda now=None: 202701)
    monkeypatch.setattr(bot, "claim_and_save_allocation", AsyncMock(return_value=("saved", {"bottle_name": "Stagg"})))
    monkeypatch.setattr(bot.bot, "dispatch", MagicMock())
    interaction = MagicMock()
    interaction.guild.id, interaction.user.id = 9, 7
    interaction.response.edit_message = AsyncMock()
    asyncio.run(bot.AllocationConfirmButton("ab").callback(interaction))
    sent = interaction.response.edit_message.call_args.kwargs
    assert "January 2027 Season" in sent["content"]
    assert sent["view"].children[0].custom_id == "alloc_leaderboard:202701"


def test_module_is_in_the_docker_image():
    assert "allocation_seasons.py" in (Path(bot.__file__).parent / "Dockerfile").read_text()
