import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import test_fixes  # noqa: F401  sets a test token and temp databases before bot is imported
import auto_reactions as ar
import bot
import easter_eggs
import midnight_mode


def place(name, parent=None, id=5):
    return SimpleNamespace(id=id, name=name, parent=parent, category=None, send=AsyncMock())


def post(text, channel):
    message = MagicMock(content=text, channel=channel, attachments=[], reply=AsyncMock(), add_reaction=AsyncMock(), poll=None)
    message.author.bot, message.author.display_name = False, "Joe"
    return message


@pytest.mark.parametrize("name", [
    "buy-sell-trade", "💰buy-sell-trade💰", "Buy / Sell / Trade", "buy-sell-and-trade", "buying-selling-trading",
    "𝐛𝐮𝐲-𝐬𝐞𝐥𝐥-𝐭𝐫𝐚𝐝𝐞", "bst", "🥃・bst", "b-s-t", "bst-testing",
])
def test_the_buy_sell_trade_channel_is_quiet(name):
    assert ar.is_quiet_channel(place(name))
    assert ar.is_quiet_channel(place("RR15 for Weller 12", parent=place(name)))


@pytest.mark.parametrize("name", ["general", "trades", "best-pours", "bottle-review", "allocation-tracker", "club-store"])
def test_other_channels_are_not(name):
    assert not ar.is_quiet_channel(place(name))


def test_a_channel_can_be_set_by_id(monkeypatch):
    monkeypatch.setattr(ar, "QUIET_CHANNEL_IDS", {"77"})
    assert ar.is_quiet_channel(place("marketplace", id=77))
    assert ar.is_quiet_channel(place("a thread", parent=place("marketplace", id=77)))
    assert not ar.is_quiet_channel(place("marketplace", id=78))


@pytest.mark.parametrize("name, active", [("general", True), ("buy-sell-trade", False)])
def test_nothing_is_said_there(monkeypatch, name, active):
    monkeypatch.setattr(ar.random, "randrange", lambda odds: 0)
    monkeypatch.setattr(midnight_mode, "is_unhinged", lambda now: True)
    bot._chat_trigger_last_sent.clear()
    fake = MagicMock(bottles={}, is_tracker_channel=lambda channel: False)
    reactions = ar.AutoReactionCog(fake)
    fake.get_cog.return_value = None  # midnight mode has to stay quiet even with AUTO_REACTIONS=off
    eggs = easter_eggs.EasterEggCog(fake)
    channel = place(name)

    async def run():
        images, emoji, egg, midnight = (post(text, channel) for text in ("fellas", "pappy", "is it worth it", "hello"))
        await bot.maybe_send_chat_trigger_image(images)
        await reactions.on_message(emoji)
        await eggs.on_message(egg)
        await midnight_mode.MidnightCog(fake).on_message(midnight)
        return [channel.send.called, emoji.add_reaction.called, egg.reply.called, midnight.reply.called]

    assert asyncio.run(run()) == [active] * 4


@pytest.mark.parametrize("name, active", [("general", True), ("buy-sell-trade", False)])
def test_reactions_there_start_nothing(name, active):
    channel = place(name)
    channel.fetch_message = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), "gone"))
    fake = MagicMock(bottles={}, is_tracker_channel=lambda channel: False)
    fake.get_channel.return_value = channel
    fresh = discord.utils.time_snowflake(discord.utils.utcnow())
    payload = MagicMock(emoji="🥔", guild_id=9, message_id=fresh, channel_id=5, user_id=7)
    asyncio.run(easter_eggs.EasterEggCog(fake).on_raw_reaction_add(payload))
    assert channel.fetch_message.called == active
