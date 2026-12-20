import random
import time
from pathlib import Path
from typing import Optional

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands


SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
TEAM_URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/teams/chi"
BEARS_ABBR = "CHI"
CACHE_SECONDS = 30
BEARS_IMAGE_PATH = Path(__file__).parent / "assets" / "bears.jpg"
NAVY = discord.Color.from_str("#0B162A")
ORANGE = discord.Color.from_str("#C83803")
GREY = discord.Color.from_str("#6B6B6B")

# Placeholders: {us} Bears score, {them} opponent score, {opp} opponent name,
# {margin} point difference, {detail} game clock / quarter text.
WINNING_LINES = [
    "Ohhh, YEAH! Da Bears are up {us} to {them} on the {opp}, {detail}. I'm pourin' a wheated bourbon neat "
    "and I ain't sharin' it, ya jagoff. Up by {margin}! Lake Shore Drive is SHAKIN'!",
    "Listen here, buddy. {us} to {them}, Bears on top, {detail}. The {opp} are gettin' poured out like "
    "bottom-shelf well whiskey down a Wacker Drive sewer grate. Pass the Blanton's!",
    "Hey, hey, HEY! Bears up {margin} on the {opp}! {us}-{them}, {detail}. My barrel-proof is smoother "
    "than this offense and that's sayin' somethin' 'cause this offense is SMOOTH today, pal.",
    "Ya hear that? That's the sound of the {opp} gettin' sent back to the rickhouse. {us} to {them}, "
    "{detail}. Grab me an Italian beef, a pour of the good stuff, and DON'T jinx it.",
    "Bears {us}, {opp} {them}, {detail}. Up by {margin}, and I'm ridin' a high-rye high, ya know? "
    "If this holds, I'm crackin' the allocated bottle. The one I been hidin' from my brother-in-law.",
    "Oh, we're COOKIN' now! {us}-{them} over the {opp}, {detail}. That's a deeper char than a "
    "number-four barrel, baby. Somebody call the tavern on Clark, tell 'em the drinks are on Jon!",
]

LOSING_LINES = [
    "Aw, jeez. Bears down {them} to {us} to the {opp}, {detail}. I'm switchin' to the bottom shelf. "
    "This team don't deserve the Weller, ya know what I mean?",
    "Down {margin}?! To the {opp}?! {them}-{us}, {detail}. I been waitin' all week for this and they "
    "play like a bottle that's been open since the Daley administration. Flat. Oxidized. Garbage.",
    "Listen, I'm not mad. I'm just pourin' a double. {opp} {them}, Bears {us}, {detail}. "
    "That defense is more open than a Pappy bottle at a stranger's house party.",
    "Bears trail {them} to {us}, {detail}. This is like payin' secondary for a bottle and it tastes "
    "like nail polish. I'm askin' for a refund from Halas Hall, pal.",
    "Oh, come ON, ya jagoffs! Down {margin} to the {opp}, {detail}. I'm gonna need somethin' "
    "barrel-proof and a long walk down Michigan Avenue in the sleet to process this.",
    "{opp} {them}, Bears {us}, {detail}. Hey, still time. Still time. That's what I tell myself "
    "about every dusty bottle at the Jewel too, and look how that's goin'. Pour me one.",
]

TIED_LINES = [
    "All knotted up, {us} to {them} with the {opp}, {detail}. My nerves are shot and so's my glass. "
    "Somebody top me off before I start yellin' at the TV again.",
    "{us}-{them}, dead even with the {opp}, {detail}. This is like a blind tastin' where everything "
    "tastes like caramel and regret. Come on, Bears, gimme a finish!",
]

WON_LINES = [
    "FINAL! Bears {us}, {opp} {them}! Ohhh, we're pourin' the GOOD stuff tonight. Break out the "
    "allocated bottle, call the neighbors, it's a Chicago miracle, ya jagoffs!",
    "That's a W, baby! {us} to {them} over the {opp}. Smoother than a fifteen-year wheater and twice "
    "as satisfyin'. Da Bears, Da Bourbon. Nothin' else needed.",
    "Bears win {us}-{them}! The {opp} are goin' home with a bitter finish and a short palate. "
    "Me? I'm goin' to the tavern. Tell Jon to warm up the decanter.",
]

LOST_LINES = [
    "Final. {opp} {them}, Bears {us}. I'm pourin' it out. Not the bourbon, jeez, I'm not an animal. "
    "My hopes. I'm pourin' out my hopes.",
    "Aw, they lost {them} to {us} to the {opp}. Another season of 'next year,' huh? At least the "
    "bourbon never lets me down. Mostly. Except that one store pick. Don't ask.",
    "{opp} win {them}-{us}. That loss is harsher than a cask-strength pour with no water, pal. "
    "I'm goin' to bed. Wake me when we got a quarterback AND a pass rush.",
]

TIE_FINAL_LINES = [
    "A TIE? {us}-{them} with the {opp}? That's like openin' a unicorn bottle and it's just... fine. "
    "Nobody's happy. Pour me somethin' to forget this.",
]

PREGAME_LINES = [
    "Bears and the {opp}, {detail}. I'm already pickin' my game-day pour. If they win, it's the good "
    "stuff. If they lose, it's whatever's in the back of the cabinet, ya know?",
    "Game day's comin': Bears vs. the {opp}, {detail}. Ice the Old Style for the guests, "
    "the bourbon's for me. Let's GO, Bears!",
    "Next up, the {opp}, {detail}. I been aerating this glass all week. Don't let me down, fellas.",
]


def pick(lines: list[str], **values):
    template = random.choice(lines)
    # Guard against a stray brace in a line: fall back to the first line.
    try:
        return template.format(**values)
    except (KeyError, IndexError, ValueError):
        return lines[0].format(**values)


def score_value(competitor: dict) -> Optional[int]:
    score = competitor.get("score")

    if isinstance(score, dict):
        score = score.get("value", score.get("displayValue"))

    try:
        return int(float(score))
    except (TypeError, ValueError):
        return None


def parse_event(event: dict) -> Optional[dict]:
    """Pull the Bears game out of an ESPN event, or None if the Bears aren't in it."""
    competitions = event.get("competitions") or []

    if not competitions:
        return None

    competition = competitions[0]
    competitors = competition.get("competitors") or []
    bears = next((c for c in competitors if (c.get("team") or {}).get("abbreviation") == BEARS_ABBR), None)
    opponent = next((c for c in competitors if c is not bears), None)

    if not bears or not opponent:
        return None

    status = (competition.get("status") or event.get("status") or {}).get("type") or {}
    team = opponent.get("team") or {}

    return {
        "state": status.get("state", "pre"),
        "detail": status.get("shortDetail") or status.get("detail") or "",
        "us": score_value(bears),
        "them": score_value(opponent),
        "opp": team.get("shortDisplayName") or team.get("displayName") or team.get("abbreviation") or "other guys",
        "opp_full": team.get("displayName") or team.get("shortDisplayName") or "Opponent",
        "home": bears.get("homeAway") == "home",
        "link": game_link(event),
    }


def game_link(event: dict) -> Optional[str]:
    # The team feed tags the game page "gamecast"; the scoreboard tags it "live" (or "summary" when it's over).
    links = event.get("links") or []

    for rel in ("gamecast", "live", "summary"):
        for link in links:
            if rel in (link.get("rel") or []) and link.get("href"):
                return link["href"]

    return None


def broadcast(game: dict) -> tuple[str, str, discord.Color]:
    """Return (title, sassy reading, embed color) for a parsed game."""
    us, them = game["us"] or 0, game["them"] or 0
    values = {
        "us": us,
        "them": them,
        "opp": game["opp"],
        "margin": abs(us - them),
        "detail": game["detail"] or "right now",
    }

    if game["state"] == "pre":
        return "🐻 Bears Game Day", pick(PREGAME_LINES, **values), NAVY

    if game["state"] == "post":
        if us > them:
            return "🐻🥃 BEARS WIN!", pick(WON_LINES, **values), ORANGE
        if us < them:
            return "🐻💀 Bears Lose", pick(LOST_LINES, **values), GREY
        return "🐻 Final: A Tie", pick(TIE_FINAL_LINES, **values), NAVY

    if us > them:
        return "🐻🔥 Bears Winning!", pick(WINNING_LINES, **values), ORANGE
    if us < them:
        return "🐻😤 Bears Losing", pick(LOSING_LINES, **values), GREY
    return "🐻😬 All Tied Up", pick(TIED_LINES, **values), NAVY


class BearsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.cached: Optional[dict] = None
        self.cached_at = 0.0

    async def fetch_json(self, session: aiohttp.ClientSession, url: str):
        async with session.get(url) as response:
            if response.status != 200:
                raise ValueError(f"ESPN returned HTTP {response.status}")
            return await response.json(content_type=None)

    async def current_game(self) -> Optional[dict]:
        if self.cached and time.monotonic() - self.cached_at < CACHE_SECONDS:
            return self.cached

        timeout = aiohttp.ClientTimeout(total=8)
        headers = {"User-Agent": "NeatBot/1.0"}

        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            # This week's scoreboard has the live or most recent game.
            scoreboard = await self.fetch_json(session, SCOREBOARD_URL)
            game = None

            for event in scoreboard.get("events") or []:
                game = parse_event(event)

                if game:
                    break

            # Bye week (or the scoreboard rolled over): fall back to the team's next game.
            if not game:
                team = await self.fetch_json(session, TEAM_URL)

                for event in (team.get("team") or {}).get("nextEvent") or []:
                    game = parse_event(event)

                    if game:
                        break

        self.cached, self.cached_at = game, time.monotonic()
        return game

    @app_commands.command(name="bears", description="Get the current Bears score, with a sassy bourbon broadcast.")
    async def bears(self, interaction: discord.Interaction):
        await interaction.response.defer()

        try:
            game = await self.current_game()
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            print(f"/bears could not fetch the score: {exc!r}")
            await interaction.followup.send(
                "Aw, jeez. I can't get the Bears score right now. ESPN's not pickin' up. Try again in a minute, pal."
            )
            return

        if not game:
            await interaction.followup.send(
                "No Bears game on the board right now. Offseason, huh? Guess I'll just drink the bourbon without the heartbreak."
            )
            return

        title, reading, color = broadcast(game)
        embed = discord.Embed(title=title, description=reading, color=color, url=game["link"])

        if game["state"] != "pre":
            home, away = ("Bears", game["opp_full"]) if game["home"] else (game["opp_full"], "Bears")
            home_score, away_score = (game["us"], game["them"]) if game["home"] else (game["them"], game["us"])
            embed.add_field(name="Score", value=f"**{away}** {away_score} @ **{home}** {home_score}", inline=False)

        if game["detail"]:
            embed.add_field(name="Status", value=game["detail"], inline=False)

        embed.set_footer(text="Scores from ESPN. Drink responsibly, ya jagoff.")

        if not BEARS_IMAGE_PATH.exists():
            await interaction.followup.send(embed=embed)
            return

        # Discord puts an embed's image below its text, so the picture gets its own embed first.
        file = discord.File(BEARS_IMAGE_PATH, filename="bears.jpg")
        picture = discord.Embed(color=color).set_image(url="attachment://bears.jpg")
        await interaction.followup.send(file=file, embeds=[picture, embed])


async def setup(bot: commands.Bot):
    await bot.add_cog(BearsCog(bot))
