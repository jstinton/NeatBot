"""Auction sales: mods import a CSV of sold lots, and members see real prices in /comps, /worth and /bottle.

This never fetches anything from an auction site. Unicorn's terms ban automated collection without written consent,
so only import files they sent you or records of your own sales.
"""
import asyncio
import csv
import hashlib
import io
import re
import statistics
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import NamedTuple, Optional
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

CHICAGO = ZoneInfo("America/Chicago")
GOLD = discord.Color.from_str("#C9973A")
SOURCE = "Unicorn Auctions"
LINK_HOSTS = {"unicornauctions.com", "www.unicornauctions.com"}
BUYERS_PREMIUM = 0.15
MAX_FILE_BYTES = 20_000_000
ENOUGH_SALES = 5  # below this, a median says very little
STANDARD_SIZES = (700, 750)

COLUMNS = {
    "title": ("lot title", "title", "lot name", "bottle", "name"),
    "price": ("final bid", "winning bid", "hammer price", "hammer", "sold price"),
    "date": ("sale date", "sold date", "end date", "date sold", "date"),
    "size": ("bottle size", "size", "volume"),
    "link": ("lot link", "lot url", "link", "url"),
}
DATE_FORMATS = ("%m/%d/%Y", "%m/%d/%y", "%b %d, %Y", "%B %d, %Y")

# Words that don't tell two bottles apart. Anything else left over in a title sends the lot to a mod.
FILLER = {"kentucky", "straight", "bourbon", "whiskey", "whisky", "the", "year", "years", "yr", "yrs", "yo", "old"}
SIZE_PATTERN = re.compile(r"\b(\d+(?:\.\d+)?)\s*(ml|cl|l|liters?|litres?)\b")
PROOF_PATTERN = re.compile(r"\b(\d+(?:\.\d+)?)\s*proof\b")
ABV_PATTERN = re.compile(r"\b(\d+(?:\.\d+)?)\s*%\s*(?:abv|alc(?:ohol)?(?:\s*/?\s*vol)?)?")
AGE_PATTERN = re.compile(r"\b(\d+)[\s-]*(?:years?|yrs?|yo)\b")
MULTIPLE_PATTERN = re.compile(
    r"\b(?:lot|set|case|pair|bundle|collection)\s+of\b|\b(?:[2-9]|[1-9]\d)\s*x\b|\bx\s*(?:[2-9]|[1-9]\d)\b"
    r"|\((?:[2-9]|1\d)\)|\b(?:[2-9]|[1-9]\d)\s+bottles\b"
)


class Sale(NamedTuple):
    key: str
    title: str
    title_key: str
    price: float
    sold_on: str
    size_ml: Optional[int]
    link: Optional[str]


class BadFile(Exception):
    """The file can't be imported. The message is shown to the mod."""


def money(value: float):
    return f"${value:,.2f}".removesuffix(".00")


def plural(count: int, word: str):
    return f"{count:,} {word}" + ("" if count == 1 else "s")


# ---------- Reading the file ----------

def clean(text: str):
    """Lowercase, without accents or apostrophes."""
    text = unicodedata.normalize("NFKD", re.sub(r"[–—]", "-", text.lower()))
    return " ".join(text.encode("ascii", "ignore").decode().replace("'", "").split())


def parse_price(text: str):
    """Dollars only. Another currency is refused, not guessed at."""
    match = re.fullmatch(r"(?:US)?\$?\s*(\d{1,3}(?:,\d{3})+|\d+)(\.\d{1,2})?(?:\s*USD)?", text.strip(), re.IGNORECASE)
    value = float(match[1].replace(",", "") + (match[2] or "")) if match else 0
    return value or None


def parse_date(text: str):
    text = text.strip()

    try:
        when = datetime.fromisoformat(text)
        return (when.astimezone(CHICAGO) if when.tzinfo else when).date()
    except ValueError:
        pass

    for pattern in DATE_FORMATS:
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue

    return None


def parse_size(text: str):
    match = SIZE_PATTERN.search(clean(text))

    if match:
        scale = {"ml": 1, "cl": 10}.get(match[2], 1000)
        return round(float(match[1]) * scale)

    return int(text) if text.strip().isdigit() and int(text) >= 50 else None


def safe_link(text: str):
    text = text.strip()

    try:
        url = urlparse(text)
    except ValueError:
        return None

    return text if url.scheme == "https" and url.netloc.lower() in LINK_HOSTS and not re.search(r"[\s()<>]", text) else None


def read_sales(raw: bytes, today: date):
    """Read a CSV into sales, plus a count of the rows left out and why."""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")

    if "\0" in text:
        raise BadFile("That isn't a CSV. Export the sheet as CSV and try again.")

    reader = csv.reader(io.StringIO(text, newline=""))

    try:
        headers = [" ".join(re.sub(r"[_-]", " ", header.lower()).split()) for header in next(reader, [])]
        rows = list(reader)
    except csv.Error as error:
        raise BadFile(f"I couldn't read that CSV: {error}.") from error

    places = {
        field: next((headers.index(name) for name in names if name in headers), None) for field, names in COLUMNS.items()
    }
    missing = [f"`{COLUMNS[field][0]}`" for field in ("title", "price", "date") if places[field] is None]

    if missing:
        raise BadFile(f"That file is missing these columns: {', '.join(missing)}. The first row has to be the column names.")

    sales, left_out, repeats = [], Counter(), Counter()

    for row in rows:
        if not any(cell.strip() for cell in row):
            continue

        cell = {field: row[at].strip() if at is not None and at < len(row) else "" for field, at in places.items()}
        price, sold_on = parse_price(cell["price"]), parse_date(cell["date"])

        if not cell["title"]:
            left_out["no title"] += 1
        elif not price:
            left_out["no sale price in dollars"] += 1
        elif not sold_on or sold_on > today:
            left_out["no usable sale date"] += 1
        elif MULTIPLE_PATTERN.search(clean(cell["title"])):
            left_out["more than one bottle in the lot"] += 1
        else:
            title, link = cell["title"][:300], safe_link(cell["link"])
            size = parse_size(cell["size"]) or parse_size(title if SIZE_PATTERN.search(clean(title)) else "")
            identity = link or f"{clean(title)}|{price}|{sold_on}|{size}"
            repeats[identity] += 1

            # Two identical lots can sell for the same price on the same day. The same link twice is one lot.
            if not link:
                identity += f"|{repeats[identity]}"

            key = hashlib.sha256(identity.encode()).hexdigest()
            sales.append(Sale(key, title, title_key(title), price, sold_on.isoformat(), size, link))

    return sales, left_out


# ---------- Matching lots to bottles ----------

def title_key(title: str):
    """The title without its bottle size, so one decision by a mod covers every lot worded the same way."""
    return " ".join(SIZE_PATTERN.sub(" ", clean(title)).split())


def words_in(text: str):
    text = AGE_PATTERN.sub(r"\1 ", SIZE_PATTERN.sub(" ", clean(text)))
    text = re.sub(r"\b([a-z])\.\s*(?=[a-z]\b)", r"\1", text)  # "E.H. Taylor" and "E. H. Taylor" become "eh taylor"
    return frozenset(re.findall(r"\d+\.\d+|[a-z0-9]+", text)) - FILLER


class Matcher:
    """Matches a lot only when every meaningful word in its title is accounted for. Anything else goes to a mod."""

    def __init__(self, bottles: dict):
        self.bottles = bottles
        self.labels = defaultdict(lambda: (set(), set()))  # words -> (bottles with that name, bottles with that alias)

        for name, data in bottles.items():
            aliases = []

            for field in ("aliases", "alias"):
                value = data.get(field) or []
                aliases.extend([value] if isinstance(value, str) else value)

            for at, label in ((0, name), *((1, alias) for alias in aliases)):
                words = words_in(label)

                if words:
                    self.labels[words][at].add(name)

        common = Counter(word for words in self.labels for word in words)
        self.by_word = defaultdict(list)

        for words in self.labels:
            self.by_word[min(words, key=lambda word: (common[word], word))].append(words)

        self.exact = {}

        for name in bottles:
            self.exact.setdefault(clean(name), name)

    def match(self, title: str):
        key = title_key(title)

        if key in self.exact:
            return self.exact[key]

        proofs = [float(number) for number in PROOF_PATTERN.findall(key)]
        proofs += [float(number) * 2 for number in ABV_PATTERN.findall(key)]
        plain = ABV_PATTERN.sub(" ", key)
        words = words_in(plain)
        found = [label for word in words for label in self.by_word.get(word, ()) if label <= words]

        if not found:
            return None

        longest = max(map(len, found))
        best = [label for label in found if len(label) == longest]
        names = set().union(*(self.labels[label][0] for label in best))
        names = names or set().union(*(self.labels[label][1] for label in best))

        if len(names) != 1:
            return None

        name = names.pop()
        proof = self.bottles[name].get("proof")

        # A different proof usually means a different batch.
        if isinstance(proof, (int, float)) and any(abs(proof - number) > 0.5 for number in proofs):
            return None

        extra = words - next(label for label in best if name in self.labels[label][0] | self.labels[label][1])

        if proofs:
            extra -= {"proof", *PROOF_PATTERN.findall(plain)}

        return None if extra else name


# ---------- Storage ----------

async def create_tables(db: aiosqlite.Connection):
    await db.execute(
        """
        CREATE TABLE IF NOT EXISTS auction_sales (
            sale_key TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            title TEXT NOT NULL,
            title_key TEXT NOT NULL,
            bottle_name TEXT,
            price REAL NOT NULL,
            sold_on TEXT NOT NULL,
            size_ml INTEGER,
            link TEXT
        )
        """
    )
    # What mods decided about a title. No bottle means leave those lots out.
    await db.execute("CREATE TABLE IF NOT EXISTS auction_titles (title_key TEXT PRIMARY KEY, bottle_name TEXT)")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_auction_sales_bottle ON auction_sales (bottle_name, sold_on)")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_auction_sales_title ON auction_sales (title_key)")
    await db.commit()


UNDECIDED = "bottle_name IS NULL AND title_key NOT IN (SELECT title_key FROM auction_titles)"


async def save_sales(db_path, sales, bottles: dict):
    """Add new sales, and try again on old ones that had no bottle. Returns how many were new and how many of those matched."""
    async with aiosqlite.connect(db_path) as db:
        decided = dict(await db.execute_fetchall("SELECT title_key, bottle_name FROM auction_titles"))
        waiting = [key for (key,) in await db.execute_fetchall(f"SELECT DISTINCT title_key FROM auction_sales WHERE {UNDECIDED}")]
        keys = {sale.title_key for sale in sales} | set(waiting)

        def match_all():
            matcher = Matcher(bottles)
            return {key: decided[key] if key in decided else matcher.match(key) for key in keys}

        names = await asyncio.to_thread(match_all)
        added = matched = 0

        for sale in sales:
            cursor = await db.execute(
                "INSERT OR IGNORE INTO auction_sales VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (sale.key, SOURCE, sale.title, sale.title_key, names[sale.title_key], sale.price, sale.sold_on, sale.size_ml, sale.link),
            )
            added += cursor.rowcount
            matched += cursor.rowcount if names[sale.title_key] else 0

        await db.executemany(
            "UPDATE auction_sales SET bottle_name = ? WHERE title_key = ? AND bottle_name IS NULL",
            [(names[key], key) for key in waiting if names[key]],
        )
        await db.commit()

    return added, matched


async def waiting_titles(db_path, search: str = "", limit: int = 25):
    """Titles no bottle was found for, most common first: (title_key, lots)."""
    async with aiosqlite.connect(db_path) as db:
        return await db.execute_fetchall(
            f"""
            SELECT title_key, COUNT(*) AS lots FROM auction_sales
            WHERE {UNDECIDED} AND instr(title_key, ?) > 0
            GROUP BY title_key ORDER BY lots DESC, title_key LIMIT ?
            """,
            (clean(search), limit),
        )


async def decide_title(db_path, key: str, bottle_name: Optional[str]):
    """Remember a mod's decision and apply it to every lot with that title. Returns how many lots there are."""
    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute("UPDATE auction_sales SET bottle_name = ? WHERE title_key = ?", (bottle_name, key))

        if cursor.rowcount:
            await db.execute("INSERT OR REPLACE INTO auction_titles VALUES (?, ?)", (key, bottle_name))

        await db.commit()
        return cursor.rowcount


async def recent_sales(db_path, bottle_name: str, today: date, days: int = 365):
    """Standard-size sales, newest first: (price, sold_on, link). Lots with no size given count as standard."""
    async with aiosqlite.connect(db_path) as db:
        return await db.execute_fetchall(
            """
            SELECT price, sold_on, link FROM auction_sales
            WHERE bottle_name = ? AND sold_on >= ? AND (size_ml IS NULL OR size_ml IN (?, ?))
            ORDER BY sold_on DESC, price DESC
            """,
            (bottle_name, (today - timedelta(days=days)).isoformat(), *STANDARD_SIZES),
        )


# ---------- What members see ----------

def summary(sales):
    prices = [price for price, _, _ in sales]
    low, high = min(prices), max(prices)
    spread = money(low) if low == high else f"{money(low)}–{money(high)}"

    if len(prices) < ENOUGH_SALES:
        return f"**{spread}** from only {plural(len(prices), 'sale')} in 12 months, so don't lean on it"

    return f"**Median {money(statistics.median(prices))}**, range {spread}, {plural(len(prices), 'sale')} in 12 months"


def trend(sales, today: date):
    """The last 6 months against the 6 before, when both have enough sales to mean something."""
    middle = (today - timedelta(days=182)).isoformat()
    newer = [price for price, sold_on, _ in sales if sold_on >= middle]
    older = [price for price, sold_on, _ in sales if sold_on < middle]

    if min(len(newer), len(older)) < ENOUGH_SALES:
        return None

    now, before = statistics.median(newer), statistics.median(older)
    change = round((now / before - 1) * 100)
    direction = "📈 Up" if change > 0 else "📉 Down"
    moved = f"{direction} {abs(change)}%" if change else "➡️ Flat"
    return f"{moved}: median {money(before)} → {money(now)} over the last 6 months"


def comps_embed(bottle_name: str, sales, today: date):
    embed = discord.Embed(title=f"🔨 Auction sales: {bottle_name}"[:256], description=summary(sales), color=GOLD)
    middle = statistics.median(price for price, _, _ in sales)
    embed.add_field(
        name="What the buyer really pays",
        value=f"A {money(middle)} winning bid is **{money(middle * (1 + BUYERS_PREMIUM))}** with the 15% buyer's premium, "
              "before tax and shipping.",
        inline=False,
    )
    moved = trend(sales, today)

    if moved:
        embed.add_field(name="Trend", value=moved, inline=False)

    lines = []

    for price, sold_on, link in sales[:5]:
        day = f"{date.fromisoformat(sold_on):%b %d, %Y}"
        line = f"{money(price)} on " + (f"[{day}]({link})" if link else day)

        if len("\n".join([*lines, line])) <= 1024:
            lines.append(line)

    embed.add_field(name="Latest", value="\n".join(lines), inline=False)
    embed.set_footer(text=f"Winning bids at {SOURCE}, before fees. 700 and 750 ml bottles only.")
    return embed


class AuctionSalesCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.importing = asyncio.Lock()

    async def cog_load(self):
        async with aiosqlite.connect(self.bot.allocation_db_path) as db:
            await create_tables(db)

    def today(self):
        return datetime.now(CHICAGO).date()

    async def add_field(self, embed: discord.Embed, bottle_name: str):
        """Add recent sales to /worth and /bottle. A database problem must not break those commands."""
        try:
            sales = await recent_sales(self.bot.allocation_db_path, bottle_name, self.today())
        except aiosqlite.Error as error:
            print(f"Could not read auction sales: {error}")
            return

        if sales and len(embed.fields) < 25:
            embed.add_field(
                name="🔨 Recent auction sales",
                value=f"{summary(sales)}. Winning bids at {SOURCE}, before fees. See `/comps`.",
                inline=False,
            )

    async def bottle_choices(self, interaction: discord.Interaction, current: str):
        return await self.bot.bottle_autocomplete(interaction, current)

    async def title_choices(self, interaction: discord.Interaction, current: str):
        if not interaction.permissions.manage_guild:
            return []

        titles = await waiting_titles(self.bot.allocation_db_path, current)
        return [
            app_commands.Choice(name=f"({lots}) {key}"[:100], value=key) for key, lots in titles if len(key) <= 100
        ]

    @app_commands.command(name="comps", description="See what a bottle has really sold for at auction.")
    @app_commands.describe(name="Example: Weller Antique 107")
    @app_commands.autocomplete(name=bottle_choices)
    async def comps(self, interaction: discord.Interaction, name: str):
        bottle_name, _ = self.bot.find_bottle(name)

        if not bottle_name:
            await interaction.response.send_message(f"Couldn't find `{name[:100]}` in the bottle database.", ephemeral=True)
            return

        sales = await recent_sales(self.bot.allocation_db_path, bottle_name, self.today())

        if not sales:
            await interaction.response.send_message(
                f"I don't have any auction sales for **{bottle_name}** in the last 12 months.", ephemeral=True
            )
            return

        await interaction.response.send_message(embed=comps_embed(bottle_name, sales, self.today()))

    @app_commands.command(name="sales-import", description="Mods: import a CSV of auction sales you have permission to use.")
    @app_commands.describe(file="CSV with lot title, final bid and sale date. Size and lot link are optional.")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def sales_import(self, interaction: discord.Interaction, file: discord.Attachment):
        if file.size > MAX_FILE_BYTES:
            await interaction.response.send_message("That file is over 20 MB. Split it up and import each part.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True, thinking=True)

        try:
            sales, left_out = await asyncio.to_thread(read_sales, await file.read(), self.today())
        except BadFile as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        except discord.HTTPException:
            await interaction.followup.send("I couldn't download that file from Discord. Try again.", ephemeral=True)
            return

        async with self.importing:
            added, matched = await save_sales(self.bot.allocation_db_path, sales, dict(self.bot.bottles))

        lines = [f"✅ Added **{plural(added, 'new sale')}**. {matched:,} matched a bottle."]

        if len(sales) > added:
            lines.append(f"Already had {len(sales) - added:,}.")

        if left_out:
            lines.append("Left out: " + ", ".join(f"{count:,} with {why}" for why, count in left_out.most_common()) + ".")

        if added > matched:
            lines.append(f"{added - matched:,} didn't match a bottle for certain. Sort them out with `/sales-match`.")

        await interaction.followup.send("\n".join(lines), ephemeral=True)

    @app_commands.command(name="sales-match", description="Mods: say which bottle an auction title is, or leave it out.")
    @app_commands.describe(title="An auction title, most common first", bottle="Leave this empty to ignore the title")
    @app_commands.autocomplete(title=title_choices, bottle=bottle_choices)
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def sales_match(self, interaction: discord.Interaction, title: str, bottle: Optional[str] = None):
        name = None

        if bottle:
            name, _ = self.bot.find_exact_bottle(bottle)

            if not name:
                await interaction.response.send_message(
                    f"`{bottle[:100]}` isn't in the bottle database. Pick one from the list.", ephemeral=True
                )
                return

        async with self.importing:
            lots = await decide_title(self.bot.allocation_db_path, title_key(title), name)

        if not lots:
            reply = "No imported sale has that title. Pick one from the list."
        elif name:
            reply = f"✅ {plural(lots, 'lot')} now count as **{name}**, and so will future ones with that title."
        else:
            reply = f"🗑️ Ignoring {plural(lots, 'lot')} with that title, and future ones too."

        await interaction.response.send_message(reply, ephemeral=True)

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.MissingPermissions):
            text = "Only mods with Manage Server can do that."
        else:
            print(f"Auction sales command failed: {error!r}")
            text = "Something went wrong with that. Try again in a minute."

        send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        await send(text, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(AuctionSalesCog(bot))
