import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

import test_fixes  # noqa: F401  sets a test token and temp databases before bot is imported
import bot

DATA = json.loads((Path(__file__).parent.parent / "bottles.json").read_text())


def suggest(text):
    return [choice.value for choice in asyncio.run(bot.bottle_autocomplete(None, text))]


def worth(name, price, guild_id=1):
    interaction = MagicMock(guild_id=guild_id)
    interaction.response.send_message = AsyncMock()

    async def run():
        await bot.init_allocation_db()
        await bot.worth.callback(interaction, name, price)

    asyncio.run(run())
    return interaction.response.send_message.call_args.kwargs["embed"]


def fields(embed):
    return {field.name: field.value for field in embed.fields}


def test_every_price_is_usable():
    for name, data in DATA.items():
        assert isinstance(data.get("msrp"), (int, float, type(None))), name

        if data.get("fair_price_high") is not None:
            assert 0 < data["msrp"] <= data["secondary_high"], name

        if data.get("msrp_source"):
            assert data["msrp"], name


@pytest.mark.parametrize("name", ["Weller Special Reserve", "Elmer T. Lee Single Barrel", "Rock Hill Farms Single Barrel"])
def test_popular_bottles_now_have_details(name):
    assert DATA[name]["proof"] and DATA[name]["msrp"] and DATA[name]["msrp_source"]


def test_dated_entry_uses_the_main_bottle_and_says_so():
    embed = bot.bottle_embed("Eagle Rare 17 Year 2014", DATA["Eagle Rare 17 Year 2014"])
    assert fields(embed)["Proof"] == "101"
    assert "Eagle Rare 17 Year**" in fields(embed)["ℹ️ Note"]


def test_entries_with_their_own_details_or_no_main_bottle_are_left_alone():
    for name in ("Eagle Rare 17-Year Bourbon 2025", "Old Forester 1920 Prohibition Style", "Wild Turkey Port Finish Bourbon"):
        assert bot.with_main_details(name, DATA[name]) == (DATA[name], None)


def test_worth_is_honest_about_missing_prices():
    assert "No price data" in worth("Wild Turkey Port Finish Bourbon", 80).title
    assert "Buy" in bot.price_verdict(30, {"msrp": 33.95})[0]
    assert "Fair" in bot.price_verdict(38, {"msrp": 33.95})[0]
    verdict, why = bot.price_verdict(68, {"msrp": 34})
    assert "Over list" in verdict and "2.0×" in why


def test_autocomplete():
    assert suggest("weller 12")[0] == "Weller 12 Year"
    assert suggest("gts")[0] == "George T. Stagg"
    assert "Blanton's Single Barrel" in suggest("blantons")
    assert suggest("zzzz") == []
    assert len(suggest("")) == 25
    makers = suggest("maker")
    assert "proof" in DATA[makers[0]] and len(makers) == 25


def find(bottle, price, guild_id):
    interaction = MagicMock(guild_id=guild_id)
    interaction.followup.send = AsyncMock()
    interaction.channel.send = AsyncMock(return_value=MagicMock(id=5))

    async def run():
        await bot.init_allocation_db()
        await bot.post_tater_find_alert(
            interaction, bottle=bottle, store=None, location=None, find_type="on_shelf",
            price=price, quantity=None, notes=None, source_link=None,
        )

    asyncio.run(run())
    assert "posted" in interaction.followup.send.call_args.args[0]


def test_shelf_prices_are_saved_and_shown_only_in_their_server():
    find("weller 12", 65, 900)
    find("Weller 12 Year", 80, 900)
    find("weller 12 store pick", 300, 900)
    find("weller 12", None, 900)
    find("some unknown thing", 10, 900)
    seen = fields(worth("Weller 12 Year", 70, 900))["👀 Seen by members"]
    assert seen.startswith("**$65–$80** in 2 reports")
    assert "👀 Seen by members" not in fields(worth("Weller 12 Year", 70, 901))


def test_compare_does_not_pick_a_winner_without_scores():
    interaction = MagicMock()
    interaction.response.send_message = AsyncMock()
    asyncio.run(bot.compare.callback(interaction, "Weller Special Reserve", "Weller 12 Year"))
    text = str(interaction.response.send_message.call_args.kwargs["embed"].to_dict())
    assert "Not enough data" in text and "$33.95" in text


def test_dollars():
    assert [bot.dollars(v) for v in (None, 60, 33.95, 1499.95)] == ["Unknown", "$60", "$33.95", "$1,499.95"]


@pytest.mark.parametrize("typed, expected", [
    ("Old Forester Tribute", "Old Forester Tribute Series 2026"),
    ("of presidents choice", "Old Forester President's Choice Bourbon"),
    ("knob creek 12 cask strength", "Knob Creek 12 Year Cask Strength"),
    ("1792 XV", "1792 XV"),
    ("jack daniels", "Jack Daniel's Old No. 7"),
    ("knob creek 12", "Knob Creek 12 Year"),
    ("four roses single barrel", "Four Roses Single Barrel"),
    ("michters rye", "Michter's US*1 Rye"),
    ("michters barrel strength rye", "Michter's US*1 Barrel Strength Rye"),
    ("jd heroes rye", "Jack Daniel's Heroes Selection Barrel Proof Rye 2026"),
    ("oak encore", "Bardstown Bourbon Company Oak Encore"),
    ("stranahan's snowflake", "Stranahan's Snowflake Mt. Lincoln"),
])
def test_recent_releases_are_found_by_their_usual_names(typed, expected):
    name, data = bot.find_exact_bottle(typed)
    assert name == expected
    assert data["proof"] and data["msrp"]


def test_no_nickname_points_to_two_detailed_bottles():
    owners = {}

    for name, data in DATA.items():
        if "proof" in data:
            for label in {bot.normalize(label) for label in (name, *bot.bottle_aliases(data))}:
                owners.setdefault(label, []).append(name)

    assert {label: names for label, names in owners.items() if len(names) > 1} == {}
