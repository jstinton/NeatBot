"""Offline tests: no Discord connection, no real token, databases in a temp folder.

Run with: pip install -r requirements-dev.txt && python -m pytest
"""
import asyncio
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

TMP = Path(tempfile.mkdtemp())
os.environ.update(
    DISCORD_TOKEN="test",
    ALLOCATION_DB_PATH=str(TMP / "allocations.db"),
    JUICETRIP_DB_PATH=str(TMP / "trips.db"),
    REFERRAL_DB_PATH=str(TMP / "referrals.db"),
    COMMUNITY_BOTTLES_PATH=str(TMP / "community.json"),
    BOTTLE_SUBMISSIONS_PATH=str(TMP / "submissions.json"),
    BEARS_LAST_GAME_PATH=str(TMP / "bears.json"),
    VOTES_DIR=str(TMP),
)
sys.path.insert(0, str(Path(__file__).parent.parent))

import aiosqlite  # noqa: E402
import discord  # noqa: E402
from aiohttp import web  # noqa: E402

import bot  # noqa: E402
import group_trip  # noqa: E402

UTC = timezone.utc


# ---------- mentions ----------

def sent_mentions(override=None):
    default = bot.bot.allowed_mentions
    return (default.merge(override) if override else default).to_dict()


def test_default_mentions_cannot_ping_everyone_or_roles():
    assert sent_mentions()["parse"] == ["users"]
    assert "everyone" not in sent_mentions(discord.AllowedMentions(users=True))["parse"]


def tater_post(store, bottle="Penelope Toasted"):
    interaction = MagicMock()
    interaction.followup.send = AsyncMock()
    interaction.channel.send = AsyncMock()
    asyncio.run(bot.post_tater_find_alert(
        interaction, bottle=bottle, store=store, location=None, find_type=None, price=None,
        quantity=None, notes="@everyone <@&123>", source_link=None,
    ))
    return interaction.channel.send.call_args.kwargs


def test_taterfind_pings_only_the_store_role():
    mentions = sent_mentions(tater_post("Binny's Bucktown")["allowed_mentions"])
    assert mentions["roles"] == [1470964559740403722]
    assert mentions["parse"] == ["users"]


def test_taterfind_without_a_store_role_pings_no_role():
    for store in (None, "NW City"):
        assert sent_mentions(tater_post(store)["allowed_mentions"])["parse"] == ["users"]


# ---------- bottle names ----------

def test_alerts_do_not_swap_in_a_similar_bottle():
    assert "Penelope Toasted" in tater_post(None)["content"]
    assert bot.public_bottle_name("Penelope Toasted") == "Penelope Toasted"


def test_alerts_still_resolve_exact_aliases():
    assert "Weller 12 Year" in tater_post(None, bottle="weller 12")["content"]


@pytest.mark.parametrize("query", ["BTAC", "RR15", "Weller", "Michter's"])
def test_bottle_search_ignores_case(query):
    upper, lower = bot.bottle_list_entries(query), bot.bottle_list_entries(query.lower())
    assert upper == lower
    assert 0 < len(upper) < len(bot.BOTTLES)


# ---------- flips ----------

def flip_post(message_id, store):
    """A separate copy of one Discord post, like each interaction gets. `store` is the live version."""
    def copy():
        message = MagicMock()
        message.id = message_id
        message.embeds = [store["embed"].copy()]
        message.fetch = AsyncMock(side_effect=lambda: copy())

        async def edit(embed, view):
            await asyncio.sleep(0)
            store["embed"] = embed.copy()
            store["edits"] = store.get("edits", 0) + 1

        message.edit = edit
        return message

    return copy()


def new_flip():
    embed = discord.Embed(title="🥃 RR15")
    embed.add_field(name="👤 Seller:", value="<@1>")
    return {"embed": embed}


def click(user_id, message=None):
    interaction = MagicMock()
    interaction.user.id = user_id
    interaction.user.mention = f"<@{user_id}>"
    interaction.guild = None
    interaction.message = message
    interaction.response.defer = AsyncMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.edit_message = AsyncMock()
    interaction.edit_original_response = AsyncMock()
    return interaction


@pytest.mark.parametrize("can_fetch", [True, False])
def test_only_one_person_can_bin(monkeypatch, can_fetch):
    monkeypatch.setattr(bot.bot, "fetch_user", AsyncMock(return_value=None))
    store = new_flip()
    message_id = 500 + can_fetch
    copies = [flip_post(message_id, store), flip_post(message_id, store)]

    if not can_fetch:
        for copy in copies:
            copy.fetch = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "no history"))

    clicks = [click(2), click(3)]

    async def race():
        await asyncio.gather(*(bot.perform_bin(c, 10, m) for c, m in zip(clicks, copies)))

    asyncio.run(race())
    replies = [c.edit_original_response.call_args.kwargs["content"] for c in clicks]
    assert replies == ["Confirmed. This offer is now binned.", "This flip is already closed."]
    assert store["edits"] == 1


def test_seller_cannot_close_a_flip_that_was_just_binned(monkeypatch):
    monkeypatch.setattr(bot.bot, "fetch_user", AsyncMock(return_value=None))
    store = new_flip()
    stale, binned = flip_post(600, store), flip_post(600, store)

    async def run():
        await bot.perform_bin(click(2), 10, binned)
        seller = click(1, stale)
        await bot.FlipCloseButton(10).callback(seller)
        return seller

    seller = asyncio.run(run())
    seller.response.edit_message.assert_not_called()
    assert "already closed" in seller.response.send_message.call_args.args[0]


def test_seller_can_close_an_open_flip():
    async def run():
        seller = click(1, flip_post(700, new_flip()))
        await bot.FlipCloseButton(10).callback(seller)
        return seller

    embed = asyncio.run(run()).response.edit_message.call_args.kwargs["embed"]
    assert bot.flip_is_closed(embed)


def test_failed_bin_is_not_reported_as_binned():
    message = flip_post(800, new_flip())
    message.fetch = AsyncMock(return_value=message)
    message.edit = AsyncMock(side_effect=discord.HTTPException(MagicMock(status=500), "oops"))
    buyer = click(2)
    asyncio.run(bot.perform_bin(buyer, 10, message))
    assert "not binned" in buyer.edit_original_response.call_args.kwargs["content"]
    assert 800 not in bot.CLOSED_FLIP_MESSAGE_IDS


# ---------- trip deadlines ----------

POSTED = datetime(2026, 9, 1, 12, tzinfo=UTC)


@pytest.mark.parametrize("text", ["Sept 30", "Sept. 30", "sep 30", "September 30th", "Sept 30, 2026", "9/30/2026", "2026-09-30"])
def test_deadline_is_end_of_day_in_chicago(text):
    parsed = group_trip.parse_deadline(text, POSTED)
    assert parsed.replace(microsecond=0) == datetime(2026, 10, 1, 4, 59, 59, tzinfo=UTC)


def test_deadline_without_a_year_can_fall_next_year():
    assert group_trip.parse_deadline("Jan 5", datetime(2026, 12, 20, tzinfo=UTC)).year == 2027


def test_unreadable_deadline():
    assert group_trip.parse_deadline("Friday") is None


def trip_row(posted, deadline):
    return {"message_id": discord.utils.time_snowflake(posted), "deadline": deadline}


def test_deadline_without_a_year_closes_after_it_passes():
    now = datetime.now(UTC)
    passed = (now - timedelta(days=3)).strftime("%b %d")
    ahead = (now + timedelta(days=3)).strftime("%b %d")
    assert group_trip.trip_is_closed(trip_row(now - timedelta(days=20), passed))
    assert not group_trip.trip_is_closed(trip_row(now - timedelta(days=20), ahead))
    assert not group_trip.trip_is_closed(trip_row(now, None))


def test_juicetrip_rejects_an_unreadable_deadline():
    cog = group_trip.GroupTripCog(MagicMock())
    interaction = click(1)
    asyncio.run(cog.juicetrip.callback(cog, interaction, "Bardstown", "Oct 1-3", 4, "$100", None, "Friday", None))
    assert "can't read that deadline" in interaction.response.send_message.call_args.args[0]
    interaction.response.defer.assert_not_called()


def test_expired_trip_is_closed_once_not_every_minute():
    async def run():
        cog = group_trip.GroupTripCog(MagicMock())
        await cog.init_db()

        async with aiosqlite.connect(cog.db_path) as db:
            await db.execute(
                "INSERT INTO trips (channel_id, message_id, destination, dates, airbnb_capacity, estimated_cost, deadline)"
                " VALUES (1, 1, 'x', 'y', 2, 'z', '2025-01-01')"
            )
            await db.commit()

        message = MagicMock(edit=AsyncMock())
        cog.bot.get_channel.return_value.fetch_message = AsyncMock(return_value=message)

        for _ in range(3):
            await cog.disable_expired_trips()

        return message.edit.await_count

    assert asyncio.run(run()) == 1


# ---------- allocations ----------

def test_allocation_year_turns_over_at_midnight_in_chicago():
    assert bot.allocation_year(datetime(2027, 1, 1, 5, 59, tzinfo=UTC)) == 2026
    assert bot.allocation_year(datetime(2027, 1, 1, 6, 0, tzinfo=UTC)) == 2027


def test_leaderboard_counts_a_renamed_member_once():
    async def run():
        await bot.init_allocation_db()

        for index, (user, name) in enumerate([("1", "Old"), ("1", "Old"), ("1", "New"), ("1", "New")] + [("2", "Bob")] * 3):
            await bot.save_confirmed_allocation({
                "guild_id": "9", "channel_id": "1", "user_id": user, "username": name,
                "bottle_name": f"Bottle {index}", "original_message": "", "message_id": "1",
            })

        year = bot.allocation_year()
        _, hunters, _, _ = await bot.allocation_leaderboard_data(9, year)
        rank, row, _ = await bot.allocation_rank_context(9, 1, year)
        stats = await bot.allocation_user_stats(9, 1, year)
        return [(h["username"], h["total"]) for h in hunters], rank, row["total"], stats[3]

    assert asyncio.run(run()) == ([("New", 4), ("Bob", 3)], 1, 4, 1)


# ---------- URL submissions ----------

@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://10.0.0.5/", "http://169.254.169.254/", "http://[::1]/",
    "http://[::ffff:127.0.0.1]/", "http://100.64.0.1/", "http://2130706433/", "http://127.1/", "http://0x7f000001/", "ftp://example.com/",
])
def test_private_addresses_are_refused(url):
    assert bot.safe_external_url(url) is None


def serve(run, handlers):
    async def main():
        app = web.Application()

        for path, handler in handlers.items():
            app.router.add_get(path, handler)

        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()

        try:
            return await run(site._server.sockets[0].getsockname()[1])
        finally:
            await runner.cleanup()

    return asyncio.run(main())


async def page(request):
    return web.Response(text="<title>RR15</title>", content_type="text/html")


@pytest.mark.parametrize("host", ["localhost.", "2130706433"])
def test_names_that_resolve_to_private_addresses_are_refused(host):
    with pytest.raises((bot.aiohttp.ClientError, ValueError, OSError)):
        serve(lambda port: bot.fetch_submission_page(f"http://{host}:{port}/"), {"/": page})


@pytest.fixture
def local_is_public(monkeypatch):
    """Treat only the name bottles.test as public, and point it at the local test server."""
    async def resolve(self, host, port=0, family=0):
        assert host == "bottles.test"
        return [{"hostname": host, "host": "127.0.0.1", "port": port, "family": bot.socket.AF_INET, "proto": 0, "flags": 0}]

    monkeypatch.setattr(bot.PublicOnlyResolver, "resolve", resolve)


def test_public_page_and_redirect_still_work(local_is_public):
    async def redirect(request):
        raise web.HTTPFound("/page")

    html = serve(lambda port: bot.fetch_submission_page(f"http://bottles.test:{port}/"), {"/": redirect, "/page": page})
    assert html == "<title>RR15</title>"


def test_redirect_to_a_private_address_is_refused(local_is_public):
    async def redirect(request):
        raise web.HTTPFound(f"http://127.0.0.1:{request.url.port}/page")

    with pytest.raises(ValueError, match="public page"):
        serve(lambda port: bot.fetch_submission_page(f"http://bottles.test:{port}/"), {"/": redirect, "/page": page})


def test_huge_page_is_cut_off(local_is_public):
    async def huge(request):
        return web.Response(text="x" * (3 * 1024 * 1024), content_type="text/html")

    html = serve(lambda port: bot.fetch_submission_page(f"http://bottles.test:{port}/"), {"/": huge})
    assert len(html) == bot.MAX_SUBMISSION_PAGE_BYTES
