import asyncio
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

os.environ.setdefault("BEARS_LAST_GAME_PATH", str(Path(tempfile.mkdtemp()) / "bears.json"))
sys.path.insert(0, str(Path(__file__).parent.parent))

import bears  # noqa: E402


@pytest.fixture(autouse=True)
def state_files(tmp_path, monkeypatch):
    monkeypatch.setattr(bears, "LAST_GAME_PATH", tmp_path / "last.json")
    monkeypatch.setattr(bears, "CELEBRATED_PATH", tmp_path / "celebrated.json")
    monkeypatch.setattr(bears, "SPORTS_CHANNEL_ID", "")


def game(**changes):
    return {
        "state": "post", "detail": "Final", "us": 24, "them": 17, "opp": "Packers",
        "opp_full": "Green Bay Packers", "home": True, "link": None, "kickoff": time.time() - 3 * 3600, **changes,
    }


def channel(name, allowed=True):
    made = MagicMock()
    made.name = name
    made.send = AsyncMock()
    made.permissions_for.return_value = MagicMock(
        view_channel=allowed, send_messages=allowed, embed_links=allowed, attach_files=allowed
    )
    return made


def cog_for(*channels):
    guild = MagicMock(id=1, text_channels=list(channels))
    return bears.BearsCog(MagicMock(guilds=[guild]))


def celebrate(cog, current):
    cog.cached = current
    asyncio.run(cog.celebrate_win())


def test_win_posts_once_in_sports_even_after_a_restart():
    general, sports = channel("general"), channel("🏈sports")
    celebrate(cog_for(general, sports), game())
    celebrate(cog_for(general, sports), game())
    sports.send.assert_awaited_once()
    general.send.assert_not_called()
    embed = sports.send.call_args.kwargs["embeds"][0]
    assert "Bears 24" in embed.fields[0].value and "Green Bay Packers 17" in embed.fields[0].value


@pytest.mark.parametrize("changes", [
    {"us": 10}, {"us": 17}, {"state": "in"}, {"us": None}, {"kickoff": None},
    {"kickoff": time.time() - 3 * 86400},
])
def test_no_post_unless_it_is_a_fresh_win(changes):
    sports = channel("sports")
    celebrate(cog_for(sports), game(**changes))
    sports.send.assert_not_called()


def test_failed_post_is_retried():
    sports = channel("sports")
    sports.send.side_effect = [OSError("down"), None]
    cog = cog_for(sports)
    celebrate(cog, game())
    celebrate(cog, game())
    celebrate(cog, game())
    assert sports.send.await_count == 2


def test_channel_choice():
    def chosen(*channels):
        return bears.sports_channel(MagicMock(text_channels=list(channels)))

    talk, sports = channel("sports-talk"), channel("🏀│sports")
    assert chosen(talk, sports) is sports
    assert chosen(talk, channel("sports", allowed=False)) is talk
    assert chosen(channel("general"), channel("esports")) is None


def test_both_feeds_agree_on_kickoff():
    want = datetime(2026, 12, 28, 1, 20, tzinfo=timezone.utc).timestamp()
    espn = bears.parse_event({"date": "2026-12-28T01:20Z", "competitions": [{"competitors": [
        {"team": {"abbreviation": "CHI"}, "score": "24"}, {"team": {"abbreviation": "GB"}, "score": "17"}]}]})
    tsdb = {"strHomeTeam": "Chicago Bears", "strAwayTeam": "Green Bay Packers", "dateEvent": "2026-12-28", "strTime": "01:20:00"}
    assert espn["kickoff"] == want
    assert bears.parse_tsdb_event(tsdb)["kickoff"] == want
    assert bears.parse_tsdb_event({**tsdb, "strTimestamp": "2026-12-28T01:20:00"})["kickoff"] == want


def test_every_celebration_line_formats():
    for line in bears.CELEBRATION_LINES:
        text = line.format(us=24, them=17, opp="Packers")
        assert "24" in text and "17" in text and "Packers" in text
