"""Easter eggs: secret phrases, rare surprises, Tater Court, the Friday pour and NeatBot Wrapped.

Nothing here changes allocation records. The Angel's Share is only pretend.
"""
import asyncio
import json
import os
import random
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from auto_reactions import SOMBER, is_quiet_channel
from holiday_posts import post_channel


CHICAGO = ZoneInfo("America/Chicago")
STATE_PATH = Path(
    os.getenv(
        "EASTER_EGG_STATE_PATH",
        "/data/easter_eggs.json" if Path("/data").exists() else Path(__file__).parent / "easter_eggs.json",
    )
)
GOLDEN_POUR_ODDS = 500  # one message in this many
ANGELS_SHARE_ODDS = 12  # one logged allocation in this many
ANGELS_SHARE_SECONDS = 20
POTATO = "🥔"
COURT_VOTES = max(1, int(os.getenv("TATER_COURT_VOTES", "5")))
COURT_MAX_AGE = timedelta(days=7)
GOLD = discord.Color.from_str("#C9973A")

# Only when it's the whole message, so "when is last call?" gets left alone.
LAST_CALL = re.compile(r"^[^\w?]*last call[^\w?]*$", re.IGNORECASE)
SLURP = re.compile(r"\bslurp(?:s|y|ed|ing|ers?)?\b", re.IGNORECASE)
WHAT_TO_OPEN = re.compile(r"\bwhat (?:should|do|shall) (?:i|we) (?:open|pour|crack)\b", re.IGNORECASE)
WORTH_IT = re.compile(r"\bis (?:it|this|that) worth it\b", re.IGNORECASE)
DONE_BUYING = re.compile(r"\bi(?:'?m| am) (?:so )?done buying (?:bottles?|bourbon|whiske?y)\b", re.IGNORECASE)

LAST_CALL_LINES = [
    "You don't have to go home, but you can't stay in this channel. Yes, you. With the store pick. **OUT.**",
    "I've been wiping this same glass for six hours. Finish your pour, close your tabs, hug your spouse.",
    "No, you can't get one more. No, I don't care that it's allocated. **The bar is CLOSED**, sweetheart.",
    "Somebody left a Glencairn and their dignity at table four. Claim both by morning or I'm keeping the glass.",
]
WORTH_IT_LINES = [
    "Signs point to your spouse finding the receipt.",
    "It is decidedly a want, not a need.",
    "Outlook hazy. So is your chill filtration.",
    "Yes, if you open it. No, if it's going on the shelf to be stared at.",
    "My sources say the store guy saw you coming.",
    "Ask again after checking your bank balance.",
    "Without a doubt. I'm an enabler, not an accountant.",
    "Concentrate and ask again, but this time look at the bottles you already own.",
    "Very doubtful. It tastes like the $35 one in a nicer hat.",
    "All signs point to splitting it with a friend.",
]
SLURP_IMAGE = Path(__file__).parent / "assets" / "slurp.png"
SLURP_SECONDS = 300  # how often one member can start a rating in a channel
SLURP_EXPIRES = 900  # an unanswered prompt cleans itself up
SLURP_LINES = {
    1: [
        "One slurp, and it was a mistake. The sink got the rest, and the sink has filed a complaint.",
        "That wasn't a slurp, that was a flinch.",
        "One. It needs an apology, not a Glencairn.",
    ],
    2: [
        "Two slurps. The second was only to confirm the first one was real.",
        "A strong candidate for the \"guests I don't like\" shelf.",
        "Two. Add Coke, tell no one, move on with your life.",
    ],
    3: [
        "Three slurps. Perfectly fine, like a rental car.",
        "Not mad, not moaning. Just sitting there, being whiskey.",
        "Three. You'd finish it, but you wouldn't text anybody about it.",
    ],
    4: [
        "Four slurps! Somebody's lips are buzzing and it isn't just the proof.",
        "Four. You checked how much was left in the bottle, didn't you?",
        "One slurp shy of making the rest of the room uncomfortable.",
    ],
    5: [
        "FIVE SLURPS. Get a napkin. Get two. Have some dignity.",
        "FIVE. That glass has been licked clean and it would like a moment alone.",
        "Full slurpage achieved. The neighbors heard it. The neighbors want a pour.",
    ],
}
NOT_YOUR_SLURP = [
    "Hands off. This isn't your slurp.",
    "Say the word yourself if you want to rate something. This one's taken.",
    "You can't slurp from someone else's glass. Well, you can, but we've talked about it.",
]
# (name, pattern, cooldown in seconds, odds of 1 in N, replies)
QUIPS = [
    ("one-bottle", re.compile(r"\bjust one bottle\b(?! left)", re.IGNORECASE), 900, 1, [
        "Noted. We'll set out four chairs.",
        "\"Just one bottle\" is how every one of these basements started.",
        "One bottle. And one for the bunker. And one in case the first one gets lonely.",
    ]),
    ("spouse", re.compile(r"\bdon'?t tell (?:my|the) (?:wife|husband|spouse|wifey|hubby)\b", re.IGNORECASE), 900, 1, [
        "This message has been forwarded to your spouse.",
        "Too late. They've known since the second shelf.",
        "Your secret is safe with me and everyone else in this channel.",
    ]),
    ("on-sale", re.compile(r"\bit was on sale\b", re.IGNORECASE), 900, 1, [
        "Congratulations on saving $20 by spending $180.",
        "At this rate you'll save yourself right into a second mortgage.",
        "So is the treadmill, and yet here we are.",
    ]),
    ("a-guy", re.compile(r"\bi(?:'?ve)? (?:have|got|know) a guy\b", re.IGNORECASE), 900, 1, [
        "Everybody has a guy. The guy has 40 guys.",
        "Your guy told my guy he doesn't know you.",
        "Does your guy know he's your guy, or do you just buy a lot of Fireball in front of him?",
    ]),
    ("ankles", re.compile(r"\bankles?\b", re.IGNORECASE), 900, 1, [
        "Sir, this is a whiskey server.",
        "Cover those up. There are taters present.",
        "Ankles have been mentioned. Everyone please look at your own.",
    ]),
    ("smooth", re.compile(r"\bsmooth\b", re.IGNORECASE), 1800, 4, [
        "Tasting note rejected. Please resubmit with a noun.",
        "\"Smooth\" is a texture for countertops.",
        "Smooth. And the nose, was it *smelly*?",
    ]),
    ("dont-need-it", re.compile(r"\bi (?:really |definitely |probably )?(?:don'?t|do not) (?:really )?need (?:it|another(?: (?:one|bottle))?)\b(?! to\b)", re.IGNORECASE), 900, 1, [
        "Correct. Anyway, cash or card?",
        "Nobody asked what you *need*.",
        "Strong words from somebody already in line.",
    ]),
    ("collection", re.compile(r"\bfor (?:the|my) collection\b", re.IGNORECASE), 900, 1, [
        "It's a drinking problem with shelving.",
        "A museum with one visitor, and he's in sweatpants.",
        "The collection called. It would like to be opened.",
    ]),
    ("investment", re.compile(r"\b(?:it'?s|it is|as|they'?re) an investment\b|\binvestment bottles?\b", re.IGNORECASE), 900, 1, [
        "Your financial advisor has left the server.",
        "Diversify. Buy a second bottle.",
        "Past performance does not guarantee future pours.",
    ]),
    ("occasion", re.compile(r"\bspecial occasions?\b", re.IGNORECASE), 900, 1, [
        "It's {day}. Congratulations, that's the occasion.",
        "You survived until {day}. Get a glass.",
        "The occasion is {day}. The bottle has been briefed.",
    ]),
    ("neck-pour", re.compile(r"\bneck ?pours?\b", re.IGNORECASE), 1800, 1, [
        "Give it two weeks. It's shy.",
        "Never judge a bottle by its neck.",
        "It needs air. So does everyone sitting next to you.",
    ]),
    ("hidden-gem", re.compile(r"\bhidden gems?\b|\bsleeper (?:pick|bottle|pour|hit)s?\b|\b(?:a|total|real|absolute) sleeper\b(?! (?:sofa|couch|car|agent|cell))", re.IGNORECASE), 1800, 1, [
        "Great, now it's $90. Thanks.",
        "It was hidden. Then you typed.",
        "Delete this before the store owners see it.",
    ]),
    ("store-pick", re.compile(r"\bstore ?picks?\b", re.IGNORECASE), 1800, 4, [
        "Let me guess: this barrel was *different*.",
        "Does it have a funny sticker? The sticker is $15 of that.",
        "Hand selected by a guy who'd had eleven samples.",
    ]),
    ("ice", re.compile(r"\bon the rocks\b|\bwith ice\b(?![ -]cream)", re.IGNORECASE), 1800, 1, [
        "I'm not mad. I'm just telling everyone.",
        "The distiller felt that.",
        "Drink it how you like. Quietly. Over there.",
    ]),
    ("fireball", re.compile(r"\bfireball\b", re.IGNORECASE), 1800, 1, [
        "We have a support channel for that. It's the parking lot.",
        "Notes of cinnamon, regret and somebody's cousin.",
        "Finally, something you can find at MSRP.",
    ]),
    ("trust-me", re.compile(r"\btrust me\b", re.IGNORECASE), 1800, 4, [
        "Said every man holding a $200 bottle of MGP.",
        "I've seen your shelf. No.",
        "The last person who said that owns nine bottles of the same mistake.",
    ]),
    # Not after a number, so "6 feet of snow" gets left alone.
    ("toes", re.compile(r"(?<!\d )(?<!\d)\b(?:toes?|feet)\b", re.IGNORECASE), 900, 3, [
        "We have been over this. Ankles is the limit.",
    ]),
]
OPEN_LINES = [
    "Open **{}**. Don't argue with me.",
    "**{}**. If you don't own it, that sounds like a you problem.",
    "The barrel has spoken: **{}**. Put the other one down.",
]
OPEN_AGAIN_LINES = [
    "I already said **{}**. Did you want an answer or an audience?",
    "Still **{}**. Asking again doesn't make it a different bottle.",
    "**{}**. Same as last time. Get a glass.",
]
CRIMES = [
    "Aggravated Tatering in the First Degree",
    "Hoarding With Intent to Never Open",
    "Paying Secondary in Broad Daylight",
    "Reckless Use of the Word \"Smooth\"",
    "Operating a Shelf Photo Without a License",
    "Conspiracy to Clear a Shelf",
    "Impersonating a Person With Self-Control",
]
EVIDENCE = [
    "Exhibit A: the message above. The jury gasped.",
    "Exhibit A: fourteen unopened bottles and one very tired spouse.",
    "Exhibit A: a trunk full of bubble wrap. No further questions.",
    "The defendant's own store guy testified for the prosecution.",
    "The defense called a character witness. It was a decanter.",
]
VERDICTS = [
    "**GUILTY** on all counts 🔨",
    "**GUILTY**, and honestly a little proud of it 🔨",
    "**SUPER GUILTY**. The judge used her big gavel 🔨🔨",
    "**NOT GUILTY**, on the grounds that we'd all have done it 🕊️",
]
SENTENCES = [
    "Open the oldest sealed bottle on your shelf and share it.",
    "48 hours of saying \"it's just bourbon\" to a mirror.",
    "One week of drinking only what's already open.",
    "Community service: talk a stranger out of paying secondary.",
    "Buy a bottle under $30 and post an honest, loving review.",
    "Tell the group what you *really* paid for the last one.",
]
FRIDAY_DARES = [
    "Pour this one tonight. If you don't have it, open the bottle you've been \"saving.\"",
    "First person to post a pour photo gets my respect, which is priceless and worth nothing.",
    "No excuses. No \"special occasion.\" It's **Friday**. That's the occasion.",
    "Got it? Pour it. Don't got it? Pour its less famous cousin and tell nobody.",
]
TATER_LEVELS = [
    (60, "👑 Supreme Overlord of Spuds"),
    (30, "🔥 Twice-Baked Tater"),
    (15, "🧀 Fully Loaded Baked Potato"),
    (5, "🥔 Certified Tater"),
    (1, "🌱 Casual Spud"),
    (0, "🧘 Suspiciously Responsible Adult"),
]


def tater_level(total: int):
    return next(name for minimum, name in TATER_LEVELS if total >= minimum)


def plural(count: int, word: str):
    return f"{count} {word}" + ("" if count == 1 else "s")


def scheduled_posts(now: datetime):
    """What should be posted now, as (kind, day). Each leaves some room for a restart."""
    local = now.astimezone(CHICAGO)
    due = []

    if local.weekday() == 4 and 17 <= local.hour < 19:
        due.append(("friday", local.date().isoformat()))

    if (local.month, local.day) == (12, 30) and local.hour >= 12:
        due.append(("wrapped", local.date().isoformat()))

    return due


def slurp_embed(title: str, text: str):
    embed = discord.Embed(title=title, description=text, color=discord.Color.from_str("#8E1B1B"))
    embed.set_image(url="attachment://slurp.png")
    return embed


class SlurpButton(
    discord.ui.DynamicItem[discord.ui.Button], template=r"slurp:(?P<user_id>\d+):(?P<score>[1-5])"
):
    answered: set[int] = set()  # prompts being posted, so a double click can't post twice

    def __init__(self, user_id: int, score: int):
        super().__init__(discord.ui.Button(
            label=str(score), emoji="👅", style=discord.ButtonStyle.danger, custom_id=f"slurp:{user_id}:{score}"
        ))
        self.user_id, self.score = user_id, score

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["user_id"]), int(match["score"]))

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(random.choice(NOT_YOUR_SLURP), ephemeral=True)
            return

        await interaction.response.defer()
        prompt = interaction.message

        if prompt.id in self.answered:
            return

        self.answered.add(prompt.id)

        try:
            await interaction.channel.send(
                embed=slurp_embed(
                    f"{'👅' * self.score} {self.score} out of 5 slurps",
                    f"{interaction.user.mention} has rated the pour.\n\n**{random.choice(SLURP_LINES[self.score])}**",
                ),
                file=discord.File(SLURP_IMAGE, filename="slurp.png"),
            )
        except discord.HTTPException as error:
            self.answered.discard(prompt.id)
            print(f"Could not post a slurp rating: {error}")
            await interaction.followup.send("That rating got stuck in my throat. Try again.", ephemeral=True)
            return

        try:
            await prompt.delete()
        except discord.HTTPException:
            pass


def slurp_view(user_id: int):
    view = discord.ui.View(timeout=None)

    for score in SLURP_LINES:
        view.add_item(SlurpButton(user_id, score))

    return view


class EasterEggCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.told_to_open: dict[int, tuple] = {}  # user id: (bottle, when)
        self.task: Optional[asyncio.Task] = None
        self.last_used: dict[tuple, float] = {}
        self.state = {"dry": {}, "golden": {}, "tried": [], "posted": []}
        self.load_state()

    # ---------- saved state ----------

    def load_state(self):
        try:
            saved = json.loads(STATE_PATH.read_text())
            self.state.update({key: saved[key] for key in self.state if isinstance(saved.get(key), type(self.state[key]))})
        except (OSError, ValueError, AttributeError):
            pass

    def save_state(self):
        # Old entries can never matter again, so these lists stay short.
        self.state["tried"] = self.state["tried"][-500:]
        self.state["posted"] = self.state["posted"][-200:]

        try:
            STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = STATE_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state))
            tmp.replace(STATE_PATH)
        except OSError as error:
            print(f"Could not save easter egg state: {error}")

    async def cog_load(self):
        self.task = asyncio.create_task(self.loop())

    async def cog_unload(self):
        if self.task:
            self.task.cancel()

    def ready(self, channel_id: int, egg: str, seconds: int):
        """True at most once per `seconds` for each egg in each channel."""
        now = time.monotonic()
        last = self.last_used.get((channel_id, egg))

        if last is not None and now - last < seconds:
            return False

        self.last_used[(channel_id, egg)] = now
        return True

    # ---------- messages ----------

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        # The allocation tracker stays free of jokes so its prompts are easy to find.
        if message.author.bot or not message.guild or self.bot.is_tracker_channel(message.channel):
            return

        if is_quiet_channel(message.channel):
            return

        text = (message.content or "").replace("’", "'")

        try:
            if not await self.secret_phrase(message, text) and random.randrange(GOLDEN_POUR_ODDS) == 0:
                await self.golden_pour(message)
        except discord.HTTPException:
            pass

    async def secret_phrase(self, message: discord.Message, text: str):
        channel_id = message.channel.id

        if DONE_BUYING.search(text):
            await self.done_buying(message)
        elif SLURP.search(text) and self.ready(channel_id, f"slurp-{message.author.id}", SLURP_SECONDS):
            await message.reply(
                embed=slurp_embed("How many slurps was the pour?", f"{message.author.mention}, pick 1 to 5. Be honest."),
                file=discord.File(SLURP_IMAGE, filename="slurp.png"),
                view=slurp_view(message.author.id),
                delete_after=SLURP_EXPIRES,
                mention_author=False,
            )
        elif WHAT_TO_OPEN.search(text) and self.ready(channel_id, f"open-{message.author.id}", 15):
            await message.reply(self.what_to_open(message.author.id), mention_author=False)
        elif LAST_CALL.search(text) and self.ready(channel_id, "last-call", 600):
            await self.last_call(message)
        elif WORTH_IT.search(text) and self.ready(channel_id, "worth-it", 60):
            await message.reply(f"🎱 *The Magic Barrel swirls…*\n**{random.choice(WORTH_IT_LINES)}**", mention_author=False)
        else:
            if SOMBER.search(text):
                return False  # bad news gets no jokes

            for name, pattern, seconds, odds, lines in QUIPS:
                if pattern.search(text) and random.randrange(odds) == 0 and self.ready(channel_id, name, seconds):
                    await message.reply(
                        random.choice(lines).replace("{day}", f"{datetime.now(CHICAGO):%A}"), mention_author=False
                    )
                    return True

            return False

        return True

    def what_to_open(self, user_id: int):
        """A random bottle. Asking again within the hour gets the same answer and some attitude."""
        bottle, when = self.told_to_open.get(user_id, (None, 0))

        if bottle and time.monotonic() - when < 3600:
            return random.choice(OPEN_AGAIN_LINES).format(bottle)

        bottle = random.choice(self.pour_list())
        self.told_to_open[user_id] = (bottle, time.monotonic())
        return random.choice(OPEN_LINES).format(bottle)

    async def last_call(self, message: discord.Message):
        sign = await message.channel.send("💡 **LAST CALL!** 💡")

        for lights in ("🌑 *flick*", "💡 *flick*", "🌑 *flick*"):
            await asyncio.sleep(1)
            await sign.edit(content=lights)

        await asyncio.sleep(1)
        await sign.edit(content=f"💡🛎️ **LAST CALL!** 🛎️💡\n{random.choice(LAST_CALL_LINES)}")

    # ---------- days since last purchase ----------

    async def done_buying(self, message: discord.Message):
        streaks = self.state["dry"].setdefault(str(message.guild.id), {})
        user_id = str(message.author.id)

        if user_id not in streaks:
            streaks[user_id] = datetime.now(timezone.utc).isoformat()
            self.save_state()
            await message.reply(
                "📋 It has been **0 days** since your last purchase.\n"
                "The counter is running, and everyone here is a witness. Log an allocation and it resets. *Loudly.*",
                mention_author=False,
            )
            return

        if self.ready(message.channel.id, f"dry-{user_id}", 60):
            await message.reply(
                f"📋 It has been **{plural(self.days_since(streaks[user_id]), 'day')}** since you last said that. "
                "Still going. Nobody believes you, but still going.",
                mention_author=False,
            )

    @staticmethod
    def days_since(started: str):
        return max(0, (datetime.now(timezone.utc) - datetime.fromisoformat(started)).days)

    @commands.Cog.listener()
    async def on_allocation_logged(self, channel, user: discord.abc.User, bottle_name: str):
        """Sent by bot.py after an allocation is saved."""
        if not channel or not getattr(channel, "guild", None):
            return

        try:
            started = self.state["dry"].get(str(channel.guild.id), {}).pop(str(user.id), None)

            if started:
                self.save_state()
                await channel.send(
                    f"🚨 {user.mention} said they were **done buying bottles**.\n"
                    f"They lasted **{plural(self.days_since(started), 'day')}**. The bottle was **{bottle_name}**. "
                    "📋 *Days since last purchase: 0*"
                )
            elif random.randrange(ANGELS_SHARE_ODDS) == 0:
                await self.angels_share(channel, user)
        except (discord.HTTPException, aiosqlite.Error) as error:
            print(f"Easter egg after an allocation failed: {error}")

    async def angels_share(self, channel, user: discord.abc.User):
        year = datetime.now(CHICAGO).year
        total = (await self.year_stats(channel.guild.id, year, user.id))["total"]

        if not total:
            return

        note = await channel.send(
            f"👼 *A soft flutter of wings in the rickhouse…*\nThe angels have taken their share: **2%** of "
            f"{user.mention}'s {plural(total, 'bottle')}. New total: **{total * 0.98:.2f}**. No refunds."
        )
        await asyncio.sleep(ANGELS_SHARE_SECONDS)
        await note.edit(content=(
            f"👼 The angels tasted {user.mention}'s bottles, made a face, and brought them back.\n"
            f"Total restored: **{total}**. They'd like to speak to you about your store picks."
        ))

    # ---------- golden pour ----------

    async def golden_pour(self, message: discord.Message):
        winners = self.state["golden"].setdefault(str(message.guild.id), {})
        count = winners[str(message.author.id)] = winners.get(str(message.author.id), 0) + 1
        self.save_state()
        embed = discord.Embed(
            title="🎫✨ THE GOLDEN POUR ✨🎫",
            description=(
                f"Stop everything. {message.author.mention} just found a **Golden Pour**!\n\n"
                f"Only 1 message in {GOLDEN_POUR_ODDS} gets one. It has no cash value, no trade value, and "
                "**unlimited bragging value**. Everyone else: raise a glass and pretend to be happy for them. 🥃"
            ),
            color=discord.Color.gold(),
        )
        embed.set_footer(text=f"Golden Pours found by {message.author.display_name}: {count}")
        await message.reply(embed=embed, mention_author=False)

    # ---------- tater court ----------

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        if str(payload.emoji) != POTATO or not payload.guild_id or payload.message_id in self.state["tried"]:
            return

        if discord.utils.utcnow() - discord.utils.snowflake_time(payload.message_id) > COURT_MAX_AGE:
            return

        try:
            channel = self.bot.get_channel(payload.channel_id) or await self.bot.fetch_channel(payload.channel_id)

            if is_quiet_channel(channel):
                return

            message = await channel.fetch_message(payload.message_id)
            reaction = next((r for r in message.reactions if str(r.emoji) == POTATO), None)

            if message.author.bot or not reaction or reaction.count < COURT_VOTES:
                return

            # You can't sit on your own jury.
            jury = [user async for user in reaction.users() if not user.bot and user.id != message.author.id]

            # Checked again: another potato may have started this trial while we were counting.
            if len(jury) < COURT_VOTES or payload.message_id in self.state["tried"]:
                return

            self.state["tried"].append(payload.message_id)
            self.save_state()
            await message.reply(embed=self.trial(message, len(jury)), mention_author=True)
        except discord.HTTPException as error:
            print(f"Tater Court adjourned: {error}")

    @staticmethod
    def trial(message: discord.Message, jurors: int):
        embed = discord.Embed(
            title="⚖️🥔 TATER COURT IS NOW IN SESSION 🥔⚖️",
            description=f"*All rise.* **The People vs. {message.author.mention}**\nBrought by a jury of {jurors} potatoes.",
            color=GOLD,
        )
        verdict = random.choice(VERDICTS)
        embed.add_field(name="📜 The charge", value=random.choice(CRIMES), inline=False)
        embed.add_field(name="🔍 The evidence", value=random.choice(EVIDENCE), inline=False)
        embed.add_field(name="🔨 The verdict", value=verdict, inline=False)
        embed.add_field(
            name="⛓️ The sentence",
            value="Free to go. Take your bottles with you." if "NOT GUILTY" in verdict else random.choice(SENTENCES),
            inline=False,
        )
        embed.set_footer(text="All rulings are final. Appeals may be filed in writing on the back of a receipt.")
        return embed

    # ---------- NeatBot Wrapped ----------

    async def year_stats(self, guild_id: int, year: int, user_id: Optional[int] = None):
        async with aiosqlite.connect(self.bot.allocation_db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT user_id, bottle_name, created_at FROM allocations WHERE guild_id = ? AND year = ? ORDER BY id",
                (str(guild_id), year),
            )
            everyone = await cursor.fetchall()

        rows = [row for row in everyone if user_id is None or row["user_id"] == str(user_id)]
        per_user, bottles, months = {}, {}, {}

        for row in everyone:
            per_user[row["user_id"]] = per_user.get(row["user_id"], 0) + 1

        for row in rows:
            bottles[row["bottle_name"]] = bottles.get(row["bottle_name"], 0) + 1
            month = datetime.fromisoformat(row["created_at"]).astimezone(CHICAGO).strftime("%B")
            months[month] = months.get(month, 0) + 1

        return {
            "total": len(rows),
            "different": len(bottles),
            "bottle": max(bottles.items(), key=lambda item: item[1]) if bottles else None,
            "month": max(months.items(), key=lambda item: item[1]) if months else None,
            "first": rows[0]["bottle_name"] if rows else None,
            "latest": rows[-1]["bottle_name"] if rows else None,
            "hunters": sorted(per_user.items(), key=lambda item: -item[1]),
            "rank": 1 + sum(count > len(rows) for count in per_user.values()),
        }

    @staticmethod
    def add_highlights(embed: discord.Embed, stats: dict):
        bottle, count = stats["bottle"]
        month, month_count = stats["month"]
        embed.add_field(name="🥃 Bottles logged", value=f"**{stats['total']}** ({stats['different']} different)", inline=True)
        embed.add_field(name="❤️ Top bottle", value=f"{bottle} ×{count}", inline=True)
        embed.add_field(name="📈 Wildest month", value=f"{month} ({plural(month_count, 'bottle')})", inline=True)

    async def personal_wrapped(self, guild_id: int, user: discord.abc.User, year: int):
        stats = await self.year_stats(guild_id, year, user.id)
        embed = discord.Embed(title=f"🎁🥃 NeatBot Wrapped {year}", color=GOLD)
        embed.set_thumbnail(url=user.display_avatar.url)

        if not stats["total"]:
            embed.description = (
                f"{user.mention} logged **zero** bottles in {year}.\n"
                "Either you have incredible willpower, or you haven't been telling me things."
            )
        else:
            embed.description = f"{user.mention}, here is your year. I'm not mad. I'm *impressed*."
            self.add_highlights(embed, stats)
            embed.add_field(name="🏁 Started with", value=stats["first"], inline=True)
            embed.add_field(name="🎬 Latest", value=stats["latest"], inline=True)
            embed.add_field(name="🏆 Server rank", value=f"#{stats['rank']} of {len(stats['hunters'])}", inline=True)

        embed.add_field(name="Your tater level", value=f"**{tater_level(stats['total'])}**", inline=False)
        golden = self.state["golden"].get(str(guild_id), {}).get(str(user.id))

        if golden:
            embed.add_field(name="🎫 Golden Pours found", value=str(golden), inline=False)

        embed.set_footer(text="Based on allocations logged with NeatBot. Your secrets are safe-ish with me.")
        return embed

    async def server_wrapped(self, guild_id: int, year: int):
        stats = await self.year_stats(guild_id, year)
        embed = discord.Embed(
            title=f"🎁🎉 NEATBOT WRAPPED {year} IS HERE! 🎉🎁",
            description="The year is almost a dead bottle. Let's see what you maniacs did to the shelves.",
            color=GOLD,
        )

        if stats["total"]:
            self.add_highlights(embed, stats)
            medals = ("🥇", "🥈", "🥉")
            embed.add_field(
                name="🏆 Top hunters",
                value="\n".join(
                    f"{medal} <@{user_id}> — **{count}** · {tater_level(count)}"
                    for medal, (user_id, count) in zip(medals, stats["hunters"])
                ),
                inline=False,
            )

        embed.add_field(name="👀 Want yours?", value="Run `/wrapped` to see your own year and your **tater level**.", inline=False)
        return embed

    @app_commands.command(name="wrapped", description="Your year in bourbon: top bottle, wildest month and tater level.")
    @app_commands.describe(year="Optional year, e.g. 2026")
    async def wrapped(self, interaction: discord.Interaction, year: Optional[app_commands.Range[int, 2020, 2100]] = None):
        if not interaction.guild:
            await interaction.response.send_message("This command only works in a server.", ephemeral=True)
            return

        await interaction.response.defer()
        local = datetime.now(CHICAGO)
        # In January people still mean the year that just ended.
        year = year or (local.year - 1 if local.month == 1 else local.year)
        await interaction.followup.send(embed=await self.personal_wrapped(interaction.guild.id, interaction.user, year))

    # ---------- scheduled posts ----------

    def pour_list(self):
        """Only bottles with details, since many bare names in the list may not be real releases."""
        return [name for name, data in self.bot.bottles.items() if "proof" in data] or list(self.bot.bottles)

    def friday_pour(self):
        return discord.Embed(
            title="🍻 IT'S 5 O'CLOCK ON FRIDAY! 🍻",
            description=(
                f"The Barrel of Destiny has spun, and tonight's pour is…\n\n🥃 **{random.choice(self.pour_list())}** 🥃\n\n"
                f"{random.choice(FRIDAY_DARES)}"
            ),
            color=GOLD,
        )

    async def post_due(self, now: datetime):
        for kind, day in scheduled_posts(now):
            for guild in self.bot.guilds:
                mark = f"{kind}:{day}:{guild.id}"
                channel = post_channel(guild)

                if mark in self.state["posted"] or not channel:
                    continue

                try:
                    embed = self.friday_pour() if kind == "friday" else await self.server_wrapped(guild.id, int(day[:4]))
                    await channel.send(embed=embed)
                except (discord.HTTPException, aiosqlite.Error) as error:
                    print(f"The {kind} post failed in {guild.name}: {error}")
                    continue

                self.state["posted"].append(mark)
                self.save_state()

    async def loop(self):
        await self.bot.wait_until_ready()

        while not self.bot.is_closed():
            try:
                await self.post_due(datetime.now(timezone.utc))
            except Exception as error:
                print(f"Easter egg loop failed: {error!r}")

            # Wake just after the next minute starts, so 5:00 means 5:00.
            await asyncio.sleep(60 - time.time() % 60 + 0.05)


async def setup(bot: commands.Bot):
    bot.add_dynamic_items(SlurpButton)
    await bot.add_cog(EasterEggCog(bot))
