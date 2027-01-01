import pytest

import test_fixes  # noqa: F401  sets a test token and temp databases before bot is imported
import bot


@pytest.mark.parametrize("text, posts", [
    ("KOK", True), ("kok!", True), ("that's a Kok move", True), ("kook", False), ("kokomo", False), ("Bangkok", False),
])
def test_kok(text, posts):
    assert ("kok.jpg" in [name for _, name in bot.matching_chat_trigger_images(text)]) is posts
