import asyncio
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import test_fixes  # noqa: F401  sets a test token and temp databases before bot is imported
import bot

os.environ["EASTER_EGG_STATE_PATH"] = str(Path(tempfile.mkdtemp()) / "eggs.json")

import easter_eggs as eggs  # noqa: E402

UTC = timezone.utc


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    eggs.STATE_PATH.unlink(missing_ok=True)
    bot._chat_trigger_last_sent.clear()
    real_sleep = asyncio.sleep
    monkeypatch.setattr(eggs.asyncio, "sleep", lambda seconds: real_sleep(0))
    monkeypatch.setattr(eggs.random, "randrange", lambda odds: min(1, odds - 1))  # no lucky rolls unless a test asks


def make_cog(**kwargs):
    fake = MagicMock(bottles={"RR15": {}}, allocation_db_path=bot.ALLOCATION_DB_PATH, **kwargs)
    fake.is_tracker_channel = lambda channel: channel.name == "tracker"
    return eggs.EasterEggCog(fake)


def make_message(text, author=7, channel="general"):
    message = MagicMock(content=text, reply=AsyncMock(), reactions=[])
    message.author.id, message.author.bot, message.author.mention = author, False, f"<@{author}>"
    message.author.display_name = "Tater"
    message.guild.id = 9
    message.channel.id, message.channel.name = 5, channel
    message.channel.send = AsyncMock(return_value=MagicMock(edit=AsyncMock()))
    return message


def say(cog, text, **kwargs):
    message = make_message(text, **kwargs)
    asyncio.run(cog.on_message(message))
    return message


def test_phrases():
    cog = make_cog()
    say(cog, "saw a Pappy today").channel.send.assert_not_called()  # the TATER ALERT is retired
    assert "Magic Barrel" in say(cog, "is it worth it?").reply.call_args.args[0]
    sign = say(cog, "Last call!").channel.send.return_value
    assert "LAST CALL" in sign.edit.call_args.kwargs["content"]


def test_phrases_have_a_cooldown():
    cog = make_cog()
    say(cog, "last call")
    say(cog, "last call").channel.send.assert_not_called()


def test_ordinary_chat_and_the_tracker_channel_stay_quiet():
    cog = make_cog()

    for text, channel in [("nice pour", "general"), ("is it worth it", "tracker"), ("lastcall pappyland", "general")]:
        message = say(cog, text, channel=channel)
        message.channel.send.assert_not_called()
        message.reply.assert_not_called()


def test_done_buying_counter_survives_a_restart_and_resets_on_a_purchase():
    message = say(make_cog(), "I’m done buying bottles")
    assert "0 days" in message.reply.call_args.args[0]
    cog = make_cog()
    started = datetime.now(UTC) - timedelta(days=3, hours=1)
    assert "7" in cog.state["dry"]["9"]
    cog.state["dry"]["9"]["7"] = started.isoformat()
    message.channel.guild.id = 9
    asyncio.run(cog.on_allocation_logged(message.channel, message.author, "RR15"))
    assert "3 days" in message.channel.send.call_args.args[0]
    message.channel.send.reset_mock()
    asyncio.run(cog.on_allocation_logged(message.channel, message.author, "RR15"))
    message.channel.send.assert_not_called()


def test_golden_pour(monkeypatch):
    monkeypatch.setattr(eggs.random, "randrange", lambda odds: 0)
    cog = make_cog()
    assert "GOLDEN POUR" in say(cog, "hello").reply.call_args.kwargs["embed"].title
    say(cog, "hello again")
    assert make_cog().state["golden"]["9"]["7"] == 2


async def log_bottles(guild_id, entries):
    await bot.init_allocation_db()

    for user, bottle in entries:
        await bot.save_confirmed_allocation({
            "guild_id": str(guild_id), "channel_id": "1", "user_id": str(user), "username": "x",
            "bottle_name": bottle, "original_message": "", "message_id": "1",
        })


def test_angels_share_gives_everything_back(monkeypatch):
    monkeypatch.setattr(eggs.random, "randrange", lambda odds: 0)
    message = make_message("")
    message.channel.guild.id = 71

    async def run():
        await log_bottles(71, [(7, "A")] * 10)
        cog = make_cog()
        await cog.on_allocation_logged(message.channel, message.author, "A")
        return (await cog.year_stats(71, bot.allocation_year(), 7))["total"]

    assert asyncio.run(run()) == 10
    assert "9.80" in message.channel.send.call_args.args[0]
    assert "restored: **10**" in message.channel.send.return_value.edit.call_args.kwargs["content"]


BOT_ID = 1000


def react(cog, message, voters, message_id):
    reaction = MagicMock(count=len(voters), emoji="🥔")

    async def users():
        for voter in voters:
            yield MagicMock(id=voter, bot=voter == BOT_ID)

    reaction.users = users
    message.reactions = [reaction]
    cog.bot.get_channel.return_value.fetch_message = AsyncMock(return_value=message)
    payload = MagicMock(emoji="🥔", guild_id=9, message_id=message_id, channel_id=5)
    asyncio.run(cog.on_raw_reaction_add(payload))


def test_tater_court():
    cog, message = make_cog(), make_message("look at my shelf")
    fresh = discord.utils.time_snowflake(datetime.now(UTC))
    react(cog, message, [1, 2, 3, 4], fresh)
    react(cog, message, [1, 2, 3, 4, 7], fresh)  # the author's own potato does not count
    react(cog, message, [1, 2, 3, 4, BOT_ID], fresh)  # nor does the bot's, from a Blanton's
    message.reply.assert_not_called()
    react(cog, message, [1, 2, 3, 4, 5], fresh)
    react(cog, message, [1, 2, 3, 4, 5, 6], fresh)
    assert message.reply.await_count == 1
    old = discord.utils.time_snowflake(datetime.now(UTC) - timedelta(days=30))
    react(cog, message, [1, 2, 3, 4, 5], old)
    assert message.reply.await_count == 1


def test_wrapped():
    async def run():
        await log_bottles(72, [(7, "Stagg"), (7, "RR15"), (7, "RR15"), (8, "Blanton's")])
        cog, year = make_cog(), bot.allocation_year()
        user = MagicMock(id=7, mention="<@7>")
        nobody = MagicMock(id=99, mention="<@99>")
        return [
            await cog.personal_wrapped(72, user, year), await cog.personal_wrapped(72, nobody, year),
            await cog.server_wrapped(72, year), await cog.server_wrapped(73, year),
        ]

    mine, nobody, server, empty = asyncio.run(run())
    fields = {field.name: field.value for field in mine.fields}
    assert fields["🥃 Bottles logged"] == "**3** (2 different)"
    assert fields["❤️ Top bottle"] == "RR15 ×2"
    assert fields["🏆 Server rank"] == "#1 of 2"
    assert "Casual Spud" in fields["Your tater level"]
    assert "zero" in nobody.description
    assert "<@7> — **3**" in next(f.value for f in server.fields if "hunters" in f.name)
    assert len(empty.fields) == 1


def test_schedule():
    friday = datetime(2027, 1, 8, 23, 0, tzinfo=UTC)  # 5pm in Chicago
    assert eggs.scheduled_posts(friday - timedelta(seconds=1)) == []
    assert eggs.scheduled_posts(friday) == [("friday", "2027-01-08")]
    assert eggs.scheduled_posts(friday + timedelta(hours=2)) == []
    assert eggs.scheduled_posts(datetime(2026, 12, 30, 18, tzinfo=UTC)) == [("wrapped", "2026-12-30")]


def test_scheduled_post_goes_out_once():
    channel = MagicMock(send=AsyncMock())
    channel.name = "general"
    guild = MagicMock(id=9, text_channels=[channel])
    friday = datetime(2027, 1, 8, 23, 0, tzinfo=UTC)

    for _ in range(2):
        asyncio.run(make_cog(guilds=[guild]).post_due(friday))

    assert channel.send.await_count == 1
    assert "RR15" in channel.send.call_args.kwargs["embed"].description


def test_april_fools():
    assert bot.is_april_fools(datetime(2027, 4, 1, 12, tzinfo=UTC))
    assert not bot.is_april_fools(datetime(2027, 4, 1, 4, tzinfo=UTC))  # still March 31 in Chicago


def test_chat_images_have_a_cooldown():
    def post(text, channel_id=5):
        message = make_message(text)
        message.channel.id = channel_id
        asyncio.run(bot.maybe_send_chat_trigger_image(message))
        return message.channel.send.await_count

    assert post("nerd") == 1
    assert post("nerd") == 0
    assert post("nerd", channel_id=6) == 1
    assert post("pour them all") > 1
    assert post("pour them all") == 0


def test_confirming_an_allocation_tells_the_easter_eggs(monkeypatch):
    dispatch = MagicMock()
    monkeypatch.setattr(bot.bot, "dispatch", dispatch)
    monkeypatch.setattr(bot, "claim_and_save_allocation", AsyncMock(return_value=("saved", {"bottle_name": "RR15"})))
    monkeypatch.setattr(bot, "allocation_rank_context", AsyncMock(return_value=(None, None, None)))
    interaction = MagicMock()
    interaction.response.edit_message = AsyncMock()
    asyncio.run(bot.AllocationConfirmButton("ab").callback(interaction))
    dispatch.assert_called_once_with("allocation_logged", interaction.channel, interaction.user, "RR15")


def test_last_call_only_fires_as_the_whole_message():
    for text in ("last call", "LAST CALL!!!", "🛎️ last call 🛎️"):
        assert say(make_cog(), text).channel.send.await_count == 1

    for text in ("last call?", "when is last call at Whaddapoolooza", "missed last call"):
        say(make_cog(), text).channel.send.assert_not_called()


@pytest.mark.parametrize("text", [
    "just one bottle", "don’t tell my wife", "it was on sale", "I got a guy", "nice ankles",
    "I don’t need another", "I really don't need it", "for the collection", "it's an investment",
    "saving it for a special occasion", "just a neck pour", "hidden gem", "total sleeper", "I take it on the rocks",
    "with ice", "Fireball",
])
def test_quips(text):
    cog = make_cog()
    assert say(cog, text).reply.await_count == 1
    say(cog, text).reply.assert_not_called()  # cooldown


def test_common_words_only_answer_sometimes(monkeypatch):
    cog = make_cog()
    say(cog, "so smooth, you tater").reply.assert_not_called()
    monkeypatch.setattr(eggs.random, "randrange", lambda odds: 0)
    assert say(cog, "so smooth").reply.await_count == 1


def test_store_picks_trust_me_and_toes_only_answer_sometimes(monkeypatch):
    for text in ("new store pick", "trust me", "toes", "nice feet"):
        monkeypatch.setattr(eggs.random, "randrange", lambda odds: 1)
        say(make_cog(), text).reply.assert_not_called()
        monkeypatch.setattr(eggs.random, "randrange", lambda odds: 0)
        assert say(make_cog(), text).reply.await_count == 1

    for text in ("6 feet of snow", "tiptoes", "10feet"):
        assert not say(make_cog(), text).reply.call_args_list or "Ankles" not in str(say(make_cog(), text).reply.call_args)


def test_special_occasion_names_today():
    reply = say(make_cog(), "it's for a special occasion").reply.call_args.args[0]
    assert "{day}" not in reply and "day" in reply


def test_bad_news_gets_no_quips():
    say(make_cog(), "my dad passed away, saved this for a special occasion").reply.assert_not_called()


def test_quips_leave_ordinary_chat_and_the_tracker_alone():
    for text in ("just one bottle left at LV", "I have a guyser", "smoother", "crankles", "slurpee", "what a tater",
                 "I don't need it to be fancy", "with ice cream", "sleeper sofa"):
        say(make_cog(), text).reply.assert_not_called()

    say(make_cog(), "slurp, just one bottle", channel="tracker").reply.assert_not_called()


def test_what_should_i_open_sticks_to_its_answer(monkeypatch):
    cog = make_cog()
    monkeypatch.setattr(cog, "pour_list", lambda: ["RR15"])
    assert "RR15" in say(cog, "what should I open tonight").reply.call_args.args[0]
    monkeypatch.setattr(cog, "pour_list", lambda: ["Stagg"])
    monkeypatch.setattr(cog, "ready", lambda *args: True)
    assert "RR15" in say(cog, "what should i open").reply.call_args.args[0]
    assert "Stagg" in say(cog, "what should i open", author=8).reply.call_args.args[0]


def click(user_id, score=5, owner=7, message_id=100, send=None):
    interaction = MagicMock()
    interaction.user.id, interaction.user.mention, interaction.message.id = user_id, f"<@{user_id}>", message_id
    interaction.message.delete = AsyncMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    interaction.channel.send = send or AsyncMock()

    async def run():
        await eggs.SlurpButton(owner, score).callback(interaction)

    asyncio.run(run())
    return interaction


def test_slurp_prompt_has_the_image_and_five_buttons():
    cog = make_cog()
    sent = say(cog, "that was a SLURP").reply.call_args.kwargs
    assert sent["file"].filename == "slurp.png" and sent["embed"].image.url == "attachment://slurp.png"
    ids = [item.custom_id for item in sent["view"].children]
    assert ids == [f"slurp:7:{score}" for score in range(1, 6)]
    assert all(eggs.SlurpButton.__discord_ui_compiled_template__.fullmatch(custom_id) for custom_id in ids)
    say(cog, "slurp").reply.assert_not_called()
    assert say(cog, "slurp", author=8).reply.await_count == 1


def test_only_the_person_who_slurped_can_rate():
    interaction = click(8, message_id=101)
    interaction.channel.send.assert_not_called()
    assert interaction.response.send_message.call_args.kwargs["ephemeral"]


@pytest.mark.parametrize("score", range(1, 6))
def test_the_rating_is_posted_and_the_prompt_removed(score):
    interaction = click(7, score, message_id=200 + score)
    embed = interaction.channel.send.call_args.kwargs["embed"]
    assert f"{score} out of 5 slurps" in embed.title
    assert any(line in embed.description for line in eggs.SLURP_LINES[score])
    interaction.message.delete.assert_awaited_once()
    click(7, score, message_id=200 + score).channel.send.assert_not_called()  # double click


def test_a_failed_rating_can_be_tried_again():
    broken = AsyncMock(side_effect=discord.HTTPException(MagicMock(status=500), "oops"))
    interaction = click(7, message_id=300, send=broken)
    interaction.message.delete.assert_not_called()
    interaction.followup.send.assert_awaited_once()
    assert click(7, message_id=300).channel.send.await_count == 1
