import pytest

import test_fixes  # noqa: F401  sets a test token and temp databases before bot is imported
import bot


@pytest.mark.parametrize("text, posts", [
    ("Pablo!", True), ("grabbed an RC today", True), ("rc's new pick", True), ("Rare Character rye", True),
    ("RC Cola", False), ("my kid's RC car", False), ("arc", False), ("src", False), ("a rare bottle", False),
])
def test_pablo(text, posts):
    assert ("pablo.jpg" in [name for _, name in bot.matching_chat_trigger_images(text)]) is posts
