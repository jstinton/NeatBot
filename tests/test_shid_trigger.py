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


def test_it_rests_fifteen_minutes_and_skips_bad_news(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(bot.time, "monotonic", lambda: clock[0])
    bot._chat_trigger_last_sent.clear()

    def post(text):
        message = MagicMock(content=text)
        message.channel.id = 78
        message.channel.send = AsyncMock()
        asyncio.run(bot.maybe_send_chat_trigger_image(message))
        return message.channel.send.await_count

    assert post("shit, my uncle died") == 0
    assert post("shiiiit") == 1
    clock[0] += 899
    assert post("shiiiit") == 0
    clock[0] += 2
    assert post("shiiiit") == 1
