import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import test_fixes  # noqa: F401  sets a test token and temp databases before bot is imported
import auto_reactions as ar
import bot


@pytest.fixture(autouse=True)
def no_luck(monkeypatch):
    monkeypatch.setattr(ar.random, "randrange", lambda odds: 1)


def place(name="general", parent=None, category=None):
    return SimpleNamespace(id=5, name=name, parent=parent, category=category)


def make_cog():
    fake = MagicMock(bottles=bot.BOTTLES, price_verdict=bot.price_verdict)
    fake.user.id = 1
    fake.is_tracker_channel = lambda channel: channel.name == "tracker"
    fake.bottle_details = lambda name: bot.with_main_details(name, bot.BOTTLES[name])[0]
    return ar.AutoReactionCog(fake)


def post(text="", photo=False, channel=None, is_bot=False):
    files = [SimpleNamespace(content_type="image/png")] if photo else []
    message = MagicMock(content=text, attachments=files, channel=channel or place(), add_reaction=AsyncMock(), poll=None, reactions=[])
    message.author.bot = is_bot
    return message


def reaction_to(text="", cog=None, **kwargs):
    message = post(text, **kwargs)
    asyncio.run((cog or make_cog()).on_message(message))
    return message.add_reaction.call_args.args[0] if message.add_reaction.called else None


@pytest.mark.parametrize("text, emoji", [
    ("Weller Special Reserve for $30 at LV", "🔥"),
    ("they want $250 for Weller Special Reserve lol", "💀"),
    ("saw some Pappy", "🚨"), ("MALÖRT time", "🤢"), ("so smooth", "🙄"), ("can anyone mule this?", "🫏"),
    ("If you’re muleing more than one...yo.", "🫏"), ("muling it", "🫏"), ("mulein' for Nick", "🫏"), ("mulling it over", None), ("mulled wine", None),
    ("love Buffalo Trace", "🦬"), ("grabbed some BT", "🦬"), ("btw I left", None), ("WT is solid", "🦃"), ("WT101 night", "🦃"), ("wtf", None), ("Wild Turkey tonight", "🦃"), ("Russell’s fan", "🦃"), ("Four Roses", "🌹"),
    ("found a dusty", "🕸️"), ("that's hazmat", "☢️"), ("dust it off", None),
    ("just a normal message", None),
    ("Weller Special Reserve sample $30", None),  # not a bottle price
    ("Weller Special Reserve or Larceny for $30?", None),  # which one?
    ("Weller Special Reserve $30, was $45", None),
    ("my dad passed away, he loved pappy", None),
    ("raffle: pappy, react to enter", None),
])
def test_choices(text, emoji):
    assert reaction_to(text) == emoji


def test_photos_need_a_hint():
    assert reaction_to("today's haul", photo=True) == "🥃"
    assert reaction_to("Weller Special Reserve", photo=True) == "🥃"
    assert reaction_to("my dog", photo=True) is None
    assert reaction_to("", photo=True) is None


def test_random_stare(monkeypatch):
    monkeypatch.setattr(ar.random, "randrange", lambda odds: 0)
    assert reaction_to("just a normal message") == "👀"
    assert reaction_to("the funeral is friday") is None


def test_quiet_places():
    for channel in (place("tracker"), place("📦orders"), place("mod-chat"), place("thread", parent=place("orders")), place("x", category=place("Admin"))):
        assert reaction_to("saw some Pappy", channel=channel) is None
    assert reaction_to("saw some Pappy", channel=place("modern-whiskey")) == "🚨"
    assert reaction_to("Nawrrr", channel=place("admin-bot-testing", category=place("Admin"))) == "🇷"
    assert reaction_to("Nawrrr", channel=place("admin-chat")) is None
    assert reaction_to("saw some Pappy", is_bot=True) is None


def test_channel_cooldown():
    cog = make_cog()
    assert reaction_to("saw some Pappy", cog) == "🚨"
    assert reaction_to("so smooth", cog) is None
    cog.last_reacted.clear()
    assert reaction_to("Pappy again", cog) is None
    assert reaction_to("so smooth", cog) == "🙄"


def pile_on(emoji="😂", text="hi", count=3, me=False, times=3, age=timedelta(0), channel=None):
    cog, message = make_cog(), post(text)
    message.reactions = [SimpleNamespace(emoji=emoji, count=count, me=me)]
    where = channel or place()
    where.fetch_message = AsyncMock(return_value=message)
    cog.bot.get_channel = lambda _id: where
    when = discord.utils.time_snowflake(discord.utils.utcnow() - age)
    for user in range(times):
        asyncio.run(cog.on_raw_reaction_add(SimpleNamespace(emoji=emoji, guild_id=9, user_id=10 + user, message_id=when, channel_id=5)))
    return message.add_reaction.call_count


def test_pile_on():
    assert pile_on() == 1
    assert pile_on(times=6, count=6) == 1
    assert pile_on(times=2) == 0
    assert pile_on(count=1) == 0  # some were taken back
    assert pile_on(me=True) == 0
    assert pile_on(emoji="🥔") == 0
    assert pile_on(emoji="✅") == 0
    assert pile_on(emoji="1️⃣") == 0
    assert pile_on(text="react to vote") == 0
    assert pile_on(age=timedelta(days=5)) == 0
    assert pile_on(channel=place("orders")) == 0


def test_missing_permission_is_harmless():
    message = post("saw some Pappy")
    message.add_reaction.side_effect = discord.Forbidden(MagicMock(status=403, reason="no"), "no")
    asyncio.run(make_cog().on_message(message))


def all_reactions(text, cog):
    message = post(text)
    asyncio.run(cog.on_message(message))
    return [call.args[0] for call in message.add_reaction.call_args_list]


def test_every_nawr_and_yawr_is_spelled_out():
    cog = make_cog()
    for text in ("nawr", "NAWRRRRRR", "naaawrrr dude", "nawwwr.", "naur", "nawr, pappy is mid", "yawr or nawr"):
        assert all_reactions(text, cog) == ["❌", "👎", "🇳", "🇦", "🇼", "🇷"]
    for text in ("yawr", "YAWRRRR", "yaaawr dude", "yaur"):
        assert all_reactions(text, cog) == ["✅", "👍", "🇾", "🇦", "🇼", "🇷"]
    for text in ("naw", "gnawr", "nawrth", "nah", "yaw", "yawn", "your", "yard", "raffle: yawr if you're in"):
        assert all_reactions(text, cog) == []
    assert reaction_to("yawr", cog, channel=place("mod-chat")) is None
    assert reaction_to("saw some Pappy", cog) == "🚨"  # neither uses up the channel's turn


def test_every_blantons_gets_a_horse_and_a_potato():
    cog = make_cog()
    for text in ("Blantons", "found BLANTON'S today", "anyone have Blanton’s Gold?", "blanton", "pappy or blantons"):
        assert all_reactions(text, cog) == ["🐴", "🥔"]
    assert all_reactions("Blanton's for $400", cog) == ["🐴", "🥔", "💀"]  # still gets its price verdict
    assert all_reactions("nawr, no blantons", cog) == ["❌", "👎", "🇳", "🇦", "🇼", "🇷", "🐴", "🥔"]
    assert all_reactions("raffle: Blanton's", cog) == []


def test_yawr_stops_if_a_reaction_is_refused():
    message = post("yawr")
    message.add_reaction.side_effect = discord.HTTPException(MagicMock(status=403), "no")
    asyncio.run(make_cog().on_message(message))
    assert message.add_reaction.call_count == 1
