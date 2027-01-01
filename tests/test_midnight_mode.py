import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

import test_fixes  # noqa: F401  sets a test token and temp databases before bot is imported
import midnight_mode as mm


def new_year(seconds=0, year=2027):
    return datetime(year, 1, 1, tzinfo=mm.CHICAGO) + timedelta(seconds=seconds)


def make_cog(now, **kwargs):
    fake = MagicMock(get_cog=lambda name: None, **kwargs)
    fake.is_tracker_channel = lambda channel: channel.name == "tracker"
    cog = mm.MidnightCog(fake)
    cog.now = lambda: now
    return cog


def say(cog, text, channel="general", is_bot=False):
    message = MagicMock(content=text, reply=AsyncMock(), add_reaction=AsyncMock(), mentions=[])
    message.author.bot, message.author.display_name = is_bot, "Tater_{x}"
    message.channel.id, message.channel.name = 5, channel
    asyncio.run(cog.on_message(message))
    return message


@pytest.mark.parametrize("when, on", [
    (new_year(-1), False), (new_year(0), True), (new_year(299), True), (new_year(300), False),
    (new_year(60, 2031), True), (datetime(2027, 1, 2, tzinfo=mm.CHICAGO), False), (datetime(2027, 7, 4, tzinfo=mm.CHICAGO), False),
])
def test_only_five_minutes_a_year(when, on):
    assert mm.is_unhinged(when) is on
    assert say(make_cog(when), "what a night").reply.called is on


def test_replies_are_paced_and_the_rest_get_an_emoji():
    cog = make_cog(new_year(60))
    first, second = say(cog, "woo"), say(cog, "woo again")
    assert "Tater" in first.reply.call_args.args[0]
    second.reply.assert_not_called()
    assert second.add_reaction.call_args.args[0] in mm.PARTY


def test_it_picks_the_right_kind_of_line():
    def deck(text):
        cog = make_cog(new_year(60))
        say(cog, text)
        return list(cog.decks)

    assert deck("Happy New Year!") == [id(mm.GREETING_LINES)]
    assert deck("neatbot are you ok") == [id(mm.CALLED_LINES)]
    assert deck("good pour") == [id(mm.LINES)]


def test_quiet_where_it_should_be():
    for text, kwargs in [("woo", {"channel": "tracker"}), ("woo", {"is_bot": True}), ("missing my dad, he passed away", {})]:
        message = say(make_cog(new_year(60)), text, **kwargs)
        message.reply.assert_not_called()
        message.add_reaction.assert_not_called()


def test_announcements(monkeypatch):
    general, sipping = MagicMock(id=1, send=AsyncMock()), MagicMock(id=2, send=AsyncMock())
    monkeypatch.setattr(mm, "post_channel", lambda guild: general)
    monkeypatch.setattr(mm, "game_channel", lambda guild: sipping)
    cog = make_cog(new_year(), guilds=[MagicMock()])

    async def run():
        for second in range(-20, 400, 5):
            await cog.announce(new_year(second))

    asyncio.run(run())
    for channel in (general, sipping):
        assert channel.send.await_count == len(mm.ANNOUNCEMENTS)
        assert "2027" in channel.send.await_args_list[0].args[0] and "2027" in channel.send.call_args.args[0]

    monkeypatch.setattr(mm, "game_channel", lambda guild: None)
    asyncio.run(make_cog(new_year(), guilds=[MagicMock()]).announce(new_year(15)))
    assert general.send.await_count == len(mm.ANNOUNCEMENTS) + 1


def test_every_line_fills_in():
    for line in mm.LINES + mm.GREETING_LINES + mm.CALLED_LINES + [text for _, text in mm.ANNOUNCEMENTS]:
        assert "{" not in line.format(name="Tater", year=2027)


def test_wakes_up_on_time():
    assert mm.seconds_until_next(new_year(-60)) == 75
    assert mm.seconds_until_next(new_year(299)) == 1
    assert mm.seconds_until_next(new_year(300)) > 360 * 86400
