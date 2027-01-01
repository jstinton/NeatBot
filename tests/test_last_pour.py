import asyncio
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

os.environ["LAST_POUR_STATE_PATH"] = str(Path(tempfile.mkdtemp()) / "pour.json")

import test_fixes  # noqa: F401, E402
import last_pour as lp  # noqa: E402


def nye(hour, minute=0, second=0):
    return datetime(2026, 12, 31, hour, minute, second, tzinfo=lp.CHICAGO)


def feb(day, hour):
    return datetime(2027, 2, day, hour, tzinfo=lp.CHICAGO)


@pytest.fixture(autouse=True)
def clean():
    lp.STATE_PATH.unlink(missing_ok=True)


def channel(name, allowed=True):
    made = MagicMock(send=AsyncMock())
    made.name = name
    made.permissions_for.return_value = MagicMock(view_channel=allowed, send_messages=allowed, embed_links=allowed)
    return made


def setup_game(now, channels=None):
    sipping = channel("🥃whatcha-sippin-on")
    guild = MagicMock(id=9, text_channels=channels or [channel("general"), sipping])
    bar = MagicMock()
    cog = lp.LastPourCog(MagicMock(guilds=[guild], get_cog=lambda name: bar))
    cog.now = lambda: now[0]
    return cog, sipping, bar


def click(user_id, name="Tater"):
    interaction = MagicMock()
    interaction.guild.id, interaction.user.id, interaction.user.display_name = 9, user_id, name
    interaction.response.send_message = AsyncMock()
    interaction.response.send_modal = AsyncMock()
    return interaction


def said(interaction):
    return interaction.response.send_message.call_args.args[0]


def test_finds_the_channel():
    def pick(*channels):
        found = lp.game_channel(MagicMock(text_channels=list(channels)))
        return found and found.name

    assert pick(channel("general"), channel("sippin-pics"), channel("🥃│whatcha-sippin-on")) == "🥃│whatcha-sippin-on"
    assert pick(channel("what-are-you-sipping")) == "what-are-you-sipping"
    assert pick(channel("general")) is None
    assert pick(channel("whatcha-sippin-on", allowed=False)) is None


def test_the_schedule():
    assert lp.due_stages(nye(20, 59)) == [] and lp.due_stages(nye(21)) == ["open"]
    assert "roast-1" in lp.due_stages(nye(22)) and "roast-2" in lp.due_stages(nye(23))
    assert lp.due_stages(nye(23, 45)) == ["vote"] and lp.due_stages(nye(23, 59)) == ["results"]
    late = nye(23, 59) + timedelta(minutes=30)
    assert lp.due_stages(late) == ["results"] and lp.game_year(late) == 2026
    assert lp.due_stages(nye(23, 59) + timedelta(hours=3)) == []
    assert lp.seconds_until_next(nye(20, 59)) == 60
    assert lp.seconds_until_next(nye(23, 59)) == 32 * 86400 - 5 * 3600 - 59 * 60  # February 1 at 6 PM
    assert lp.due_stages(feb(1, 17)) == [] and lp.due_stages(feb(1, 18)) == ["callback"]
    assert lp.due_stages(feb(2, 18)) == ["reckoning"] and lp.due_stages(feb(4, 0)) == []
    assert lp.game_year(feb(1, 18)) == 2026
    assert lp.seconds_until_next(feb(2, 17)) == 3600 and lp.seconds_until_next(feb(3, 0)) > 300 * 86400


def test_a_whole_night():
    async def night():
        now = [nye(21)]
        cog, sipping, bar = setup_game(now)
        await cog.post_due(now[0])
        await cog.post_due(now[0])
        assert sipping.send.await_count == 1

        for user_id, resolution in [(1, "buy less"), (2, "no more store picks"), (3, "quit drinking for a while")]:
            await cog.enter(click(user_id, f"P{user_id}"), f"Bottle {user_id}", resolution)

        now[0] = nye(22)
        await cog.post_due(now[0])
        text = sipping.send.call_args.kwargs["embed"].description
        assert "buy less" in text and "quit drinking" not in text

        now[0] = nye(23, 45)
        late = click(4)
        await cog.enter(late, "x", "y")
        assert "Too late" in said(late)

        cog, sipping2, bar = setup_game(now)  # a restart keeps everything
        await cog.post_due(now[0])
        pour, broken = [call.kwargs["view"] for call in sipping2.send.await_args_list]
        assert [o.value for o in pour.children[0].options] == ["1", "2", "3"]
        assert [o.value for o in broken.children[0].options] == ["1", "2"]

        mine = click(1)
        await cog.vote(mine, "pour", "1")
        assert "yourself" in said(mine)
        await cog.vote(click(1), "pour", "2")
        await cog.vote(click(1), "pour", "3")  # changed their mind
        await cog.vote(click(2), "pour", "3")
        await cog.vote(click(3), "broken", "1")
        await cog.vote(click(3), "broken", "3")  # not on that ballot

        now[0] = nye(23, 59)
        closed = click(5)
        await cog.vote(closed, "pour", "1")
        assert "closed" in said(closed)
        await cog.post_due(now[0])
        await cog.post_due(now[0] + timedelta(minutes=2))
        assert [call.args for call in bar.award.call_args_list] == [(9, 3, 10), (9, 1, 10)]
        fields = sipping2.send.call_args.kwargs["embed"].fields
        assert "<@3>" in fields[0].value and "2 votes" in fields[0].value and "buy less" in fields[1].value

    asyncio.run(night())


def test_a_failed_post_only_repeats_what_is_missing():
    async def run():
        now = [nye(21)]
        cog, sipping, _ = setup_game(now)
        await cog.enter(click(1), "a", "b")
        now[0] = nye(23, 45)
        failed = discord.HTTPException(MagicMock(status=500, reason="x"), "x")
        sipping.send.side_effect = [None, failed, None]
        assert not await cog.post_due(now[0])
        assert await cog.post_due(now[0])
        assert sipping.send.await_count == 3
        assert "broken" in sipping.send.call_args.kwargs["embed"].title

    asyncio.run(run())


def test_quiet_nights():
    async def run():
        cog, sipping, bar = setup_game([nye(23, 59)])
        await cog.post_due(nye(23, 45))
        await cog.post_due(nye(23, 59))
        sipping.send.assert_not_called()
        cog.game(9, 2026)["entries"]["1"] = {"name": "a", "bottle": "b", "resolution": "c"}
        assert "Nobody voted" in cog.results(cog.game(9, 2026), 2026)[0].fields[0].value

    asyncio.run(run())


def test_a_big_crowd_fits_in_discords_limits():
    async def run():
        cog, _, _ = setup_game([nye(21)])
        game = cog.game(9, 2026)
        game["entries"] = {str(i): {"name": "*" * 32, "bottle": "_" * 80, "resolution": "*" * 90} for i in range(200)}
        sends, _, _ = cog.messages("vote", game, 2026)
        for send in sends:
            assert [len(menu.options) for menu in send["view"].children] == [25] * 5
            send["view"].to_components()
        assert len(cog.roast(game, 2026)[0].description) <= 4096
        game["votes"]["broken"] = {str(i): str(i + 1) for i in range(50)}
        assert all(len(field.value) <= 1024 for field in cog.results(game, 2026)[0].fields)
        assert lp.VoteView(cog, "pour").is_persistent() and lp.EnterView(cog).is_persistent()
        modal = lp.EntryModal(cog, 2026, {"bottle": "x", "resolution": "y"})
        assert all(len(item.label) <= 45 for item in modal.children)
        modal.to_dict()

    asyncio.run(run())


@pytest.mark.parametrize("text, serious", [
    ("drink less", True), ("stop drinking", True), ("stay sober", True), ("for my dad who passed away", True),
    ("buy less", False), ("stop paying secondary", False), ("finish every bottle", False),
])
def test_serious_resolutions(text, serious):
    assert lp.is_serious({"bottle": "W12", "resolution": text}) is serious


def test_february():
    async def run():
        now = [nye(21)]
        cog, _, _ = setup_game(now)

        for user_id, resolution in [(1, "buy less"), (2, "no store picks"), (3, "quit drinking"), (4, "share more")]:
            await cog.enter(click(user_id, f"P{user_id}"), "x", resolution)

        cog.game(9, 2026)["votes"]["broken"] = {"1": "2"}
        cog.save_state()
        early = click(1)
        await cog.confess(early, True)
        assert "closed" in said(early)

        now[0] = feb(1, 18)
        cog, sipping, bar = setup_game(now)
        await cog.post_due(now[0])
        await cog.post_due(now[0])
        assert sipping.send.await_count == 1
        sent = sipping.send.call_args.kwargs
        assert sent["content"] == "<@1> <@2> <@4>" and "quit drinking" not in sent["embed"].description
        assert sent["view"].is_persistent()

        await cog.confess(click(1), False)
        await cog.confess(click(1), True)  # changed their mind
        await cog.confess(click(2), False)
        private = click(3)
        await cog.confess(private, True)
        assert "between us" in said(private)
        stranger = click(8)
        await cog.confess(stranger, True)
        assert "didn't make" in said(stranger)

        now[0] = feb(2, 18)
        cog, sipping, bar = setup_game(now)  # a restart keeps the answers
        await cog.post_due(now[0])
        await cog.post_due(now[0])
        embed = sipping.send.call_args.kwargs["embed"]
        assert sipping.send.await_count == 1 and "<@3>" not in embed.description
        kept, rest = embed.description.split("💔")
        broke, silent = rest.split("🦗")
        assert "<@1>" in kept and "<@2>" in broke and "<@4>" in silent
        assert "Well called" in embed.fields[0].value
        assert [call.args for call in bar.award.call_args_list] == [(9, 1, 10), (9, 2, 3), (9, 3, 10)]

    asyncio.run(run())


def test_february_stays_quiet_without_a_game_or_a_callback():
    async def run():
        cog, sipping, bar = setup_game([feb(1, 18)])
        await cog.post_due(feb(1, 18))
        cog.state.clear()
        cog.game(9, 2026)["entries"]["1"] = {"name": "a", "bottle": "b", "resolution": "c"}
        await cog.post_due(feb(2, 18))
        sipping.send.assert_not_called()
        bar.award.assert_not_called()

    asyncio.run(run())


def test_a_big_february_fits_in_discords_limits():
    async def run():
        cog, _, _ = setup_game([feb(1, 18)])
        game = cog.game(9, 2026)

        for resolution in ("*" * 90, "ok"):
            game["entries"] = {str(10**18 + i): {"name": "x", "bottle": "y", "resolution": resolution} for i in range(200)}
            game["votes"]["broken"] = {user_id: user_id for user_id in game["entries"]}
            sends = cog.callback(game, 2026)
            assert all(len(send["content"]) <= 2000 and len(send["embed"]) <= 6000 for send in sends)
            assert sum(send["embed"].description.count("<@") for send in sends) == 200
            assert ["view" in send for send in sends] == [False] * (len(sends) - 1) + [True]

            for send in sends + cog.reckoning(game, 2026)[0]:
                assert len(send["embed"].description) <= 4096
                assert all(len(field.value) <= 1024 for field in send["embed"].fields)

    asyncio.run(run())
