import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

import bot


@pytest.mark.parametrize("text", [
    "shit", "SHID", "shiz", "shi", "Shiiiii", "oh shittttt!", "shidddd", "shizzzz", "shiiiiit", "shyt", "shiet", "sheeeeit", "no shit?",
])
def test_shid_and_friends_post_the_photo(text):
    assert "shid.jpg" in [name for _, name in bot.matching_chat_trigger_images(text)]


@pytest.mark.parametrize("text", ["ship it", "shift", "shin", "shine", "she", "shy", "shed", "sheet", "bullshit", "Yoshi", "sushi", "shiitake", "Shields"])
def test_ordinary_words_do_not(text):
    assert "shid.jpg" not in [name for _, name in bot.matching_chat_trigger_images(text)]


def test_it_posts_once_a_day_for_the_whole_server(monkeypatch, tmp_path):
    clock = [1_800_000_000.0]
    monkeypatch.setattr(bot.time, "time", lambda: clock[0])
    monkeypatch.setattr(bot, "DAILY_TRIGGERS_PATH", tmp_path / "daily_triggers.json")

    def post(text, channel=78, guild=1):
        bot._chat_trigger_last_sent.clear()  # what a restart forgets
        message = MagicMock(content=text)
        message.guild.id, message.channel.id = guild, channel
        message.channel.send = AsyncMock()
        asyncio.run(bot.maybe_send_chat_trigger_image(message))
        return [f.filename for call in message.channel.send.await_args_list for f in call.kwargs["files"]]

    assert post("shit, my uncle died") == []  # bad news doesn't use up the day
    assert post("shiiiit") == ["shid.jpg"]
    assert post("shiiiit", channel=79) == []
    assert post("shiiiit", guild=2) == ["shid.jpg"]
    pour = post("pour them all")
    assert "santa.jpg" in pour and "shid.jpg" not in pour
    assert post("shit that's mid") == [name for _, name in bot.matching_chat_trigger_images("mid")]
    clock[0] += 24 * 3600 - 1
    assert post("shiiiit") == []
    clock[0] += 2
    assert post("shiiiit") == ["shid.jpg"]
