"""The Last Pour: the New Year's Eve game, on Chicago time, in the "whatcha sippin on" channel.

Members enter their last pour of the year and a resolution from 9 PM. NeatBot reads some out at 10 and 11,
voting opens at 11:45, and winners get Tater Points at 11:59. On February 1 every resolution comes back, and its owner says whether it survived.
"""
import asyncio
import json
import os
import random
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

import discord
from discord.ext import commands

from auto_reactions import SOMBER


CHICAGO = ZoneInfo("America/Chicago")
LAST_POUR_CHANNEL_ID = (os.getenv("LAST_POUR_CHANNEL_ID") or "").strip()
STATE_PATH = Path(
    os.getenv(
        "LAST_POUR_STATE_PATH",
        "/data/last_pour.json" if Path("/data").exists() else Path(__file__).parent / "last_pour.json",
    )
)
GOLD = discord.Color.from_str("#C9973A")
WIN_POINTS = 10
KEPT_POINTS = 10
HONESTY_POINTS = 3  # for admitting it
ROASTS_PER_ROUND = 4
MAX_MENUS = 5  # Discord allows 5 menus of 25 choices on a message
RETRY_SECONDS = 20

FEBRUARY = 32 * 24  # hours from the start of December 31 to the start of February 1
# stage: (starts, no longer worth posting after), both as hours and minutes after midnight on December 31
STAGES = {
    "open": ((21, 0), (23, 30)),
    "roast-1": ((22, 0), (22, 45)),
    "roast-2": ((23, 0), (23, 30)),
    "vote": ((23, 45), (23, 57)),
    "results": ((23, 59), (26, 0)),
    "callback": ((FEBRUARY + 18, 0), (FEBRUARY + 36, 0)),  # 6 PM on February 1
    "reckoning": ((FEBRUARY + 42, 0), (FEBRUARY + 66, 0)),  # 6 PM on February 2
}
QUESTIONS = {
    "pour": "🥃 Best last pour",
    "broken": "💔 Resolution most likely to be broken by January 2",
}
# Quitting or cutting back is nobody's punchline, so these are never roasted or bet against.
SERIOUS = re.compile(
    r"\b(?:sober|sobriety|rehab|recovery|dry january|aa)\b|"
    r"\b(?:quit|quitting|stop|stopping|give up|giving up|less|cut back|cut down|cutting back|cutting down)\b.*\b(?:drink(?:ing)?|alcohol|booze)\b|"
    r"\bdrink(?:ing)? (?:a lot |much )?less\b",
    re.IGNORECASE,
)
ROASTS = [
    "We give it until Tuesday.",
    "Bold words from someone with a bottle tracker.",
    "The store guy just laughed and he doesn't know why.",
    "Screenshotted. See you in February.",
    "That pour deserved a better resolution.",
    "Somewhere, a shelf tag just whispered your name.",
    "We love the confidence. We do not believe a word of it.",
    "Your spouse has asked for this in writing.",
    "The pour is a yes. The resolution is a *bless your heart*.",
    "Lasted longer in your head than it will in January.",
]


def clean(text: str, limit: int):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def shown(text: str):
    return discord.utils.escape_mentions(discord.utils.escape_markdown(text))


def is_serious(entry: dict):
    text = f"{entry['bottle']} {entry['resolution']}".replace("’", "'")
    return bool(SOMBER.search(text) or SERIOUS.search(text))


def game_year(now: datetime):
    """The year being finished. Last year's game runs until its resolutions are settled in February."""
    local = now.astimezone(CHICAGO)
    return local.year - 1 if local.month <= 2 else local.year


def at(year: int, when: tuple):
    hour, minute = when
    return datetime(year, 12, 31, tzinfo=CHICAGO) + timedelta(hours=hour, minutes=minute)


def due_stages(now: datetime):
    year = game_year(now)
    return [stage for stage, (start, end) in STAGES.items() if at(year, start) <= now < at(year, end)]


def entries_open(now: datetime):
    year = game_year(now)
    return at(year, STAGES["open"][0]) <= now < at(year, STAGES["vote"][0])


def voting_open(now: datetime):
    year = game_year(now)
    return at(year, STAGES["vote"][0]) <= now < at(year, STAGES["results"][0])


def callback_open(now: datetime):
    year = game_year(now)
    return at(year, STAGES["callback"][0]) <= now < at(year, STAGES["reckoning"][0])


def chunked(lines: list, characters: int = 3800, count: int = 40):
    """Lines grouped so each group fits in one embed, and pinging its members fits in one message."""
    groups, size = [[]], 0

    for line in lines:
        if groups[-1] and (size + len(line) > characters or len(groups[-1]) >= count):
            groups.append([])
            size = 0

        groups[-1].append(line)
        size += len(line) + 2

    return groups


def seconds_until_next(now: datetime):
    year = now.astimezone(CHICAGO).year
    starts = [at(y, start) for y in (year - 1, year, year + 1) for start, _ in STAGES.values()]
    return min((start - now).total_seconds() for start in starts if start > now)


def game_channel(guild: discord.Guild):
    """The "whatcha sippin on" channel. There's no fallback: in a server without one, the game stays quiet."""
    def usable(channel):
        allowed = channel.permissions_for(guild.me)
        return allowed.view_channel and allowed.send_messages and allowed.embed_links

    if LAST_POUR_CHANNEL_ID.isdigit():
        channel = guild.get_channel(int(LAST_POUR_CHANNEL_ID))
        return channel if channel and usable(channel) else None

    def plain(channel):
        return re.sub(r"[^a-z]", "", unicodedata.normalize("NFKC", channel.name).lower())

    found = [channel for channel in guild.text_channels if "sippin" in plain(channel) and usable(channel)]
    return min(found, key=lambda channel: not plain(channel).startswith("what"), default=None)


class EntryModal(discord.ui.Modal, title="The Last Pour"):
    def __init__(self, cog: "LastPourCog", year: int, old: Optional[dict] = None):
        super().__init__(timeout=900)
        self.cog, old = cog, old or {}
        self.bottle = discord.ui.TextInput(
            label=f"Your last pour of {year}", placeholder="Whatever's in the glass", max_length=80, default=old.get("bottle")
        )
        self.resolution = discord.ui.TextInput(
            label=f"Your {year + 1} bourbon resolution", placeholder="One line. We'll remember it.", max_length=90,
            default=old.get("resolution"),
        )
        self.add_item(self.bottle)
        self.add_item(self.resolution)

    async def on_submit(self, interaction: discord.Interaction):
        await self.cog.enter(interaction, self.bottle.value, self.resolution.value)


class EnterView(discord.ui.View):
    def __init__(self, cog: "LastPourCog"):
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="Enter my last pour", emoji="🥃", style=discord.ButtonStyle.success, custom_id="last-pour:enter")
    async def enter(self, interaction: discord.Interaction, _button):
        now = self.cog.now()

        if not entries_open(now):
            await interaction.response.send_message("Entries are closed. The glass is empty.", ephemeral=True)
            return

        old = self.cog.game(interaction.guild.id, game_year(now))["entries"].get(str(interaction.user.id))
        await interaction.response.send_modal(EntryModal(self.cog, game_year(now), old))


class VoteMenu(discord.ui.Select):
    def __init__(self, cog: "LastPourCog", question: str, number: int, options: list):
        super().__init__(
            custom_id=f"last-pour:vote:{question}:{number}", options=options,
            placeholder="Pick one" if not number else "Pick one (more entries)",
        )
        self.cog, self.question = cog, question

    async def callback(self, interaction: discord.Interaction):
        await self.cog.vote(interaction, self.question, self.values[0])


class VoteView(discord.ui.View):
    """With no entries this is only a stand-in, so menus already posted still work after a restart."""
    def __init__(self, cog: "LastPourCog", question: str, entries: Optional[list] = None):
        super().__init__(timeout=None)
        groups = [[]] * MAX_MENUS if entries is None else [entries[i:i + 25] for i in range(0, len(entries), 25)][:MAX_MENUS]

        for number, group in enumerate(groups):
            self.add_item(VoteMenu(cog, question, number, [
                discord.SelectOption(
                    label=clean(entry["bottle" if question == "pour" else "resolution"], 100),
                    description=clean(entry["name"], 100), value=user_id,
                )
                for user_id, entry in group
            ]))


class CallbackView(discord.ui.View):
    def __init__(self, cog: "LastPourCog"):
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="I kept it", emoji="😇", style=discord.ButtonStyle.success, custom_id="last-pour:kept")
    async def kept(self, interaction: discord.Interaction, _button):
        await self.cog.confess(interaction, True)

    @discord.ui.button(label="I broke it", emoji="💔", style=discord.ButtonStyle.danger, custom_id="last-pour:broke")
    async def broke(self, interaction: discord.Interaction, _button):
        await self.cog.confess(interaction, False)


class LastPourCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.task: Optional[asyncio.Task] = None
        self.state = {}

        try:
            saved = json.loads(STATE_PATH.read_text())
            self.state = saved if isinstance(saved, dict) else {}
        except (OSError, ValueError):
            pass

    @staticmethod
    def now():
        return datetime.now(timezone.utc)

    def save_state(self):
        try:
            STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = STATE_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state))
            tmp.replace(STATE_PATH)
        except OSError as error:
            print(f"Could not save Last Pour state: {error}")

    def game(self, guild_id: int, year: int):
        return self.state.setdefault(f"{guild_id}:{year}", {
            "entries": {}, "roasted": [], "votes": {question: {} for question in QUESTIONS}, "posted": [],
        })

    async def cog_load(self):
        self.bot.add_view(EnterView(self))
        self.bot.add_view(CallbackView(self))

        for question in QUESTIONS:
            self.bot.add_view(VoteView(self, question))

        self.task = asyncio.create_task(self.loop())

    async def cog_unload(self):
        if self.task:
            self.task.cancel()

    # ---------- playing ----------

    async def enter(self, interaction: discord.Interaction, bottle: str, resolution: str):
        now = self.now()
        bottle, resolution = clean(bottle, 80), clean(resolution, 90)

        if not entries_open(now):
            await interaction.response.send_message("Too late! Entries just closed.", ephemeral=True)
            return

        if not bottle or not resolution:
            await interaction.response.send_message("I need a pour *and* a resolution. Try again.", ephemeral=True)
            return

        self.game(interaction.guild.id, game_year(now))["entries"][str(interaction.user.id)] = {
            "name": interaction.user.display_name, "bottle": bottle, "resolution": resolution,
        }
        self.save_state()
        await interaction.response.send_message(
            f"🥃 Locked in: **{shown(bottle)}**\n📜 Resolution: *{shown(resolution)}*\n"
            "Press the button again to change it. Voting opens at 11:45 PM Central.",
            ephemeral=True,
        )

    def ballot(self, game: dict, question: str):
        return [(user_id, entry) for user_id, entry in game["entries"].items() if question == "pour" or not is_serious(entry)]

    async def vote(self, interaction: discord.Interaction, question: str, choice: str):
        now = self.now()
        game = self.game(interaction.guild.id, game_year(now))

        if not voting_open(now) or choice not in dict(self.ballot(game, question)):
            text = "Voting is closed."
        elif choice == str(interaction.user.id):
            text = "Voting for yourself? On New Year's Eve? Pick somebody else."
        else:
            game["votes"][question][str(interaction.user.id)] = choice
            self.save_state()
            text = f"🗳️ Vote counted for **{shown(game['entries'][choice]['name'])}**. Pick again to change it."

        await interaction.response.send_message(text, ephemeral=True)

    async def confess(self, interaction: discord.Interaction, kept: bool):
        now = self.now()
        user_id = str(interaction.user.id)
        game = self.game(interaction.guild.id, game_year(now))
        entry = game["entries"].get(user_id)

        if not callback_open(now):
            text = "The books are closed on that one."
        elif not entry:
            text = "You didn't make a resolution. Honestly, the safest move of anyone here."
        else:
            game.setdefault("kept", {})[user_id] = kept
            self.save_state()
            text = f"📜 *{shown(entry['resolution'])}*\n"

            if is_serious(entry):
                text += "Good on you. " if kept else "That's alright. Tomorrow counts too. "
                text += "This one stays between us and won't be in tomorrow's post."
            elif kept:
                text += f"Marked as **kept**. That's **+{KEPT_POINTS} Tater Points** tomorrow, and we're choosing to believe you."
            else:
                text += f"Marked as **broken**. That's **+{HONESTY_POINTS} Tater Points** tomorrow for honesty."

        await interaction.response.send_message(text, ephemeral=True)

    # ---------- posts ----------

    def roast(self, game: dict, year: int):
        fresh = [
            (user_id, entry) for user_id, entry in game["entries"].items()
            if user_id not in game["roasted"] and not is_serious(entry)
        ]
        picked = random.sample(fresh, min(ROASTS_PER_ROUND, len(fresh)))
        lines = [
            f"**{shown(entry['name'])}**'s last pour is **{shown(entry['bottle'])}**.\n"
            f"Resolution: *{shown(entry['resolution'])}*\n{roast}"
            for (_, entry), roast in zip(picked, random.sample(ROASTS, len(picked)))
        ]

        if not lines:
            lines = [f"No new pours to judge. Somebody's sitting there with a full glass of {year} and saying nothing."]

        embed = discord.Embed(title="🎤 Last Pour check-in", description="\n\n".join(lines), color=GOLD)
        embed.set_footer(text=f"{len(game['entries'])} in so far. Entries close at 11:45 PM Central.")
        return embed, [user_id for user_id, _ in picked]

    def winners(self, game: dict, question: str):
        votes = list(game["votes"][question].values())
        most = max((votes.count(user_id) for user_id in set(votes)), default=0)
        return [user_id for user_id in dict.fromkeys(votes) if votes.count(user_id) == most], most

    def results(self, game: dict, year: int):
        embed = discord.Embed(title=f"🏆 The Last Pour of {year}: results", color=GOLD)
        awards = []

        for question, title in QUESTIONS.items():
            ids, votes = self.winners(game, question)
            key = "bottle" if question == "pour" else "resolution"
            lines = [f"<@{user_id}>: **{shown(game['entries'][user_id][key])}**" for user_id in ids[:5]]

            if ids:
                lines.append(f"{votes} vote{'' if votes == 1 else 's'}{' each' if len(ids) > 1 else ''} · +{WIN_POINTS} Tater Points")
                awards += [(user_id, WIN_POINTS) for user_id in ids[:5]]

            embed.add_field(name=title, value="\n".join(lines) or "Nobody voted. The jury was busy pouring.", inline=False)

        embed.set_footer(text=f"Your resolutions are saved. NeatBot never forgets. See you in {year + 1}.")
        return embed, awards

    def callback(self, game: dict, year: int):
        """Every resolution, back from the dead. Serious ones aren't listed, but their owners can still answer."""
        entries = [(user_id, entry) for user_id, entry in game["entries"].items() if not is_serious(entry)]
        lines = [f"<@{user_id}>: *{shown(entry['resolution'])}*" for user_id, entry in entries]
        sends = []

        for group in chunked(lines):
            embed = discord.Embed(description="\n\n".join(group) or None, color=GOLD)
            sends.append({"content": " ".join(line.split(":")[0] for line in group) or None, "embed": embed})

        sends[0]["embed"].title = f"👻 Your {year + 1} resolutions would like a word"
        sends[-1]["embed"].add_field(
            name="Did it survive January?",
            value=(
                f"Press a button. Kept it: **+{KEPT_POINTS} Tater Points**. Broke it and admit it: **+{HONESTY_POINTS}**. "
                "Say nothing and we'll assume the worst.\n\nAnswers close tomorrow at 6 PM Central."
            ),
        )
        sends[-1]["view"] = CallbackView(self)
        return sends

    def reckoning(self, game: dict, year: int):
        kept = game.get("kept", {})
        awards = [(user_id, KEPT_POINTS if survived else HONESTY_POINTS) for user_id, survived in kept.items()]
        groups = {True: [], False: [], None: []}

        for user_id, entry in game["entries"].items():
            if not is_serious(entry):
                groups[kept.get(user_id)].append(f"<@{user_id}>: *{shown(entry['resolution'])}*")

        if not any(groups.values()):
            return [], awards

        lines = []

        for answer, title in (
            (True, f"😇 **Kept it, allegedly** (+{KEPT_POINTS} points)"),
            (False, f"💔 **Broke it and owned it** (+{HONESTY_POINTS} points)"),
            (None, "🦗 **Said nothing, which says everything**"),
        ):
            if groups[answer]:
                lines += [title, *groups[answer]]

        doomed = self.winners(game, "broken")[0][:5]
        called = [
            f"You voted <@{user_id}> most likely to fold. "
            + {True: "They didn't. Apologize.", False: "They folded. Well called.", None: "No word from them. Draw your own conclusions."}[kept.get(user_id)]
            for user_id in doomed
        ]
        sends = [{"embed": discord.Embed(description="\n".join(group), color=GOLD)} for group in chunked(lines)]
        sends[0]["embed"].title = f"⚖️ The {year + 1} resolution reckoning"

        if called:
            sends[-1]["embed"].add_field(name="🔮 How the jury did", value="\n".join(called))

        return sends, awards

    def messages(self, stage: str, game: dict, year: int):
        """What to send for a stage, plus anyone it roasts and anyone it awards."""
        if stage == "open":
            embed = discord.Embed(
                title=f"🎆 THE LAST POUR OF {year} 🎆",
                description=(
                    f"One glass left in {year}. **What's in it?**\n\n"
                    f"Press the button, name your last pour, and give us one bourbon resolution for {year + 1}.\n\n"
                    "🎤 **10 and 11 PM:** NeatBot reads some out and is rude about it\n"
                    "🗳️ **11:45 PM:** entries close, voting opens\n"
                    "🏆 **11:59 PM:** best pour and most doomed resolution win "
                    f"**{WIN_POINTS} Tater Points** each\n\nAll times Central."
                ),
                color=GOLD,
            )
            return [{"embed": embed, "view": EnterView(self)}], [], []

        if stage.startswith("roast"):
            embed, roasted = self.roast(game, year)
            return [{"embed": embed, "view": EnterView(self)}], roasted, []

        if not game["entries"]:
            return [], [], []

        if stage == "vote":
            sends = []

            for question, title in QUESTIONS.items():
                ballot = self.ballot(game, question)

                if ballot:
                    embed = discord.Embed(title=title, description="Vote below before **11:59 PM Central**. No voting for yourself.", color=GOLD)
                    sends.append({"embed": embed, "view": VoteView(self, question, ballot)})

            return sends, [], []

        if stage == "callback":
            return self.callback(game, year), [], []

        if stage == "reckoning":
            # If February 1 was missed, nobody had a chance to answer.
            sends, awards = self.reckoning(game, year) if "callback" in game["posted"] else ([], [])
            return sends, [], awards

        embed, awards = self.results(game, year)
        return [{"content": " ".join(f"<@{user_id}>" for user_id in dict.fromkeys(user_id for user_id, _ in awards)) or None, "embed": embed}], [], awards

    async def post_due(self, now: datetime):
        """Post whatever is due. Returns False if something should be retried."""
        finished, year = True, game_year(now)

        for stage in due_stages(now):
            for guild in self.bot.guilds:
                channel = game_channel(guild)

                if not channel:
                    continue

                game = self.game(guild.id, year)

                if stage in game["posted"]:
                    continue

                sends, roasted, awards = self.messages(stage, game, year)

                try:
                    # After a failure partway, only what's missing goes out again.
                    for number, message in enumerate(sends):
                        part = f"{stage}:{number}"

                        if part not in game["posted"]:
                            await channel.send(**message)
                            game["posted"].append(part)
                            self.save_state()
                except discord.HTTPException as error:
                    print(f"The Last Pour {stage} post failed in {guild.name}: {error}")
                    finished = False
                    continue

                game["posted"].append(stage)
                game["roasted"] += roasted
                self.save_state()
                bar_games = self.bot.get_cog("BarGamesCog")

                for user_id, points in awards if bar_games else []:
                    bar_games.award(guild.id, int(user_id), points)

        return finished

    async def loop(self):
        await self.bot.wait_until_ready()

        for guild in self.bot.guilds:
            channel = game_channel(guild)
            print(f"The Last Pour in {guild.name} goes to: {'#' + channel.name if channel else 'NOWHERE, set LAST_POUR_CHANNEL_ID'}")

        while not self.bot.is_closed():
            finished = False

            try:
                finished = await self.post_due(self.now())
            except Exception as error:
                print(f"Last Pour loop failed: {error!r}")

            await asyncio.sleep(min(seconds_until_next(self.now()), 300 if finished else RETRY_SECONDS) + 0.05)


async def setup(bot: commands.Bot):
    await bot.add_cog(LastPourCog(bot))
