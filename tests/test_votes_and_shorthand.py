import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import test_fixes  # noqa: F401  sets a test token and temp paths before bot is imported
import bot


@pytest.mark.parametrize("typed, expected", [
    ("ER12", "Eagle Rare 12 Year"), ("ER 12", "Eagle Rare 12 Year"), ("EW23", "Evan Williams 23 Year"),
    ("MMCA 26", "Maker's Mark Cellar Aged 2026"), ("JD Heritage", "Jack Daniel's Single Barrel Heritage Barrel"),
    ("GTS 26", "George T. Stagg 2026"), ("wlw '26", "William Larue Weller 2026"), ("er17 26", "Eagle Rare 17 Year 2026"),
    ("EHT BP", "E.H. Taylor Barrel Proof"), ("EHT SIB", "E.H. Taylor Single Barrel"), ("C923", "Elijah Craig Barrel Proof C923"),
    ("Old Fitz 17", "Old Fitzgerald Bottled-in-Bond 17 Year"), ("Boiler Hill 2", "Jack Daniel's Special Release Small Batch Rye"),
    ("Still Austin blue corn", "Still Austin Bottled in Bond Blue Corn Bourbon"), ("monster mash", "Still Austin Monster Mash 2025"),
    ("Mellow Corn", "Mellow Corn Bottled-in-Bond"), ("Rare Character", "Rare Character Single Barrel Bourbon"),
    ("Stagg 26C", "Stagg"), ("stagg 25b", "Stagg"), ("Old Carter Illinois batch 1", "Old Carter Very Small Batch Bourbon"),
    ("ECBP B525", "Elijah Craig Barrel Proof"), ("OFBB 26", "Old Forester Birthday Bourbon 2026"),
    ("HH22", "Heaven Hill Heritage Collection 22-Year-Old Bourbon"), ("KoK", "King of Kentucky Single Barrel"),
])
def test_member_shorthand(typed, expected):
    assert bot.find_bottle(typed)[0] == expected
    if bot.find_exact_bottle(typed)[0]:
        assert asyncio.run(bot.bottle_autocomplete(None, typed))[0].value == expected


@pytest.mark.parametrize("typed", ["DBB", "EW99", "zz 40"])
def test_unknown_shorthand_is_not_guessed(typed):
    assert bot.find_bottle(typed) == (None, None)


def test_misspelled_names_still_match():
    assert bot.find_bottle("Buffalo Trase")[0] == "Buffalo Trace"


def names(embed):
    return [field.name for field in embed.fields]


@pytest.fixture
def votes(monkeypatch, tmp_path):
    monkeypatch.setattr(bot, "BOTY_VOTES", {})
    monkeypatch.setattr(bot, "BATTLE_VOTES", {})
    monkeypatch.setattr(bot, "BOTY_VOTES_PATH", tmp_path / "boty.json")
    monkeypatch.setattr(bot, "BATTLE_VOTES_PATH", tmp_path / "battle.json")
    return tmp_path


def old_post(monkeypatch, kind, state):
    """A post as the previous version left it, with the voter list showing."""
    store = bot.BOTY_VOTES if kind == "boty" else bot.BATTLE_VOTES
    store["5"] = state
    monkeypatch.setattr(bot, "VOTES_ARE_SAVED", False)
    embed = bot.boty_embed("5") if kind == "boty" else bot.battle_embed("5")
    monkeypatch.setattr(bot, "VOTES_ARE_SAVED", True)
    store.clear()
    button = "boty_score:5:1" if kind == "boty" else "battle_vote:5:1"
    message = MagicMock(id=5, embeds=[embed], components=[SimpleNamespace(children=[SimpleNamespace(custom_id=button)])], thread=None)
    message.channel.id = 9
    message.edit = AsyncMock()
    return message


@pytest.mark.parametrize("kind, state", [
    ("boty", {"bottle": "Stagg", "votes": {"111": 9, "222": 6}}),
    ("battle", {"bottle_one": "Stagg", "bottle_two": "Weller 12 Year", "votes": {"111": 1, "222": 2, "333": 2}}),
])
def test_old_posts_lose_the_voter_list_but_keep_the_votes(votes, monkeypatch, kind, state):
    message = old_post(monkeypatch, kind, dict(state))
    assert "Vote Ledger" in names(message.embeds[0])

    assert asyncio.run(bot.hide_votes_in_post(message))
    embed = message.edit.call_args.kwargs["embed"]
    assert "Vote Ledger" not in names(embed) and "111" not in str(embed.to_dict())
    assert bot.load_json(votes / f"{kind}.json", {})["5"]["votes"] == state["votes"]

    message.embeds = [embed]
    assert not asyncio.run(bot.hide_votes_in_post(message))


def test_newer_saved_votes_win_over_the_old_list(votes, monkeypatch):
    message = old_post(monkeypatch, "boty", {"bottle": "Stagg", "votes": {"111": 9, "222": 6}})
    bot.BOTY_VOTES["5"] = {"bottle": "Stagg", "votes": {"111": 2}}
    asyncio.run(bot.hide_votes_in_post(message))
    assert bot.BOTY_VOTES["5"]["votes"] == {"111": 2, "222": 6}


def test_voter_list_stays_if_votes_cannot_be_saved(votes, monkeypatch):
    message = old_post(monkeypatch, "boty", {"bottle": "Stagg", "votes": {"111": 9}})
    monkeypatch.setattr(bot, "save_json", MagicMock(side_effect=OSError))
    with pytest.raises(OSError):
        asyncio.run(bot.hide_votes_in_post(message))
    message.edit.assert_not_called()


def test_a_post_whose_votes_are_gone_is_not_restarted_from_zero(votes):
    bot.BOTY_VOTES["5"] = {"bottle": "Stagg", "votes": {"111": 9}}
    message = MagicMock(embeds=[bot.boty_embed("5")], thread=None)
    assert bot.recover_boty_state(message) is None
    bot.BOTY_VOTES["5"]["votes"] = {}
    message.embeds = [bot.boty_embed("5")]
    assert bot.recover_boty_state(message)["votes"] == {}


def test_archived_threads_are_reopened_for_the_edit_then_closed(votes, monkeypatch):
    message = old_post(monkeypatch, "boty", {"bottle": "Stagg", "votes": {"111": 9}})
    monkeypatch.setattr(type(bot.bot), "user", SimpleNamespace(id=77))
    message.author.id = 77
    thread = MagicMock(spec=discord.Thread, archived=True)

    async def history(**kwargs):
        yield message

    async def edit(archived):
        thread.archived = archived
        return thread

    thread.history, thread.edit = history, AsyncMock(side_effect=edit)
    assert asyncio.run(bot.hide_votes_in_channel(thread)) == 1
    assert [call.kwargs["archived"] for call in thread.edit.call_args_list] == [False, True]
