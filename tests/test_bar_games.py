import asyncio
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import test_fixes  # noqa: F401  sets a test token and temp databases before bot is imported
import bot

os.environ["BAR_GAMES_STATE_PATH"] = str(Path(tempfile.mkdtemp()) / "games.json")

import bar_games as games  # noqa: E402

WELLER = {"proof": 90, "msrp": 29.99, "style": "Wheated bourbon", "distillery": "Buffalo Trace", "aliases": ["W12"]}


class Failed(discord.HTTPException):
    def __init__(self):
        super().__init__(MagicMock(status=500, reason="x"), "x")


@pytest.fixture(autouse=True)
def clean():
    games.STATE_PATH.unlink(missing_ok=True)


def make_cog():
    fake = MagicMock(bottles={"Weller 12 Year": WELLER})
    fake.is_tracker_channel = lambda channel: channel.name == "tracker"
    fake.find_exact_bottle = lambda text: (None, None)
    return games.BarGamesCog(fake)


def person(user_id, is_bot=False):
    return SimpleNamespace(id=user_id, mention=f"<@{user_id}>", bot=is_bot)


def click(user_id=1, channel="general"):
    interaction = MagicMock(user=person(user_id), channel_id=5)
    interaction.guild.id, interaction.channel.name = 9, channel
    for name in ("send_message", "send_modal", "defer"):
        setattr(interaction.response, name, AsyncMock())
    interaction.original_response = AsyncMock(return_value=MagicMock(edit=AsyncMock()))
    return interaction


def said(interaction):
    call = interaction.response.send_message.call_args
    return call.args[0] if call.args else call.kwargs["embed"].description


# ---------- Guess the Bottle ----------

@pytest.mark.parametrize("text, right", [
    ("weller 12", True), ("Weller 12 Year Bourbon", True), ("w12", True),
    ("weller", False), ("weller 107", False), ("bourbon", False), ("", False),
])
def test_close_enough_guesses_count(text, right):
    async def run():
        return games.GuessGame(make_cog(), 9, "Weller 12 Year", WELLER).is_right(text)

    assert asyncio.run(run()) is right


def test_only_the_first_right_answer_wins():
    async def run():
        cog = make_cog()
        game = games.GuessGame(cog, 9, "Weller 12 Year", WELLER)
        game.message = MagicMock(edit=AsyncMock())
        wrong, again, first, second = click(1), click(1), click(2), click(3)
        await game.guess(wrong, "blanton's")
        await game.guess(again, "weller 12")
        await asyncio.gather(game.guess(first, "weller 12"), game.guess(second, "weller 12"))
        assert "Nope" in said(wrong) and "One guess per clue" in said(again)
        assert "got it" in said(first) and "Too late" in said(second)
        return cog.state["points"]

    assert asyncio.run(run()) == {"9": {"2": 5}}


def test_clues_run_out_and_the_channel_opens_again(monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr(games.asyncio, "sleep", lambda seconds: real_sleep(0))

    async def run():
        cog, start = make_cog(), click()
        await cog.guess_bottle.callback(cog, start)
        busy = click()
        await cog.guess_bottle.callback(cog, busy)
        assert "already a mystery bottle" in said(busy)
        await asyncio.gather(*cog.guess_tasks)
        assert not cog.guessing
        return start.original_response.return_value.edit

    edit = asyncio.run(run())
    assert "Nobody got it" in edit.call_args.kwargs["embed"].description
    assert edit.await_count == 4


def test_clues_never_name_the_bottle():
    checked = 0

    for name, data in bot.BOTTLES.items():
        if name not in games.BarGamesCog.pour_list(SimpleNamespace(bot=SimpleNamespace(bottles={name: data}))):
            continue

        clues = games.clues_for(name, data)
        assert len(clues) == len(games.GUESS_POINTS)
        assert name.lower() not in "\n".join(clues).lower(), name
        assert "None" not in "\n".join(clues), name
        checked += 1

    assert checked > 150


# ---------- Bourbon Duel ----------

def start_duel(cog):
    duel = games.Duel(cog, 9, person(1), person(2))
    duel.message = MagicMock(edit=AsyncMock())
    cog.dueling |= {(9, 1), (9, 2)}
    return duel


def current(duel):
    return duel.message.edit.call_args.kwargs


async def play(duel, one, two):
    view = current(duel)["view"]
    await view.choose(click(1), one)
    await view.choose(click(2), two)


def test_a_full_duel():
    async def run():
        cog = make_cog()
        duel = start_duel(cog)
        await duel.next_round()
        await play(duel, "neat", "neat")
        await play(duel, "neat", "rocks")
        await play(duel, "neat", "cocktail")
        await play(duel, "rocks", "cocktail")
        text = current(duel)["embed"].description
        assert "<@1> **wins the duel!**" in text and "2 – 1" in text
        assert current(duel)["view"] is None and not cog.dueling
        assert cog.title(9, 2) and not cog.title(9, 1)
        assert "for honor" in cog.record_duel(9, 2, 1)
        assert cog.state["points"] == {"9": {"1": 3}}

    asyncio.run(run())


def test_duel_picks_are_locked_private_and_players_only():
    async def run():
        duel = start_duel(make_cog())
        await duel.next_round()
        view = current(duel)["view"]
        outsider, first, again = click(3), click(1), click(1)
        await view.choose(outsider, "neat")
        await view.choose(first, "neat")
        await view.choose(again, "rocks")
        assert view.picks == {1: "neat"}
        assert all(i.response.send_message.call_args.kwargs["ephemeral"] for i in (outsider, first, again))
        await view.on_timeout()
        assert "forfeit" in current(duel)["embed"].description

    asyncio.run(run())


def test_endless_ties_end_in_a_draw():
    async def run():
        cog = make_cog()
        duel = start_duel(cog)
        await duel.next_round()
        for _ in range(games.MAX_ROUNDS):
            await play(duel, "neat", "neat")
        assert "draw" in current(duel)["embed"].description and not cog.dueling and not cog.state["points"]

    asyncio.run(run())


def test_a_failed_update_does_not_trap_the_players():
    async def run():
        cog = make_cog()
        duel = start_duel(cog)
        duel.message.edit.side_effect = Failed()
        await duel.next_round()
        assert not cog.dueling

    asyncio.run(run())


def test_who_can_be_challenged():
    async def run():
        cog = make_cog()

        for opponent, words in [(person(1), "yourself"), (person(8, is_bot=True), "judge")]:
            interaction = click(1)
            await cog.duel.callback(cog, interaction, opponent)
            assert words in said(interaction)

        interaction = click(1)
        await cog.duel.callback(cog, interaction, person(2))
        assert interaction.response.send_message.call_args.kwargs["content"] == "<@2>"
        busy = click(3)
        await cog.duel.callback(cog, busy, person(2))
        assert "already in a duel" in said(busy)

    asyncio.run(run())


# ---------- everything ----------

def test_games_stay_out_of_the_tracker_channel():
    async def run():
        cog = make_cog()

        for command, extra in [(cog.guess_bottle, ()), (cog.duel, (person(2),))]:
            interaction = click(channel="tracker")
            await command.callback(cog, interaction, *extra)
            assert "tracker" in said(interaction)

    asyncio.run(run())


def test_leaderboard():
    async def run():
        cog = make_cog()
        cog.award(9, 1, 9)
        assert "Barstool Regular" in cog.award(9, 1, 1)
        cog.award(9, 2, 30)
        interaction = click(1)
        await cog.tater_points.callback(cog, interaction)
        embed = interaction.response.send_message.call_args.kwargs["embed"]
        assert embed.description.index("<@2>") < embed.description.index("<@1>")
        assert "#2" in embed.fields[0].value

    asyncio.run(run())
