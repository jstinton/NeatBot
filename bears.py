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

import aiohttp
import discord

try:
    # Connects with a real Chrome TLS fingerprint, which bot filters let through when aiohttp gets blocked.
    from curl_cffi.requests import AsyncSession as BrowserSession
except ImportError:  # pragma: no cover - optional until requirements are installed
    BrowserSession = None
from discord import app_commands
from discord.ext import commands


SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
TEAM_URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/teams/chi"
# ESPN serves the same scoreboard from other hosts, which a block on one host may not cover.
WEB_SCOREBOARD_URL = "https://site.web.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
CDN_SCOREBOARD_URL = "https://cdn.espn.com/core/nfl/scoreboard?xhr=1"
# Last resort, not ESPN at all: TheSportsDB's free feed (a few minutes behind ESPN). League 4391 is the NFL.
TSDB_DAY_URL = "https://www.thesportsdb.com/api/v1/json/123/eventsday.php?d={day}&l=4391"
BEARS_ABBR = "CHI"
CACHE_SECONDS = 30
# ESPN rejects requests with an unfamiliar User-Agent (HTTP 403), so look like a browser.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}
FETCH_ATTEMPTS = 2
LIVE_POLL_SECONDS = 60
IDLE_POLL_SECONDS = 10 * 60
# The last good score is saved so /bears can always answer, even if ESPN is down or the bot restarted.
LAST_GAME_PATH = Path(
    os.getenv(
        "BEARS_LAST_GAME_PATH",
        "/data/bears_last_game.json" if Path("/data").exists() else Path(__file__).parent / "bears_last_game.json",
    )
)
# Bears wins are celebrated here. Without an ID, the channel named "sports" is used.
SPORTS_CHANNEL_ID = (os.getenv("SPORTS_CHANNEL_ID") or "").strip()
# Remembers which wins were celebrated, so a restart doesn't post one twice.
CELEBRATED_PATH = Path(os.getenv("BEARS_CELEBRATED_PATH") or LAST_GAME_PATH.with_name("bears_celebrated.json"))
# The scoreboard keeps showing a final for days, so only celebrate a game that kicked off this recently.
CELEBRATE_WINDOW = timedelta(hours=12)
CHICAGO = ZoneInfo("America/Chicago")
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

CELEBRATION_LINES = [
    "🚨 **PUT DOWN WHATEVER YOU'RE DOIN' AND POUR SOMETHIN'!** 🚨\n\nDa Bears just took down the {opp}, "
    "**{us} to {them}**! Crack the wax, wake the neighbors, hug a stranger on the Red Line. "
    "Tonight the allocated stuff is just called *stuff*, ya beautiful jagoffs!",
    "🎺 **BEAR DOWN, CHICAGO BEARS!** 🎺\n\n**{us}-{them}** over the {opp}! I'm cryin' into a glass of "
    "barrel proof and it's only makin' it BETTER. Somebody get me an Italian beef, dipped, and a "
    "bottle I swore I'd never open. I'm openin' it!",
    "🏙️ **THE WHOLE CITY SMELLS LIKE CHARRED OAK AND VICTORY!** 🏙️\n\nBears **{us}**, {opp} **{them}**. "
    "Dye the river orange! Ditka just felt a warm breeze and he don't know why. "
    "Nobody pours under two ounces tonight, that's the law now!",
    "🍾 **POP THE CORK AND LOSE IT, WE AIN'T NEEDIN' IT!** 🍾\n\nThe {opp} came to play and left with a "
    "participation Fireball. **{us} to {them}**, Da Bears! I told my wife this bottle was for a "
    "special occasion. HONEY, IT'S A SPECIAL OCCASION!",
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
        "kickoff": parse_kickoff(competition.get("date") or event.get("date")),
    }


def parse_kickoff(raw: Optional[str]) -> Optional[float]:
    """Turn a feed's UTC start time into a Unix timestamp."""
    try:
        when = datetime.fromisoformat((raw or "").replace("Z", "+00:00"))
    except ValueError:
        return None

    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp()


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


TSDB_FINAL = {"FT", "AOT", "MATCH FINISHED", "FINAL", "FINISHED"}
TSDB_NOT_STARTED = {"", "NS", "NOT STARTED", "TBD", "SCHEDULED"}


def parse_tsdb_event(event: dict) -> Optional[dict]:
    """Turn a TheSportsDB event into the same shape parse_event returns."""
    home, away = event.get("strHomeTeam") or "", event.get("strAwayTeam") or ""

    if "Chicago Bears" not in (home, away):
        return None

    bears_home = home == "Chicago Bears"
    status = (event.get("strStatus") or "").strip()
    state = "post" if status.upper() in TSDB_FINAL else "pre" if status.upper() in TSDB_NOT_STARTED else "in"

    def score(raw):
        try:
            return int(raw)
        except (TypeError, ValueError):
            return None

    home_score, away_score = score(event.get("intHomeScore")), score(event.get("intAwayScore"))
    opp_full = away if bears_home else home

    if state == "pre":
        detail = f"{event.get('dateEvent', '')} {(event.get('strTime') or '')[:5]} UTC".strip()
    elif state == "post":
        detail = "Final"
    else:
        detail = status

    return {
        "state": state,
        "detail": detail,
        "us": home_score if bears_home else away_score,
        "them": away_score if bears_home else home_score,
        "opp": opp_full.split()[-1] if opp_full else "other guys",
        "opp_full": opp_full or "Opponent",
        "home": bears_home,
        "link": None,
        "kickoff": parse_kickoff(
            event.get("strTimestamp") or f"{event.get('dateEvent') or ''}T{event.get('strTime') or ''}"
        ),
    }


def game_is_complete(game: Optional[dict]) -> bool:
    # A started game without both scores is a half-filled feed; don't trust it over a saved score.
    return bool(game) and (game["state"] == "pre" or (game["us"] is not None and game["them"] is not None))


def is_fresh_win(game: Optional[dict], now: float) -> bool:
    if not game or game["state"] != "post" or game["us"] is None or game["them"] is None:
        return False

    kickoff = game.get("kickoff")  # Scores saved by older versions don't have one.
    return game["us"] > game["them"] and bool(kickoff) and 0 <= now - kickoff <= CELEBRATE_WINDOW.total_seconds()


def sports_channel(guild: discord.Guild):
    def usable(channel):
        allowed = channel.permissions_for(guild.me)
        return allowed.view_channel and allowed.send_messages and allowed.embed_links and allowed.attach_files

    if SPORTS_CHANNEL_ID.isdigit():
        channel = guild.get_channel(int(SPORTS_CHANNEL_ID))

        if channel and usable(channel):
            return channel

    # "🏈sports" is the best match, then a name with the word in it, like "sports-talk".
    names = [(channel, re.findall(r"[a-z0-9]+", channel.name.lower())) for channel in guild.text_channels]
    exact = [channel for channel, words in names if words == ["sports"]]
    partial = [channel for channel, words in names if "sports" in words and words != ["sports"]]
    return next((channel for channel in [*exact, *partial] if usable(channel)), None)


def celebration_message(game: dict) -> dict:
    embed = discord.Embed(
        title="🐻🥃🎉 DA BEARS WIN! 🎉🥃🐻",
        description=pick(CELEBRATION_LINES, us=game["us"], them=game["them"], opp=game["opp"]),
        color=ORANGE,
        url=game.get("link"),
    )
    embed.add_field(name="Final", value=f"**Bears {game['us']}**, {game['opp_full']} {game['them']}", inline=False)
    embed.add_field(name="Roll call", value="What's in your victory pour? 👇", inline=False)
    embed.set_footer(text="Bear down. Drink responsibly, ya jagoff.")
    message = {"content": "🐻⬇️ **BEAR DOWN!** 🧡💙", "embeds": [embed]}

    if BEARS_IMAGE_PATH.exists():
        embed.set_image(url="attachment://bears.jpg")
        message["file"] = discord.File(BEARS_IMAGE_PATH, filename="bears.jpg")

    return message


class BearsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.cached: Optional[dict] = None
        self.cached_at = 0.0  # time.monotonic() of the last live fetch
        self.fetched_wall: Optional[float] = None  # time.time() of the last good fetch
        self.no_game = False
        self.last_error: Optional[str] = None
        self.source = "ESPN"
        self.source_url: Optional[str] = None
        self.lock = asyncio.Lock()
        self.poll_task: Optional[asyncio.Task] = None
        self.celebrated = self.load_celebrated()
        self.load_saved()

    async def cog_load(self):
        self.poll_task = asyncio.create_task(self.poll_loop())

    async def cog_unload(self):
        if self.poll_task:
            self.poll_task.cancel()

    # ---------- saved score ----------

    def load_saved(self):
        try:
            saved = json.loads(LAST_GAME_PATH.read_text())
            self.cached, self.fetched_wall = saved["game"], saved["fetched_at"]
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def save(self):
        try:
            LAST_GAME_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = LAST_GAME_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps({"game": self.cached, "fetched_at": self.fetched_wall}))
            tmp.replace(LAST_GAME_PATH)
        except OSError as exc:
            print(f"/bears could not save the last score: {exc!r}")

    # ---------- win celebration ----------

    def load_celebrated(self) -> set:
        try:
            return set(json.loads(CELEBRATED_PATH.read_text()))
        except (OSError, ValueError, TypeError):
            return set()

    def mark_celebrated(self, mark: str):
        self.celebrated.add(mark)

        try:
            CELEBRATED_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = CELEBRATED_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(sorted(self.celebrated)))
            tmp.replace(CELEBRATED_PATH)
        except OSError as exc:
            print(f"Could not save the Bears celebration state: {exc!r}")

    async def celebrate_win(self):
        """Post a fresh Bears win in each server's sports channel, once per game."""
        game = self.cached

        if not is_fresh_win(game, time.time()):
            return

        # The Bears play once a day at most, and the date matches no matter which source had the score.
        day = datetime.fromtimestamp(game["kickoff"], CHICAGO).date().isoformat()

        for guild in self.bot.guilds:
            mark = f"{guild.id}:{day}"

            if mark in self.celebrated:
                continue

            channel = sports_channel(guild)

            if not channel:
                print(f"No channel for the Bears win post in {guild.name}. Set SPORTS_CHANNEL_ID.")
                continue

            try:
                await channel.send(**celebration_message(game))
            except (discord.HTTPException, aiohttp.ClientError, OSError) as exc:
                print(f"Could not post the Bears win in {guild.name}, will retry: {exc!r}")
                continue

            self.mark_celebrated(mark)

    # ---------- fetching ----------

    async def fetch_json(self, session: aiohttp.ClientSession, url: str):
        last_error = None

        for attempt in range(FETCH_ATTEMPTS):
            try:
                async with session.get(url) as response:
                    if response.status == 200:
                        return await response.json(content_type=None)

                    last_error = ValueError(f"ESPN returned HTTP {response.status} for {url}")
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
                last_error = exc

            if attempt < FETCH_ATTEMPTS - 1:
                await asyncio.sleep(0.5 * 2 ** attempt)

        # aiohttp was refused or couldn't connect: try again looking exactly like Chrome.
        if BrowserSession is not None:
            try:
                async with BrowserSession(impersonate="chrome", timeout=8) as browser:
                    response = await browser.get(url)

                if response.status_code == 200:
                    return json.loads(response.content)

                last_error = ValueError(f"HTTP {response.status_code} (aiohttp: {last_error!r})")
            except Exception as exc:
                last_error = ValueError(f"{type(exc).__name__}: {exc} (aiohttp: {last_error!r})")

        raise last_error

    async def fetch_game(self) -> Optional[dict]:
        """Try each score source in order. Returns the Bears game, None if the sources that
        answered have no Bears game, and raises only if every source failed."""
        timeout = aiohttp.ClientTimeout(total=6)
        errors = []
        answered = False

        def espn_events(data):
            return data.get("events") or []

        def cdn_events(data):
            return ((data.get("content") or {}).get("sbData") or {}).get("events") or []

        def team_events(data):
            return (data.get("team") or {}).get("nextEvent") or []

        now = datetime.now(timezone.utc)
        # Evening US games fall on the next UTC day, so check today and yesterday.
        tsdb_days = [(now - timedelta(days=offset)).strftime("%Y-%m-%d") for offset in (0, 1)]
        sources = [
            ("ESPN", SCOREBOARD_URL, espn_events, parse_event),
            ("ESPN", WEB_SCOREBOARD_URL, espn_events, parse_event),
            ("ESPN", CDN_SCOREBOARD_URL, cdn_events, parse_event),
            ("ESPN", TEAM_URL, team_events, parse_event),
            *[
                ("TheSportsDB", TSDB_DAY_URL.format(day=day), lambda d: d.get("events") or [], parse_tsdb_event)
                for day in tsdb_days
            ],
        ]

        async with aiohttp.ClientSession(timeout=timeout, headers=HEADERS) as session:
            for name, url, events_of, parse in sources:
                try:
                    data = await self.fetch_json(session, url)
                except Exception as exc:
                    errors.append(f"{url.split('/')[2]}: {exc}")
                    continue

                answered = True

                for event in events_of(data):
                    game = parse(event)

                    if game_is_complete(game):
                        if name != self.source or url != self.source_url:
                            print(f"/bears is now getting scores from {url}")
                        self.source, self.source_url = name, url
                        return game

        if answered:
            return None  # Sources answered; there's just no Bears game on them.

        raise RuntimeError("; ".join(errors))

    async def refresh(self) -> bool:
        """Update the cached game from ESPN. Returns False if ESPN couldn't be reached."""
        async with self.lock:
            if time.monotonic() - self.cached_at < CACHE_SECONDS and self.fetched_wall:
                return True

            try:
                game = await self.fetch_game()
            except Exception as exc:
                print(f"/bears could not fetch the score: {exc}")
                self.last_error = str(exc)
                return False

            self.last_error = None
            self.cached_at, self.fetched_wall = time.monotonic(), time.time()
            self.no_game = game is None

            if game:
                self.cached = game
                self.save()

            return True

    async def poll_loop(self):
        # Keep the score warm so /bears answers instantly and has something recent if ESPN hiccups.
        await self.bot.wait_until_ready()

        for guild in self.bot.guilds:
            channel = sports_channel(guild)
            print(f"Bears wins in {guild.name} go to: {'#' + channel.name if channel else 'NOWHERE, set SPORTS_CHANNEL_ID'}")

        while not self.bot.is_closed():
            await self.refresh()

            try:
                await self.celebrate_win()
            except Exception as exc:
                # Never let a bad post stop the score updates.
                print(f"Bears win post failed: {exc!r}")

            live = bool(self.cached) and self.cached.get("state") == "in"
            await asyncio.sleep(LIVE_POLL_SECONDS if live else IDLE_POLL_SECONDS)

    # ---------- command ----------

    @app_commands.command(name="bears", description="Get the current Bears score, with a sassy bourbon broadcast.")
    async def bears(self, interaction: discord.Interaction):
        await interaction.response.defer()

        try:
            live = await self.refresh()
            await self.send_broadcast(interaction, live)
        except Exception as exc:
            print(f"/bears failed: {exc!r}")
            # Last resort: answer with whatever we have rather than leaving the command hanging.
            await interaction.followup.send(self.plain_text_score())

    def plain_text_score(self):
        game = self.cached

        if not game:
            return "🐻 Da Bears! Scoreboard's foggier than a Lake Michigan mornin'. Give it a sec and hit /bears again, pal."

        return f"🐻 Bears {game['us'] or 0}, {game['opp']} {game['them'] or 0} ({game['detail']})"

    async def send_broadcast(self, interaction: discord.Interaction, live: bool):
        game = self.cached
        file = discord.File(BEARS_IMAGE_PATH, filename="bears.jpg") if BEARS_IMAGE_PATH.exists() else None

        if not game or (live and self.no_game):
            text = (
                "No Bears game on the board right now. Offseason, huh? Guess I'll just drink the bourbon without the heartbreak."
                if live
                else self.plain_text_score()
            )
            embed = discord.Embed(title="🐻 Da Bears", description=text, color=NAVY)
        else:
            title, reading, color = broadcast(game)
            embed = discord.Embed(title=title, description=reading, color=color, url=game.get("link"))

            if game["state"] != "pre":
                home, away = ("Bears", game["opp_full"]) if game["home"] else (game["opp_full"], "Bears")
                home_score, away_score = (game["us"], game["them"]) if game["home"] else (game["them"], game["us"])
                embed.add_field(name="Score", value=f"**{away}** {away_score} @ **{home}** {home_score}", inline=False)

            if game["detail"]:
                embed.add_field(name="Status", value=game["detail"], inline=False)

        footer = f"Scores from {self.source}. Drink responsibly, ya jagoff."

        if not live and self.fetched_wall:
            minutes = max(1, int((time.time() - self.fetched_wall) // 60))
            footer = f"The scoreboard's slow right now. This is the last score I got, {minutes} min ago. Drink responsibly, ya jagoff."

        if not live and self.last_error:
            # Show why ESPN failed so it can be fixed without digging through server logs.
            footer += f"\nScore error: {self.last_error}"[:300]

        embed.set_footer(text=footer)

        if not file:
            await interaction.followup.send(embed=embed)
            return

        # Discord puts an embed's image below its text, so the picture gets its own embed first.
        picture = discord.Embed(color=embed.color).set_image(url="attachment://bears.jpg")
        await interaction.followup.send(file=file, embeds=[picture, embed])


async def setup(bot: commands.Bot):
    await bot.add_cog(BearsCog(bot))
