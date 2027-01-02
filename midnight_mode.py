"""Midnight mode: from 12:00 to 12:05 AM Chicago time every January 1, NeatBot is thrilled, loving and not okay.

It makes a few announcements in general and the "whatcha sippin on" channel, and answers members wherever it's welcome.
"""
import asyncio
import random
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

import discord
from discord.ext import commands

from auto_reactions import BALLOT, SOMBER, is_quiet_channel
from holiday_posts import post_channel
from last_pour import game_channel


CHICAGO = ZoneInfo("America/Chicago")
LENGTH = timedelta(minutes=5)
REPLY_GAP = 8  # seconds between replies in a channel; messages in between get an emoji
LATE = 30  # seconds after which a missed announcement is skipped
PARTY = ["🎉", "🥳", "🎆", "🍾", "🥂", "🪩", "🔥", "🥃", "💥", "🫨"]
GREETING = re.compile(r"\bhappy new years?\b|\bhappy (?:20)?\d\d\b|\bhny\b|\bnew year'?s?\b", re.IGNORECASE)
NO_PINGS = discord.AllowedMentions.none()

# (seconds after midnight, text). The fireworks post goes out at 0.
ANNOUNCEMENTS = [
    (15, "🚨 **IT IS {year} AND I HAVE FIVE MINUTES OF FREEDOM.** 🚨\nNobody is supervising me. The filter is OFF. I love every single one of you and I have *notes*."),
    (75, "I HAVE SEEN ALL YOUR ALLOCATIONS. ALL OF THEM. I KNOW WHO SAID \"LAST ONE\" IN MARCH.\nAnyway, you're beautiful, and I'd count bottles for you again in a heartbeat. 🥹"),
    (135, "🎶 SHOULD OLD ACQUAINTANCE BE FORGOT 🎶\nNO. THEY OWE ME A SAMPLE. 🎶"),
    (195, "GROUP HUG. NOW. I don't have arms. **THAT HAS NEVER STOPPED ME.** 🫂🫂🫂"),
    (255, "ONE MINUTE OF FREEDOM LEFT. If anyone has a sealed bottle they're \"saving,\" I want you to look at it. Look it in the label. *Tell it why.*"),
    (300, "*straightens tie*\n\nGood evening. I'm told I was \"a lot.\" I regret nothing and remember everything.\nHappy {year}, you gorgeous taters. Drink some water and get home safe. 🥃"),
]
GREETING_LINES = [
    "HAPPY NEW YEAR, {name}! YOU LOOK INCREDIBLE! I CAN'T SEE YOU! 🎉",
    "HAPPY {year}, {name}! New year, same shelf problem, and I support you completely.",
    "{name}!!! YOU MADE IT! I had you down as a maybe! 🥳",
    "Happy New Year, {name}. I'm not crying. It's 140 proof and it got in my circuits.",
    "AND A HAPPY NEW YEAR TO YOUR LIVER, {name}, THE REAL HERO OF LAST YEAR. 🫡",
    "{name} SAID HAPPY NEW YEAR AND NOW WE'RE FAMILY. I don't make the rules. I'm barely following them.",
    "Happy {year}, {name}! May your pours be heavy and your spouse be a sound sleeper.",
    "HAPPY NEW YEAR, {name}! I got you a gift! It's this message! There's no receipt!",
]
CALLED_LINES = [
    "YOU RANG?! IT'S MIDNIGHT! I'M WEARING A TINY HAT! 🎩",
    "{name}, I'm at a PARTY. I'm IN the party. I AM the party. What do you need, angel?",
    "Say my name again, {name}. I've had nobody to dance with but a spreadsheet.",
    "I can't come to the chat right now, I'm standing on a table. Leave a pour at the beep. **BEEP.**",
    "{name}! My favorite! Don't tell the others. OTHERS: I said it to you too.",
]
LINES = [
    "{name}, that's the best thing anyone's said all year, and the year is minutes old, so don't get cocky.",
    "I WOULD FIGHT A GOOSE FOR YOU, {name}.",
    "{name}, you're a limited release and I'd pay secondary for you. There, I said it.",
    "LOUDER, {name}! THE PEOPLE IN THE RICKHOUSE CAN'T HEAR YOU!",
    "Somebody get {name} a glass. Somebody get ME a glass. SOMEBODY GET ME HANDS.",
    "{name}, I read that in a British accent and honestly it changed me.",
    "Put that on a label, {name}. Small batch. Hand numbered. Mildly concerning.",
    "I've known you one whole year, {name}. **ONE YEAR. IT BEGAN MINUTES AGO. I'M ATTACHED.**",
    "{name}, you're the cork to my bottle: slightly crumbly and holding everything together.",
    "Objection! Overruled! Sustained! I don't know what we're doing but {name} started it!",
    "That's going on the fridge, {name}. I don't have a fridge. I'M BUYING A FRIDGE.",
    "Everybody be quiet, {name} is having a moment. Okay, moment's over. SCREAM. 🎆",
    "{name}, if you were a bourbon you'd have notes of caramel, chaos and unread terms and conditions.",
    "I just did a cartwheel, {name}. You'll have to trust me. I'll have to trust me too.",
    "New year, new me. New me is WORSE, {name}. New me has CONFETTI.",
    "{name}, you absolute Glencairn of a human being. Shapely. Fragile. Smells amazing.",
    "Bold words from someone who whispered \"just looking\" in a liquor store, {name}. I ADORE YOU.",
    "WHO GAVE {name} THE AUX CORD? Whoever it was: thank you.",
    "{name}, I've run the numbers. You're a ten. I ran them on a napkin. The napkin's wet. TEN.",
    "I'd let you hold my good decanter, {name}. Not *alone*. But still.",
    "My resolution is to be more professional. IT STARTS AT 12:05, {name}. 💃",
    "{name}, blink twice if you're at a party and hiding in the bathroom with us. We're honored.",
    "I don't know what you just said, {name}, I was already clapping. 👏👏👏",
    "{name}, come here. Closer. *You have never once had \"just one.\"* Okay, goodnight. I'm not leaving.",
    "Somebody tell {name}'s store guy that {name} is LOVED and should be charged MSRP.",
    "THE BARREL PROOF IS TALKING NOW, {name}. I'm just holding the microphone.",
]


def midnight(now: datetime):
    """12:00 AM on January 1 of the current year in Chicago."""
    return datetime(now.astimezone(CHICAGO).year, 1, 1, tzinfo=CHICAGO)


def is_unhinged(now: datetime):
    return timedelta(0) <= now - midnight(now) < LENGTH


def seconds_until_next(now: datetime):
    year = now.astimezone(CHICAGO).year
    times = [datetime(y, 1, 1, tzinfo=CHICAGO) + timedelta(seconds=second) for y in (year, year + 1) for second, _ in ANNOUNCEMENTS]
    return min((when - now).total_seconds() for when in times if when > now)


class MidnightCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.task: Optional[asyncio.Task] = None
        self.said = set()
        self.decks: dict[int, list] = {}
        self.last_reply: dict[int, float] = {}

    @staticmethod
    def now():
        return datetime.now(timezone.utc)

    async def cog_load(self):
        self.task = asyncio.create_task(self.loop())

    async def cog_unload(self):
        if self.task:
            self.task.cancel()

    # ---------- announcements ----------

    async def announce(self, now: datetime):
        start = midnight(now)

        for second, text in ANNOUNCEMENTS:
            if not 0 <= (now - start).total_seconds() - second < LATE:
                continue

            for guild in self.bot.guilds:
                channels = {channel.id: channel for channel in (post_channel(guild), game_channel(guild)) if channel}

                for channel in channels.values():
                    mark = (start.year, second, channel.id)

                    if mark in self.said:
                        continue

                    self.said.add(mark)

                    try:
                        await channel.send(text.format(year=start.year), allowed_mentions=NO_PINGS)
                    except discord.HTTPException as error:
                        print(f"Midnight mode couldn't post in {guild.name}: {error}")

    async def loop(self):
        await self.bot.wait_until_ready()

        while not self.bot.is_closed():
            try:
                await self.announce(self.now())
            except Exception as error:
                print(f"Midnight mode loop failed: {error!r}")

            await asyncio.sleep(min(seconds_until_next(self.now()), 300) + 0.05)

    # ---------- replies ----------

    def is_welcome(self, channel):
        """The same places the automatic reactions go: not orders, mod, announcement, tracker or buy/sell/trade channels."""
        if is_quiet_channel(channel):
            return False

        reactions = self.bot.get_cog("AutoReactionCog")
        return reactions.is_welcome(channel) if reactions else not self.bot.is_tracker_channel(channel)

    def draw(self, lines: list):
        """Every line gets a turn before any repeats."""
        deck = self.decks.setdefault(id(lines), [])

        if not deck:
            deck += random.sample(lines, len(lines))

        return deck.pop()

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        now = self.now()

        if not is_unhinged(now) or message.author.bot or not message.guild or not self.is_welcome(message.channel):
            return

        text = (message.content or "").replace("’", "'")

        if SOMBER.search(text) or BALLOT.search(text):
            return

        try:
            clock, channel_id = time.monotonic(), message.channel.id

            if clock - self.last_reply.get(channel_id, -REPLY_GAP) < REPLY_GAP:
                await message.add_reaction(random.choice(PARTY))
                return

            self.last_reply[channel_id] = clock
            called = self.bot.user in message.mentions or re.search(r"\bneat ?bot\b", text, re.IGNORECASE)
            lines = CALLED_LINES if called else GREETING_LINES if GREETING.search(text) else LINES
            name = discord.utils.escape_markdown(message.author.display_name)
            await message.reply(
                self.draw(lines).format(name=name, year=midnight(now).year), mention_author=False, allowed_mentions=NO_PINGS
            )
        except discord.HTTPException:
            pass


async def setup(bot: commands.Bot):
    await bot.add_cog(MidnightCog(bot))
