import asyncio
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

os.environ["HOLIDAY_STATE_PATH"] = str(Path(tempfile.mkdtemp()) / "holidays.json")

import holiday_posts as hp  # noqa: E402

UTC = timezone.utc
MIDNIGHT = datetime(2027, 1, 1, 6, tzinfo=UTC)  # midnight in Chicago
CHRISTMAS = datetime(2026, 12, 25, 14, tzinfo=UTC)  # 8am in Chicago


@pytest.fixture(autouse=True)
def fresh_state():
    hp.STATE_PATH.unlink(missing_ok=True)


def make_bot(error=None):
    channel = MagicMock(send=AsyncMock(side_effect=error))
    channel.name = "general"
    guild = MagicMock(id=9, text_channels=[channel], system_channel=None)
    return MagicMock(guilds=[guild]), channel


def test_posts_are_due_at_the_right_moment():
    second = timedelta(seconds=1)
    assert hp.due_posts(MIDNIGHT - second) == []
    assert hp.due_posts(MIDNIGHT) == [("new-year", 2027)]
    assert hp.due_posts(MIDNIGHT + timedelta(hours=3)) == []
    assert hp.due_posts(CHRISTMAS - second) == []
    assert hp.due_posts(CHRISTMAS) == [("christmas", 2026)]


def test_the_loop_wakes_exactly_at_midnight():
    assert hp.seconds_until_next(MIDNIGHT - timedelta(seconds=90)) == 90
    assert hp.seconds_until_next(MIDNIGHT - timedelta(hours=2)) == 7200


def test_posts_once_even_after_a_restart():
    bot, channel = make_bot()
    assert asyncio.run(hp.HolidayCog(bot).post_due(MIDNIGHT))
    assert asyncio.run(hp.HolidayCog(bot).post_due(MIDNIGHT + timedelta(minutes=5)))
    assert channel.send.await_count == 1
    assert "2027" in channel.send.call_args.kwargs["content"]


def test_a_failed_post_is_retried():
    bot, channel = make_bot(error=discord.HTTPException(MagicMock(status=500), "oops"))
    cog = hp.HolidayCog(bot)
    assert not asyncio.run(cog.post_due(CHRISTMAS))
    channel.send.side_effect = None
    assert asyncio.run(cog.post_due(CHRISTMAS))
    assert channel.send.await_count == 2


@pytest.mark.parametrize("key", hp.HOLIDAYS)
def test_posts_fit_discord_limits(key):
    message = hp.HolidayCog.message(key, 2027)
    assert len(message["content"]) <= 2000
    assert sum(len(embed) for embed in message["embeds"]) <= 6000
    assert all(len(embed.title) <= 256 and len(embed.description) <= 4096 for embed in message["embeds"])

    if "file" in message:
        assert (hp.ASSETS / message["file"].filename).stat().st_size < 9 * 1024 * 1024


def test_docker_image_includes_every_module():
    root = Path(hp.__file__).parent
    dockerfile = (root / "Dockerfile").read_text()
    assert all(path.name in dockerfile for path in root.glob("*.py"))


def named_channel(name):
    channel = MagicMock()
    channel.name = name
    return channel


def test_posts_go_to_general_not_general_barrel_picks():
    picks, general, system = map(named_channel, ["🛢general-barrel-picks", "💬general", "welcome"])
    assert hp.post_channel(MagicMock(text_channels=[picks, general], system_channel=system)) is general
    assert hp.post_channel(MagicMock(text_channels=[picks], system_channel=system)) is system
