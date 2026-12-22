import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import aiosqlite
import pytest

import test_fixes  # noqa: F401  sets temp databases before referrals is imported
import referrals as ref

JON, NEATSIPPER = "1298483086845284373", "459815480425840650"
END = datetime(2027, 1, 1, 5, 59, 59, tzinfo=timezone.utc)  # Dec 31, 11:59:59pm in Chicago


@pytest.fixture
def cog(tmp_path):
    cog = ref.ReferralCog(MagicMock())
    cog.db_path = tmp_path / "referrals.db"
    asyncio.run(cog.init_db())
    return cog


def join(cog, *joins):
    """joins: (inviter_id, joined_at) or (inviter_id, joined_at, left_at)"""
    async def run():
        async with aiosqlite.connect(cog.db_path) as db:
            for number, (inviter, joined, *left) in enumerate(joins):
                await db.execute(
                    "INSERT INTO referrals VALUES ('9', ?, 'x', ?, NULL, 'invite', ?, ?)",
                    (str(1000 + number), inviter, ref.to_db_time(joined), ref.to_db_time(left[0]) if left else None),
                )
            await db.commit()

    asyncio.run(run())


def test_contest_runs_through_december_31():
    assert ref.contest_end_from(ref.EXTENDED_END) == END
    assert not ref.contest_over(END) and ref.contest_over(END + timedelta(seconds=1))


def test_the_original_date_gets_the_extension_but_other_dates_are_kept():
    assert ref.contest_end_from("2026-12-15T23:59:59-06:00") == END
    assert ref.contest_end_from("2026-12-16T05:59:59Z".replace("Z", "+00:00")) == END
    assert ref.contest_end_from("2027-03-01T00:00:00-06:00") == datetime(2027, 3, 1, 6, tzinfo=timezone.utc)


def test_hosts_are_left_out_and_everyone_moves_up(cog, monkeypatch):
    monkeypatch.setattr(ref, "CONTEST_END", END)
    late = END - timedelta(days=5)  # after the original closing date
    join(cog, *[(JON, late)] * 5, *[(NEATSIPPER, late)] * 4, ("1", late), ("1", late), ("2", late),
         ("2", late, late + timedelta(hours=1)), ("3", END + timedelta(seconds=1)))
    assert [(row["inviter_id"], row["total"]) for row in asyncio.run(cog.standings(9))] == [("1", 2), ("2", 1)]
    embed, winners = asyncio.run(cog.winners_embed(MagicMock(id=9)))
    assert [row["inviter_id"] for row in winners] == ["1", "2"]
    assert JON not in str(embed.to_dict()) and NEATSIPPER not in str(embed.to_dict())


@pytest.mark.parametrize("user_id, text", [(int(JON), "Not eligible"), (int(NEATSIPPER), "Not eligible"), (1, "#1")])
def test_stats(cog, user_id, text):
    join(cog, (JON, END - timedelta(days=30)), ("1", END - timedelta(days=30)))
    interaction = MagicMock()
    interaction.guild.id, interaction.user.id = 9, user_id
    interaction.response.send_message = AsyncMock()
    asyncio.run(cog.referral_stats.callback(cog, interaction, None))
    assert text in str(interaction.response.send_message.call_args.kwargs["embed"].to_dict())
