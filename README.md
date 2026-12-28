# NeatBot

NeatBot is a Discord bourbon bot built with Python, `discord.py`, and guild-scoped slash commands.

## Commands

- `/bottle name:` looks up proof, style, MSRP, profile, and similar bottles.
- `/worth name: price:` compares a shelf price to MSRP, fair price, and secondary-ish pricing.
- `/compare bottle_one: bottle_two:` compares two bottles and recommends a pick.
- `/comps name:` shows what a bottle has sold for at auction: median, range, trend and latest sales.
- `/sales-import file:` (mods) imports a CSV of auction sales.
- `/sales-match title: bottle:` (mods) says which bottle an unmatched auction title is, or ignores it.
- `/boty name:` starts a Bottle of the Year scorecard with 1-10 rating buttons and creates a discussion thread.
- `/battle bottle_one: bottle_two:` starts a head-to-head vote and marks the winner with a trophy and the loser with a poop emoji.
- `/alloc-add name:` logs an allocation by hand when the tracker does not pick up a post.
- `/alloc-leaderboard` shows this month's season, or pick `season: Last season` or a `year:`.
- `/alloc-stats` shows your own totals, rank, recent pickups, and season crowns.
- `/referrals` shows the referral contest leaderboard.
- `/referral-stats member:` shows how many people you (or someone else) brought in.
- `/referral-set member: inviter:` (mods) credits a member's referral by hand.
- `/referral-remove member:` (mods) takes a referral credit away.
- `/referral-winners` (mods) posts the 1st/2nd/3rd place podium in the current channel.
- `/referral-export` (mods) downloads every referral on record as a CSV.
- `/bears` posts the current Bears score with a sassy, Chicago-accent bourbon broadcast (ESPN scores).
  When the Bears win, NeatBot also posts a celebration once in `SPORTS_CHANNEL_ID`, or else the channel named "sports" (emoji are ignored).

## Allocation Tracker

In any channel whose name contains `allocation-tracker` (configurable with
`ALLOCATION_TRACKER_CHANNEL_NAME`), NeatBot watches for bottle posts and replies with a
Confirm/Cancel prompt. Threads and forum posts under that channel count too. Confirming
writes the pickup to the annual leaderboard; duplicates from the same person within
`ALLOCATION_DUPLICATE_HOURS` are ignored.

Detection matches a message against `bottles.json` names and aliases plus the curated
`ALLOCATION_EXTRA_ALIASES` table in `bot.py`. Shorthand shorter than the stored name (for
example `Michter's 10` or `King of Kentucky`) is matched word-by-word against bottle names.
If a bottle still is not recognized, add it to `ALLOCATION_EXTRA_ALIASES` — and use
`/alloc-add` in the meantime so the pickup is not lost.

From January 2027 the board runs in **monthly seasons** (`allocation_seasons.py`). Everyone starts at zero on the 1st at midnight
Chicago time, and at 10am a dry office memo in the general channel names last month's winner. Ties share the crown. Nothing is reset or
deleted: a season is a date range over the same records, and yearly totals keep counting. Mods can check the next post with
`/season-preview`.

Allocation history lives in SQLite at `ALLOCATION_DB_PATH`. **This must point at a mounted
volume** (`/data/allocations.db`), or every deploy erases the year. The bot prints a warning
on startup if the path is not under `/data`.

## Auction Sales

`auction_sales.py` shows sold prices from Unicorn Auctions in `/comps`, `/worth` and `/bottle`. It only reads files a mod uploads.
Unicorn's terms ban automated collection, and copying by hand, without their written consent, so **only import files they sent you
or records of your own sales**.

The CSV's first row must be column names: `lot title`, `final bid` and `sale date` are required, `bottle size` and `lot link` are
optional. Prices are winning bids in US dollars, before the buyer's premium. Importing the same file twice adds nothing.

A lot is matched only when every meaningful word in its title fits one bottle. An extra year, a store pick or a different proof goes to
`/sales-match` instead, and that answer is remembered for later imports. Unsold lots and lots of several bottles are left out,
and only 700 and 750 ml sales (or lots with no size given) count toward prices. Sales are stored in the database at `ALLOCATION_DB_PATH`.

## Referral Contest

When a member joins, NeatBot works out which invite link they used and credits whoever
created it. The leaderboard counts members who joined before `REFERRAL_CONTEST_END`
(default: end of Dec 15, 2026, Central) and were still in the server when it closed. Ties go
to whoever reached their total first. Self-invites and bots never count, and a member who
leaves and rejoins keeps their original referral, so nobody gets credit twice.
The hosts (Jon And The Juice and NeatSipper) can't win and are left off the board. Add more user IDs with
`REFERRAL_INELIGIBLE_IDS`, separated by commas.

When the contest closes, NeatBot posts the 1st, 2nd and 3rd place winners in
`REFERRAL_ANNOUNCE_CHANNEL_ID` (or the server's system channel) once. A mod can post them
anywhere with `/referral-winners`.

Setup:

1. In the Discord Developer Portal, open the bot and turn on **Server Members Intent**.
2. Give NeatBot the **Manage Server** permission so it can read invite use counts.
3. Keep that intent on. Tracking is on by default, and without the intent Discord refuses
   the connection and the bot will not start. To run without it, set
   `REFERRAL_TRACKING_ENABLED=false`.
4. Optional: set `REFERRAL_ANNOUNCE_CHANNEL_ID` for the winners post and
   `REFERRAL_LOG_CHANNEL_ID` for a mod channel that logs each join and who invited them.

Every new member also gets a 👑 royal announcement welcoming them to the club and naming
who invited them. It goes to `REFERRAL_WELCOME_CHANNEL_ID` if set, otherwise the first channel
whose name contains `welcome` (`REFERRAL_WELCOME_CHANNEL_NAME`), otherwise the server's
system channel.

Only joins after tracking is turned on are detected. Vanity URLs, invites NeatBot could not
read, and joins before tracking started show up as unknown; fix those with `/referral-set`.
Referral history lives in SQLite at `REFERRAL_DB_PATH` (`/data/referrals.db`), on the volume.
NeatBot snapshots that database to `referral-backups/` next to it on startup and every 6 hours,
keeping the latest 30. Members who join while the bot is offline (a deploy or restart) are
recorded on startup and listed in the log channel so a mod can credit them with `/referral-set`.

## Holiday Posts

On Chicago time, NeatBot posts for Christmas (Dec 25, 8am), New Year (midnight as Jan 1 begins), National Bourbon Day (June 14, noon) and Repeal Day (Dec 5, 5pm). It also posts a Friday 5pm pour and a NeatBot Wrapped recap (Dec 30, noon). They go to `HOLIDAY_CHANNEL_ID`, or else the channel named "general" (emoji are ignored), or else the server's system channel. Mods can check the holiday ones with `/holiday-preview`.

## Bar Games

`/guess-bottle` (clues appear one at a time) and `/duel` (best of three against another member) both pay into `/tater-points`. They live in `bar_games.py`, and scores are saved in `/data/bar_games.json`.

## BOTY and Battle Votes

Votes are saved in `/data` (change the folder with `VOTES_DIR`), and posts show only totals. On startup the bot saves the votes
listed in older posts, then takes the voter IDs off them. Without a volume, posts keep the list, because it's the only copy.

## Easter Eggs

Say "slurp" to rate a pour from 1 to 5 slurps: only the person who said it can vote, and the rating is posted to the channel.

Secret phrases, Golden Pours, the Angel's Share, Tater Court (react 🥔 enough times) and `/wrapped` live in `easter_eggs.py`. `TATER_COURT_VOTES` sets how many potatoes start a trial. `CHAT_TRIGGER_COOLDOWN_SECONDS` sets how often each chat image can repeat in a channel.

## Reactions

NeatBot sometimes adds an emoji to a member's post (`auto_reactions.py`): 🔥 or 💀 when a post names one bottle and one price, an emoji for words like "Malört", ❌ 👎 or ✅ 👍 plus the word in letter emojis on every "nawr" or "yawr", 🐴 🥔 on every "Blanton's", 🥃 on haul photos, the same emoji once three members have used it, and 👀 on about 1 post in 100. It stays off bad news, votes and raffles, the allocation tracker, and channels with a word from `REACTION_SKIP_WORDS` in their name (unless the name also has "test" or "testing"). It needs **Add Reactions** and **Read Message History**. Set `AUTO_REACTIONS=off` to stop it.

## Tests

```sh
pip install -r requirements-dev.txt
python -m pytest
```

## Local Setup

Create `.env`:

```env
DISCORD_TOKEN=your_discord_bot_token_here
GUILD_IDS=your_first_server_id_here,your_second_server_id_here
```

For one server, `GUILD_ID=your_discord_server_id_here` still works. For multiple servers, use `GUILD_IDS` with comma-separated server IDs.

Install and run:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
PYTHONPYCACHEPREFIX=.pycache .venv/bin/python bot.py
```

## Always-On Hosting

Use a worker/background service, not a web service. The bot keeps a gateway connection open to Discord and does not need an HTTP port.

### Railway

1. Push this folder to GitHub.
2. In Railway, create a new project from the GitHub repo.
3. Railway can use the included `Dockerfile` and `railway.json`.
4. Add service variables:
   - `DISCORD_TOKEN`
   - `GUILD_IDS`
5. Deploy.

Railway docs: start commands are the process used to run the deployment, and variables are exposed to the running service as environment variables.

### Render

1. Push this folder to GitHub.
2. In Render, create a new Background Worker from the GitHub repo.
3. Use:
   - Build command: `pip install -r requirements.txt`
   - Start command: `python bot.py`
4. Add environment variables:
   - `DISCORD_TOKEN`
   - `GUILD_IDS`
5. Deploy.

The included `render.yaml` defines the worker shape, but secrets still need to be entered in Render.

## Adding Bottles

Restart the bot after any change. You do not need to resync slash commands when only
bottle data changes.

### Preferred: merge a seed file

Do not hand-edit `bottles.json` for anything more than a one-line tweak — it is 1,400+
entries and it is easy to create a duplicate of a bottle that already exists under a
different name. Use the merge script instead:

```sh
python3 scripts/import_alias_seed.py scripts/seeds/your-seed.json
```

A seed file is a list of `{name, aliases}` objects:

```json
{
  "bottles": [
    {
      "name": "Elmer T. Lee Single Barrel",
      "aliases": ["Elmer T. Lee", "Elmer T Lee", "Elmer Lee", "ETL"]
    }
  ]
}
```

The script:

- writes a timestamped backup to `backups/` first
- matches each seed entry against every existing name **and alias**, ignoring case,
  punctuation, and spacing
- adds only the new aliases when the bottle already exists, never removing an existing one
- creates a minimal `{name, aliases}` entry when it does not
- skips an entry that matches more than one existing bottle rather than guessing

Re-running the same seed is a no-op, so seeds are safe to keep and replay.
`scripts/seeds/allocation-gaps.json` is a worked example.

### Pricing fields are optional

Only about 8% of entries carry `proof`, `msrp`, `profile`, and the price ranges; the rest
are `{name, aliases}` only. The bot degrades gracefully — `/bottle` shows "Unknown" and
`/worth` says it does not have enough pricing data. So **add the name and aliases now and
fill in pricing later**; an alias-only entry is what makes the allocation tracker, `/bottle`,
`/compare`, and `/bottlelist` recognize a bottle at all.

To add pricing to an existing entry, edit it in place with the fields shown on any bottle
that has them (`proof`, `style`, `msrp`, `fair_price_low`, `fair_price_high`,
`secondary_low`, `secondary_high`, `profile`, `similar`, `description`, `verdict_notes`,
`community_score`).

### Which aliases to include

The allocation tracker matches what people actually type, so include the shorthand:
initialisms (`ETL`, `WSR`, `RHF`), the spelling without punctuation (`Michters 10`), and
common nicknames (`Green Label Weller`, `Lot B`). Aliases of three characters or fewer are
matched as whole words only, so they will not fire inside unrelated text.

### Community submissions

`/suggestbottle` writes to `COMMUNITY_BOTTLES_PATH` (`/data/community_bottles.json`), which
is layered over `bottles.json` at load time. That file lives on the volume, not in git — it
is the right place for one-off member additions, and `bottles.json` is the right place for
anything you want in the repo.
