"""Bar games: Guess the Bottle, Bourbon Duel and the Tater Points leaderboard.

Everything here is pretend. Allocation records are never read or changed.
"""
import asyncio
import json
import os
import random
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import commands


CHICAGO = ZoneInfo("America/Chicago")
STATE_PATH = Path(
    os.getenv(
        "BAR_GAMES_STATE_PATH",
        "/data/bar_games.json" if Path("/data").exists() else Path(__file__).parent / "bar_games.json",
    )
)
GOLD = discord.Color.from_str("#C9973A")
GREEN = discord.Color.from_str("#0B6E3B")
RED = discord.Color.from_str("#C8102E")

CLUE_SECONDS = 25
GUESS_COOLDOWN = 30
GUESS_POINTS = [5, 4, 3, 2]  # fewer points for each extra clue
FILLER_WORDS = {"bourbon", "whiskey", "whisky", "kentucky", "straight", "the", "year", "yr", "years", "old", "release"}

CHALLENGE_SECONDS = 120
ROUND_SECONDS = 60
MAX_ROUNDS = 7
DUEL_POINTS = 3
PICKS = {"neat": "🥃 Neat", "rocks": "🧊 Rocks", "cocktail": "🍹 Cocktail"}
BEATS = {
    ("neat", "rocks"): "Neat laughs at the ice and walks right past it.",
    ("rocks", "cocktail"): "Rocks waters the Cocktail down to sadness.",
    ("cocktail", "neat"): "The Cocktail hides Neat under three cherries and an umbrella.",
}
SILLY_TITLES = [
    "Designated Cork Sniffer", "Keeper of the Empty Glencairn", "Duke of Bottom Shelf", "Assistant to the Ice Cube",
    "Lord of the Plastic Handle", "Grand Spiller of the Realm", "Chief Coaster Officer", "Baron von Backwash",
]
RANKS = [
    (200, "👑 Master Distiller"), (100, "🔥 Barrel Proof"), (50, "🛢️ Single Barrel"),
    (25, "🥃 Small Batch"), (10, "🪑 Barstool Regular"), (0, "🚰 Well Whiskey"),
]


def rank(points: int):
    return next(name for minimum, name in RANKS if points >= minimum)


def plural(count: int, word: str):
    return f"{count} {word}" + ("" if count == 1 else "s")


def key_words(text: str):
    """The words that identify a bottle, so "Weller 12" matches "Weller 12 Year Bourbon"."""
    words = re.findall(r"[a-z0-9]+", re.sub(r"['’.]", "", text.lower()))
    return {word for word in words if word not in FILLER_WORDS and not re.fullmatch(r"20\d\d", word)}


def masked(name: str):
    return re.sub(r"[A-Za-z0-9]+", lambda m: (m[0][0] if m[0][0].isalpha() else "_") + "_" * (len(m[0]) - 1), name)


def clues_for(name: str, data: dict):
    clues = [f"**Style:** {data.get('style') or 'American whiskey'}\n**Proof:** {data['proof']}", f"**List price:** ${data['msrp']:,.2f}"]
    detail = f"**Distillery:** {data['distillery']}" if data.get("distillery") else f"**Tastes like:** {data.get('profile')}"
    clues.append(detail)
    clues.append(f"**The label, slightly smudged:** `{masked(name)}`")
    return clues


# ---------- Guess the Bottle ----------

class GuessModal(discord.ui.Modal, title="Guess the Bottle"):
    answer = discord.ui.TextInput(label="What's in the glass?", placeholder="Weller 12", max_length=100)

    def __init__(self, game: "GuessGame"):
        super().__init__()
        self.game = game

    async def on_submit(self, interaction: discord.Interaction):
        await self.game.guess(interaction, str(self.answer))


class GuessGame(discord.ui.View):
    def __init__(self, cog: "BarGamesCog", guild_id: int, name: str, data: dict):
        super().__init__(timeout=None)
        self.cog, self.guild_id, self.name = cog, guild_id, name
        self.clues = clues_for(name, data)
        self.answers = [key_words(label) for label in (name, *(data.get("aliases") or []))]
        self.shown = 1
        self.guessed: dict[int, int] = {}  # who guessed, and on which clue
        self.over = False
        self.message = None

    def embed(self, ending: str = ""):
        embed = discord.Embed(title="🕵️🥃 GUESS THE BOTTLE", color=GREEN if ending else GOLD)
        embed.description = "\n".join(self.clues[:self.shown]) + (f"\n\n{ending}" if ending else "")

        if not ending:
            more = f"Next clue in {CLUE_SECONDS} seconds." if self.shown < len(self.clues) else f"Last clue! {CLUE_SECONDS} seconds left."
            embed.set_footer(text=f"Worth {GUESS_POINTS[self.shown - 1]} points now. One guess per clue. {more}")

        return embed

    def is_right(self, text: str):
        words = key_words(text)
        return bool(words) and (words in self.answers or self.cog.bot.find_exact_bottle(text)[0] == self.name)

    @discord.ui.button(label="Make a guess", emoji="🥃", style=discord.ButtonStyle.primary)
    async def open_form(self, interaction: discord.Interaction, _button):
        if self.over:
            await interaction.response.send_message("Too late, this one's been poured out.", ephemeral=True)
        elif self.guessed.get(interaction.user.id) == self.shown:
            await interaction.response.send_message("One guess per clue. Wait for the next one.", ephemeral=True)
        else:
            await interaction.response.send_modal(GuessModal(self))

    async def guess(self, interaction: discord.Interaction, text: str):
        if self.over:
            await interaction.response.send_message(f"Too late! It was **{self.name}**.", ephemeral=True)
            return

        if self.guessed.get(interaction.user.id) == self.shown:
            await interaction.response.send_message("One guess per clue. Wait for the next one.", ephemeral=True)
            return

        self.guessed[interaction.user.id] = self.shown

        if not self.is_right(text):
            await interaction.response.send_message("❌ Nope. Swirl, sniff, and try again on the next clue.", ephemeral=True)
            return

        self.over = True  # set before any waiting, so only one person can win
        points = GUESS_POINTS[self.shown - 1]
        note = self.cog.award(self.guild_id, interaction.user.id, points)
        await interaction.response.send_message(
            f"🎉 {interaction.user.mention} got it: **{self.name}**! **+{plural(points, 'Tater Point')}**{note}"
        )
        await self.close(f"✅ **{self.name}**, guessed by {interaction.user.mention}.")

    async def close(self, ending: str):
        self.over = True
        self.stop()

        try:
            await self.message.edit(embed=self.embed(ending), view=None)
        except discord.HTTPException as error:
            print(f"Could not close Guess the Bottle: {error}")

    async def run(self):
        while not self.over:
            await asyncio.sleep(CLUE_SECONDS)

            if self.over:
                return

            if self.shown == len(self.clues):
                await self.close(f"⏰ Nobody got it. It was **{self.name}**. I'm not angry, just disappointed.")
                return

            self.shown += 1

            try:
                await self.message.edit(embed=self.embed(), view=self)
            except discord.HTTPException as error:
                print(f"Could not show the next clue: {error}")


# ---------- Bourbon Duel ----------

class Challenge(discord.ui.View):
    def __init__(self, duel: "Duel"):
        super().__init__(timeout=CHALLENGE_SECONDS)
        self.duel = duel

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.user.id == self.duel.players[1].id:
            return True

        await interaction.response.send_message("This isn't your duel. Start one with `/duel`.", ephemeral=True)
        return False

    @discord.ui.button(label="Accept", emoji="⚔️", style=discord.ButtonStyle.success)
    async def accept(self, interaction: discord.Interaction, _button):
        if self.is_finished():
            return

        self.stop()

        try:
            await interaction.response.defer()
        finally:
            await self.duel.next_round()

    @discord.ui.button(label="Back away slowly", emoji="🐔", style=discord.ButtonStyle.secondary)
    async def decline(self, interaction: discord.Interaction, _button):
        if self.is_finished():
            return

        self.stop()

        try:
            await interaction.response.defer()
        finally:
            await self.duel.finish(None, f"🐔 {self.duel.players[1].mention} backed away slowly. No points, no shame. A little shame.")

    async def on_timeout(self):
        await self.duel.finish(None, f"⏰ {self.duel.players[1].mention} never showed up. The duel is off.")


class PickButton(discord.ui.Button):
    def __init__(self, pick: str):
        emoji, label = PICKS[pick].split(" ")
        super().__init__(label=label, emoji=emoji, style=discord.ButtonStyle.primary)
        self.pick = pick

    async def callback(self, interaction: discord.Interaction):
        await self.view.choose(interaction, self.pick)


class Round(discord.ui.View):
    def __init__(self, duel: "Duel"):
        super().__init__(timeout=ROUND_SECONDS)
        self.duel = duel
        self.picks: dict[int, str] = {}

        for pick in PICKS:
            self.add_item(PickButton(pick))

    async def choose(self, interaction: discord.Interaction, pick: str):
        user_id = interaction.user.id

        if user_id not in [player.id for player in self.duel.players]:
            await interaction.response.send_message("You're in the crowd for this one. Heckle responsibly.", ephemeral=True)
            return

        if user_id in self.picks or self.is_finished():
            await interaction.response.send_message("You're already locked in. No take-backs.", ephemeral=True)
            return

        self.picks[user_id] = pick
        both = len(self.picks) == 2

        if both:
            self.stop()

        try:
            await interaction.response.send_message(f"Locked in: **{PICKS[pick]}**. Tell nobody.", ephemeral=True)
        finally:
            if both:
                await self.duel.settle(self.picks)

    async def on_timeout(self):
        here = [player for player in self.duel.players if player.id in self.picks]

        if here:
            await self.duel.finish(here[0], f"⏰ Only {here[0].mention} picked in time, so they win by forfeit.")
        else:
            await self.duel.finish(None, "⏰ Nobody picked. You both lose. That's a first.")


class Duel:
    def __init__(self, cog: "BarGamesCog", guild_id: int, challenger, opponent):
        self.cog, self.guild_id = cog, guild_id
        self.players = (challenger, opponent)
        self.wins = {challenger.id: 0, opponent.id: 0}
        self.log: list[str] = []
        self.message = None

    def embed(self, text: str):
        one, two = self.players
        score = f"{one.mention} **{self.wins[one.id]} – {self.wins[two.id]}** {two.mention}"
        embed = discord.Embed(title="⚔️🥃 BOURBON DUEL 🥃⚔️", color=RED)
        embed.description = "\n".join([score, "", *self.log, *([""] if self.log else []), text])
        embed.set_footer(text="Neat beats Rocks. Rocks beats Cocktail. Cocktail beats Neat. First to 2 wins.")
        return embed

    async def show(self, text: str, view: Optional[discord.ui.View]):
        try:
            await self.message.edit(content=None, embed=self.embed(text), view=view)
            return True
        except discord.HTTPException as error:
            print(f"Could not update a duel: {error}")
            return False

    def release(self):
        self.cog.dueling.difference_update((self.guild_id, player.id) for player in self.players)

    async def next_round(self):
        text = f"**Round {len(self.log) + 1}:** both of you, pick in secret. {ROUND_SECONDS} seconds!"

        # If the buttons never appeared, nobody can finish this duel, so let both players start another.
        if not await self.show(text, Round(self)):
            self.release()

    async def settle(self, picks: dict[int, str]):
        one, two = self.players
        first, second = picks[one.id], picks[two.id]

        if first == second:
            self.log.append(f"Round {len(self.log) + 1}: both chose {PICKS[first]}. A tie! Great minds, same glass.")
        else:
            winner = one if (first, second) in BEATS else two
            line = BEATS.get((first, second)) or BEATS[(second, first)]
            self.wins[winner.id] += 1
            self.log.append(f"Round {len(self.log) + 1}: {PICKS[first]} vs {PICKS[second]}. {line} Point to {winner.mention}.")

            if self.wins[winner.id] == 2:
                await self.finish(winner, f"🏆 {winner.mention} **wins the duel!**")
                return

        if len(self.log) >= MAX_ROUNDS:
            await self.finish(None, "🤝 That's enough. I'm calling it a draw before somebody spills.")
            return

        await self.next_round()

    async def finish(self, winner, text: str):
        self.release()

        if winner:
            loser = next(player for player in self.players if player.id != winner.id)
            text += self.cog.record_duel(self.guild_id, winner.id, loser.id)
            text += f"\n🎭 Until midnight, {loser.mention} is the **{self.cog.title(self.guild_id, loser.id)}**."

        await self.show(text, None)


class BarGamesCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.guess_tasks: set[asyncio.Task] = set()
        self.guessing: set[int] = set()
        self.last_guess: dict[int, float] = {}
        self.dueling: set[tuple[int, int]] = set()
        self.state = {"points": {}, "titles": {}, "duels": {"day": "", "pairs": []}}
        self.load_state()

    # ---------- saved state ----------

    def load_state(self):
        try:
            saved = json.loads(STATE_PATH.read_text())
            self.state.update({key: saved[key] for key in self.state if isinstance(saved.get(key), dict)})
        except (OSError, ValueError, AttributeError):
            pass

    def save_state(self):
        try:
            STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = STATE_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state))
            tmp.replace(STATE_PATH)
        except OSError as error:
            print(f"Could not save bar game state: {error}")

    async def cog_unload(self):
        for task in self.guess_tasks:
            task.cancel()

    # ---------- points ----------

    @staticmethod
    def today():
        return datetime.now(CHICAGO).date().isoformat()

    def award(self, guild_id: int, user_id: int, points: int):
        """Add points and return a note if the player moved up a rank."""
        scores = self.state["points"].setdefault(str(guild_id), {})
        before = scores.get(str(user_id), 0)
        after = scores[str(user_id)] = before + points
        self.save_state()
        return f"\n📈 New rank: **{rank(after)}**!" if rank(after) != rank(before) else ""

    def title(self, guild_id: int, user_id: int):
        name, day = self.state["titles"].get(str(guild_id), {}).get(str(user_id), ("", ""))
        return name if day == self.today() else ""

    def record_duel(self, guild_id: int, winner_id: int, loser_id: int):
        """The same two people can only earn duel points once a day, so nobody can farm them."""
        today = self.today()

        if self.state["duels"].get("day") != today:
            self.state["duels"] = {"day": today, "pairs": []}

        titles = self.state["titles"].setdefault(str(guild_id), {})
        titles[str(loser_id)] = [random.choice(SILLY_TITLES), today]
        pair = f"{guild_id}:{min(winner_id, loser_id)}:{max(winner_id, loser_id)}"

        if pair in self.state["duels"]["pairs"]:
            self.save_state()
            return " (You two already dueled for points today, so this one's for honor.)"

        self.state["duels"]["pairs"].append(pair)
        return f" **+{DUEL_POINTS} Tater Points**" + self.award(guild_id, winner_id, DUEL_POINTS)

    async def refuse(self, interaction: discord.Interaction):
        """Games stay out of DMs and the allocation tracker."""
        if not interaction.guild:
            await interaction.response.send_message("Bar games only work in a server.", ephemeral=True)
        elif self.bot.is_tracker_channel(interaction.channel):
            await interaction.response.send_message("No games in the tracker channel. Try general!", ephemeral=True)
        else:
            return False

        return True

    @app_commands.command(name="tater-points", description="The bar games leaderboard, plus your own rank.")
    async def tater_points(self, interaction: discord.Interaction):
        if not interaction.guild:
            await interaction.response.send_message("This command only works in a server.", ephemeral=True)
            return

        guild_id = interaction.guild.id
        scores = self.state["points"].get(str(guild_id), {})
        top = sorted(((user, score) for user, score in scores.items() if score), key=lambda item: -item[1])
        lines = []

        for place, (user, score) in enumerate(top[:10], 1):
            title = self.title(guild_id, int(user))
            medal = {1: "🥇", 2: "🥈", 3: "🥉"}.get(place, f"**{place}.**")
            lines.append(f"{medal} <@{user}> **{score}** · {rank(score)}" + (f" · 🎭 *{title}*" if title else ""))

        embed = discord.Embed(title="🥔🏆 TATER POINTS", description="\n".join(lines) or "Nobody has any points yet. Embarrassing.", color=GOLD)
        mine = scores.get(str(interaction.user.id), 0)
        ahead = sum(score > mine for score in scores.values())
        embed.add_field(name="You", value=f"**{plural(mine, 'point')}** · {rank(mine)}" + (f" · #{ahead + 1}" if mine else ""), inline=False)
        embed.add_field(name="Earn more", value="Play `/guess-bottle` or `/duel`.", inline=False)
        await interaction.response.send_message(embed=embed)

    # ---------- commands ----------

    def pour_list(self):
        return [
            name for name, data in self.bot.bottles.items()
            if data.get("proof") and isinstance(data.get("msrp"), (int, float)) and (data.get("distillery") or data.get("profile"))
        ]

    @app_commands.command(name="guess-bottle", description="Start Guess the Bottle: clues appear one by one, first right answer wins.")
    async def guess_bottle(self, interaction: discord.Interaction):
        if await self.refuse(interaction):
            return

        channel_id = interaction.channel_id
        names = self.pour_list()

        if channel_id in self.guessing:
            await interaction.response.send_message("There's already a mystery bottle in this channel. Go guess it!", ephemeral=True)
            return

        if not names or time.monotonic() - self.last_guess.get(channel_id, -GUESS_COOLDOWN) < GUESS_COOLDOWN:
            await interaction.response.send_message("I'm still rinsing the glasses. Try again in a few seconds.", ephemeral=True)
            return

        self.guessing.add(channel_id)

        try:
            name = random.choice(names)
            game = GuessGame(self, interaction.guild.id, name, self.bot.bottles[name])
            await interaction.response.send_message(embed=game.embed(), view=game)
            game.message = await interaction.original_response()
        except Exception:
            self.guessing.discard(channel_id)
            raise

        task = asyncio.create_task(self.play_guess(game, channel_id))
        self.guess_tasks.add(task)
        task.add_done_callback(self.guess_tasks.discard)

    async def play_guess(self, game: GuessGame, channel_id: int):
        try:
            await game.run()
        finally:
            self.guessing.discard(channel_id)
            self.last_guess[channel_id] = time.monotonic()

    @app_commands.command(name="duel", description="Challenge someone to a best-of-three Bourbon Duel.")
    @app_commands.describe(opponent="Who are you calling out?")
    async def duel(self, interaction: discord.Interaction, opponent: discord.Member):
        if await self.refuse(interaction):
            return

        guild_id, me = interaction.guild.id, interaction.user

        if opponent.id == me.id:
            await interaction.response.send_message("You can't duel yourself. That's just drinking alone.", ephemeral=True)
            return

        if opponent.bot:
            await interaction.response.send_message("Bots don't drink. We *judge*. Pick a human.", ephemeral=True)
            return

        seats = {(guild_id, me.id), (guild_id, opponent.id)}

        if seats & self.dueling:
            await interaction.response.send_message("One of you is already in a duel. Finish that one first.", ephemeral=True)
            return

        self.dueling |= seats

        try:
            duel = Duel(self, guild_id, me, opponent)
            view = Challenge(duel)
            await interaction.response.send_message(
                content=opponent.mention,
                embed=duel.embed(f"{me.mention} slams a Glencairn on the bar and points at {opponent.mention}. **Do you accept?**"),
                view=view,
                allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[opponent]),
            )
            duel.message = await interaction.original_response()
        except Exception:
            self.dueling -= seats
            raise


async def setup(bot: commands.Bot):
    await bot.add_cog(BarGamesCog(bot))
