"""NeatBot adds an emoji to members' posts now and then: a price verdict, a word it knows, a haul photo, a pile-on, or no reason at all.

Apart from a nawr, a yawr or a Blanton's, it never adds more than one of its own choosing to a post. It keeps no messages.
"""
import os
import random
import re
import time
import unicodedata
from collections import OrderedDict
from datetime import timedelta

import discord
from discord.ext import commands


ENABLED = os.getenv("AUTO_REACTIONS", "on").strip().lower() not in {"off", "0", "false", "no"}
SKIP_WORDS = {
    word.strip().lower()
    for word in os.getenv("REACTION_SKIP_WORDS", "orders,order,admin,admins,mod,mods,moderator,moderators,staff,rules,announcements").split(",")
    if word.strip()
}
TEST_WORDS = {"test", "testing"}  # "admin-bot-testing" is for trying the bot, so it reacts there
# The bot never speaks up on its own in the buy/sell/trade channel. It's found by name, or by ID if these are set.
QUIET_CHANNEL_IDS = set(re.findall(r"\d+", os.getenv("QUIET_CHANNEL_IDS", "")))
BUY_SELL_TRADE = re.compile(r"buy(?:ing)?(?:and|n)?sell(?:ing)?(?:and|n|or)?trad(?:e|ing)")
BST = re.compile(r"(?<![a-z])b[^a-z0-9]*s[^a-z0-9]*t(?![a-z])")
POTATO = "🥔"  # Tater Court skips bots' potatoes, so the one on a Blanton's isn't a vote
STARE = "👀"
STARE_ODDS = 100  # one message in this many
PILE_ON_AT = 3
PILE_ON_MAX_AGE = timedelta(days=2)
CHANNEL_GAP = 45  # seconds between any two of its own reactions in a channel
SAME_EMOJI_GAP = 600  # seconds before it repeats an emoji in a channel

KEYWORDS = [
    (re.compile(r"\bpappy\b", re.IGNORECASE), "🚨"),
    (re.compile(r"\bmal[oö]rt\b", re.IGNORECASE), "🤢"),
    (re.compile(r"\byellow corn\b", re.IGNORECASE), "🌽"),
    (re.compile(r"\bmul(?:e|es|ed|er|ers|ing|eing|in|ein)\b", re.IGNORECASE), "🫏"),
    (re.compile(r"\bsmooth\b", re.IGNORECASE), "🙄"),
    (re.compile(r"\bankles?\b", re.IGNORECASE), "🫣"),
    (re.compile(r"\bcheers\b", re.IGNORECASE), "🥂"),
    (re.compile(r"\bhaz ?mat\b", re.IGNORECASE), "☢️"),
    (re.compile(r"\bdust(?:y|ies)\b", re.IGNORECASE), "🕸️"),
    (re.compile(r"\bbuffalo trace\b|\bbt\b", re.IGNORECASE), "🦬"),
    (re.compile(r"\bwild turkey\b|\bwt(?: ?\d+)?\b|\brussell'?s\b", re.IGNORECASE), "🦃"),
    (re.compile(r"\bfour roses\b", re.IGNORECASE), "🌹"),
]
NAWR = re.compile(r"\bn+a+[wu]+r+\b", re.IGNORECASE)  # nawr, nawrrrrr, naaawr, naur
YAWR = re.compile(r"\by+a+[wu]+r+\b", re.IGNORECASE)
# Each ends in letter blocks (N A W R, Y A W R), added in this order so they read as a word.
NOPE = ("❌", "👎", "\U0001F1F3", "\U0001F1E6", "\U0001F1FC", "\U0001F1F7")
YEP = ("✅", "👍", "\U0001F1FE", "\U0001F1E6", "\U0001F1FC", "\U0001F1F7")
BLANTONS = re.compile(r"\bblanton'?s?\b", re.IGNORECASE)
HORSE_AND_TATER = ("🐴", POTATO)
HAUL = re.compile(r"\b(?:haul|pick(?:ed)? ?up|pickups?|scored?|snagged|grabbed|landed|found|new bottles?|mail ?day|store pick)\b", re.IGNORECASE)

# Bad news gets no jokes, not even a random one.
SOMBER = re.compile(
    r"\b(?:passed away|died|dying|death|funeral|cancer|chemo|hospital|surgery|hospice|condolences|r\.?i\.?p|prayers?|"
    r"laid off|lost my job|divorce|miscarriage|suicide|accident|sorry for your loss|put (?:him|her|them) down)\b",
    re.IGNORECASE,
)
# A reaction can be a vote or a raffle entry. The bot stays out of those.
BALLOT = re.compile(r"\b(?:react|reaction|vote|voting|poll|raffle|giveaway|rsvp|sign ?up|enter to win|who'?s in|claim)\b", re.IGNORECASE)
BALLOT_EMOJI = re.compile(r"^(?:[0-9#*]\ufe0f?\u20e3|[\U0001F1E6-\U0001F1FF]+|✅|☑️?|✔️?|❌|👍.?|👎.?|🙋.*|✋.?|🎟️?|🎫|🎉)$")

PRICE = re.compile(r"\$\s?(\d[\d,]*(?:\.\d{1,2})?)(?!\d|\s?(?:k\b|off\b))", re.IGNORECASE)
NOT_A_BOTTLE_PRICE = re.compile(r"\b(?:samples?|\d*\s?oz|ounces?|pours?|glass|shots?|spots?|slots?|shipping|shipped|off|discount|msrp|retail|375|50ml|1\.75)\b", re.IGNORECASE)
NOT_BOTTLE_WORDS = {"basil", "1910", "1920"}


def is_quiet_channel(channel):
    """True in the buy/sell/trade channel and its threads, where the bot only answers commands and buttons."""
    for place in (channel, getattr(channel, "parent", None)):
        if not place:
            continue

        name = unicodedata.normalize("NFKC", str(getattr(place, "name", ""))).lower()

        if (
            str(getattr(place, "id", "")) in QUIET_CHANNEL_IDS
            or BUY_SELL_TRADE.search(re.sub(r"[^a-z]", "", name))
            or BST.search(name)
        ):
            return True

    return False


def tidy(text: str):
    return re.sub(r"[^a-z0-9 ]+", " ", text.lower().replace("'", "").replace("’", "")).split()


class AutoReactionCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.last_reacted: dict[int, float] = {}
        self.last_emoji: dict[tuple, float] = {}
        self.seen: OrderedDict = OrderedDict()  # (message id, emoji): reactions heard, newest last
        self.names: dict[tuple, str] = {}
        self.indexed = None

    # ---------- where it stays quiet ----------

    def is_welcome(self, channel):
        """False in the buy/sell/trade channel, the allocation tracker, orders, mod and announcement channels, and in threads or categories of those."""
        parent = getattr(channel, "parent", None)

        if is_quiet_channel(channel):
            return False

        if self.bot.is_tracker_channel(channel) or (parent and self.bot.is_tracker_channel(parent)):
            return False

        if any(place and TEST_WORDS & set(re.split(r"[^a-z0-9]+", str(place.name).lower())) for place in (channel, parent)):
            return True

        places = (channel, parent, getattr(channel, "category", None))
        words = {word for place in places if place for word in re.split(r"[^a-z0-9]+", str(place.name).lower())}
        return not words & SKIP_WORDS

    def may_react(self, channel_id: int, emoji: str):
        now = time.monotonic()
        gap = now - self.last_reacted.get(channel_id, -SAME_EMOJI_GAP)
        repeat = now - self.last_emoji.get((channel_id, emoji), -SAME_EMOJI_GAP)

        if gap < CHANNEL_GAP or repeat < SAME_EMOJI_GAP:
            return False

        self.last_reacted[channel_id] = self.last_emoji[(channel_id, emoji)] = now
        return True

    # ---------- picking an emoji ----------

    def bottles_in(self, text: str):
        """Bottles named outright in a message. No close guesses: a wrong verdict is worse than none."""
        if self.indexed != len(self.bot.bottles):
            self.names = {}

            for name, data in self.bot.bottles.items():
                aliases = data.get("aliases") or []

                for label in (name, *([aliases] if isinstance(aliases, str) else aliases)):
                    words = tuple(tidy(label))

                    if len(words) > 1 or (words and len(words[0]) > 2 and words[0] not in NOT_BOTTLE_WORDS):
                        self.names.setdefault(words, name)

            self.indexed = len(self.bot.bottles)

        words, found, start = tidy(text), [], 0

        while start < len(words):
            for size in range(min(10, len(words) - start), 0, -1):
                name = self.names.get(tuple(words[start:start + size]))

                if name:
                    found.append(name)
                    start += size
                    break
            else:
                start += 1

        return list(dict.fromkeys(found))

    def verdict(self, text: str, found: list):
        prices = PRICE.findall(text)

        if len(prices) != 1 or len(found) != 1 or NOT_A_BOTTLE_PRICE.search(text):
            return None

        price, msrp = float(prices[0].replace(",", "")), self.bot.bottle_details(found[0]).get("msrp")

        if not msrp or price < msrp * 0.4:  # that cheap, it's probably a sample or a typo
            return None

        call = self.bot.price_verdict(price, self.bot.bottle_details(found[0]))[0]

        if call.startswith(("🦄", "🟢")):
            return "🔥"

        return "💀" if call.startswith("🔴") or (call.startswith("⚪") and price >= msrp * 2) else None

    def choose(self, message: discord.Message):
        text = (message.content or "").replace("’", "'")

        if SOMBER.search(text) or BALLOT.search(text):
            return None

        found = self.bottles_in(text)
        verdict = self.verdict(text, found)
        always = NOPE if NAWR.search(text) else YEP if YAWR.search(text) else ()

        if BLANTONS.search(text):
            always += HORSE_AND_TATER + ((verdict,) if verdict else ())

        if always:
            return always

        if verdict:
            return verdict

        for pattern, emoji in KEYWORDS:
            if pattern.search(text):
                return emoji

        has_photo = any((file.content_type or "").startswith("image/") for file in message.attachments)

        if has_photo and (found or HAUL.search(text)):
            return "🥃"

        return STARE if random.randrange(STARE_ODDS) == 0 else None

    # ---------- listening ----------

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or not self.is_welcome(message.channel):
            return

        emoji = self.choose(message)

        # Every nawr, yawr and Blanton's gets its full set. Everything else is paced.
        if isinstance(emoji, tuple):
            for letter in emoji:
                if not await self.react(message, letter):
                    break  # don't leave a word with holes in it
            return

        if emoji and self.may_react(message.channel.id, emoji):
            await self.react(message, emoji)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        """Joins in once enough members have used the same emoji on a recent post."""
        emoji = str(payload.emoji)

        if not payload.guild_id or payload.user_id == self.bot.user.id or emoji == POTATO or BALLOT_EMOJI.match(emoji):
            return

        if discord.utils.utcnow() - discord.utils.snowflake_time(payload.message_id) > PILE_ON_MAX_AGE:
            return

        key = (payload.message_id, emoji)
        self.seen[key] = self.seen.pop(key, 0) + 1

        while len(self.seen) > 2000:
            self.seen.popitem(last=False)

        # Looked up once, on the reaction that gets there.
        if self.seen[key] != PILE_ON_AT:
            return

        try:
            channel = self.bot.get_channel(payload.channel_id) or await self.bot.fetch_channel(payload.channel_id)

            if not self.is_welcome(channel):
                return

            message = await channel.fetch_message(payload.message_id)
        except discord.HTTPException:
            return

        text = (message.content or "").replace("’", "'")
        reaction = next((r for r in message.reactions if str(r.emoji) == emoji), None)

        if message.author.bot or SOMBER.search(text) or BALLOT.search(text) or getattr(message, "poll", None):
            return

        if reaction and not reaction.me and reaction.count >= PILE_ON_AT:
            await self.react(message, reaction.emoji)

    async def react(self, message: discord.Message, emoji):
        try:
            await message.add_reaction(emoji)
            return True
        except discord.HTTPException:
            return False  # no permission here, a deleted post, or an emoji from another server


async def setup(bot: commands.Bot):
    if ENABLED:
        await bot.add_cog(AutoReactionCog(bot))
