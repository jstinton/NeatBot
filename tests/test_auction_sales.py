"""All sales here are made up."""
import asyncio
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import test_fixes  # noqa: F401  sets a test token and temp databases before bot is imported
import auction_sales as auctions
import bot

TODAY = date(2027, 1, 15)
MATCHER = auctions.Matcher(bot.BOTTLES)
HEADER = "Lot Title,Final Bid,Sale Date,Bottle Size,Lot Link\n"


def read(rows, header=HEADER):
    return auctions.read_sales((header + rows).encode(), TODAY)


@pytest.fixture
def cog(tmp_path):
    fake = MagicMock(allocation_db_path=tmp_path / "sales.db", bottles=bot.BOTTLES)
    fake.find_bottle, fake.find_exact_bottle = bot.find_bottle, bot.find_exact_bottle
    made = auctions.AuctionSalesCog(fake)
    made.today = lambda: TODAY
    asyncio.run(made.cog_load())
    return made


def click():
    interaction = MagicMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    return interaction


def upload(cog, rows, header=HEADER):
    raw, interaction = (header + rows).encode(), click()
    asyncio.run(cog.sales_import.callback(cog, interaction, SimpleNamespace(size=len(raw), read=AsyncMock(return_value=raw))))
    return interaction.followup.send.call_args.args[0]


def call(command, cog, *args):
    interaction = click()
    asyncio.run(command.callback(cog, interaction, *args))
    return interaction.response.send_message.call_args


def lots(count, title="Weller Antique 107", price=100, days_ago=10):
    return "".join(f'{title},{price + n},{TODAY - timedelta(days=days_ago)},750ml,\n' for n in range(count))


# ---------- Reading ----------

@pytest.mark.parametrize("text, price", [
    ("$1,250.00", 1250), ("500", 500), ("500 USD", 500), ("£500", None), ("", None), ("0", None), ("1.250,00", None), ("-5", None),
])
def test_prices(text, price):
    assert auctions.parse_price(text) == price


@pytest.mark.parametrize("text", ["2026-12-01", "12/1/2026", "Dec 1, 2026", "2026-12-02T03:00:00Z"])
def test_dates(text):
    assert auctions.parse_date(text) == date(2026, 12, 1)


@pytest.mark.parametrize("text, size", [("750ml", 750), ("750", 750), ("1.75L", 1750), ("70cl", 700), ("1 Liter", 1000), ("", None)])
def test_sizes(text, size):
    assert auctions.parse_size(text) == size


def test_rows_that_are_not_one_sold_bottle_are_left_out_and_counted():
    sales, left_out = read(
        "Blanton's,$90,2026-12-01,,\nBlanton's,,2026-12-01,,\nBlanton's,90,2028-01-01,,\n"
        "Set of 3 Blanton's,300,2026-12-01,,\n,90,2026-12-01,,\n,,,,\n"
    )
    assert len(sales) == 1
    assert sum(left_out.values()) == 4


def test_missing_columns_are_named():
    with pytest.raises(auctions.BadFile, match="final bid"):
        read("x,2026-01-01\n", "title,date\n")


def test_only_unicorn_links_are_kept():
    assert auctions.safe_link("https://www.unicornauctions.com/lot/abc")
    for bad in ("https://evil.example/lot", "javascript:alert(1)", "http://unicornauctions.com/x", "https://unicornauctions.com/x) hi"):
        assert auctions.safe_link(bad) is None


# ---------- Matching ----------

@pytest.mark.parametrize("title, name", [
    ("Weller Antique 107 Kentucky Straight Bourbon Whiskey 750ml", "Weller Antique 107"),
    ("Eagle Rare 17 Year Old 2014", "Eagle Rare 17 Year 2014"),
    ("1792 Full Proof 125 Proof", "1792 Full Proof"),
    ("1792 Full Proof 62.5% ABV", "1792 Full Proof"),
    ("1792 Full Proof 131 Proof", None),
    ("Weller Antique 107 Store Pick", None),
    ("Weller Antique 107 1998", None),
    ("Something Nobody Has Heard Of", None),
])
def test_matching_never_guesses(title, name):
    assert MATCHER.match(title) == name


def test_every_bottle_matches_its_own_name():
    wrong = {name: MATCHER.match(name) for name in bot.BOTTLES}
    wrong = {name: got for name, got in wrong.items() if got and bot.normalize(got) != bot.normalize(name)}
    assert not wrong


# ---------- Importing ----------

def test_importing_twice_adds_nothing(cog):
    rows = lots(2) + "Weller Antique 107,100,2026-12-01,750ml,\n" * 2
    assert "Added **4 new sales**. 4 matched" in upload(cog, rows)
    assert "Added **0 new sales**" in upload(cog, rows)


def test_a_mod_decision_covers_old_and_future_lots(cog):
    assert "1 didn't match" in upload(cog, "WellerZZ Mystery 750ml,150,2026-12-01,,\n")
    assert asyncio.run(auctions.waiting_titles(cog.bot.allocation_db_path)) == [("wellerzz mystery", 1)]
    assert "1 lot now" in call(cog.sales_match, cog, "wellerzz mystery", "Weller Antique 107").args[0]
    assert "1 matched" in upload(cog, "WellerZZ Mystery,175,2026-12-02,750ml,\n")
    assert len(asyncio.run(auctions.recent_sales(cog.bot.allocation_db_path, "Weller Antique 107", TODAY))) == 2


def test_ignored_titles_stop_waiting(cog):
    upload(cog, "Branded Hat,15,2026-12-01,,\n")
    assert "Ignoring 1 lot" in call(cog.sales_match, cog, "branded hat").args[0]
    assert asyncio.run(auctions.waiting_titles(cog.bot.allocation_db_path)) == []


def test_mod_commands_need_manage_server():
    for command in (auctions.AuctionSalesCog.sales_import, auctions.AuctionSalesCog.sales_match):
        with pytest.raises(discord.app_commands.MissingPermissions):
            command.checks[0](MagicMock(permissions=discord.Permissions.none()))


# ---------- What members see ----------

def test_comps_use_standard_sizes_from_the_last_year(cog):
    upload(cog, lots(5) + "Weller Antique 107,9999,2026-12-01,1.75L,\n" + "Weller Antique 107,9999,2020-12-01,750ml,\n")
    embed = call(cog.comps, cog, "Weller Antique 107").kwargs["embed"]
    assert "Median $102" in embed.description and "5 sales" in embed.description
    assert "$117.30" in embed.fields[0].value


def test_a_few_sales_get_a_warning_not_a_median(cog):
    upload(cog, lots(2))
    text = call(cog.comps, cog, "Weller Antique 107").kwargs["embed"].description
    assert "only 2 sales" in text and "Median" not in text


def test_trend_needs_enough_sales_on_both_sides(cog):
    upload(cog, lots(5, price=198) + lots(5, price=98, days_ago=300))
    fields = {field.name: field.value for field in call(cog.comps, cog, "Weller Antique 107").kwargs["embed"].fields}
    assert "Up 100%" in fields["Trend"]
    assert auctions.trend([(100, TODAY.isoformat(), None)] * 9, TODAY) is None


def test_no_sales_says_so(cog):
    assert "don't have any" in call(cog.comps, cog, "Weller Antique 107").args[0]


@pytest.mark.parametrize("command, args", [(bot.worth, (100,)), (bot.bottle, ())])
def test_worth_and_bottle_show_sales(cog, monkeypatch, command, args):
    upload(cog, lots(5))
    monkeypatch.setattr(bot.bot, "get_cog", lambda name: cog)
    interaction = click()

    async def run():
        await bot.init_allocation_db()
        await command.callback(interaction, "Weller Antique 107", *args)

    asyncio.run(run())
    embed = interaction.response.send_message.call_args.kwargs["embed"]
    assert any("auction sales" in field.name and "$102" in field.value for field in embed.fields)


def test_the_module_ships():
    assert "auction_sales.py" in (Path(bot.__file__).parent / "Dockerfile").read_text()
