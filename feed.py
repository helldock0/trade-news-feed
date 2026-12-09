"""One run: fetch calendar and news, post new items to Discord, save state.json."""
import argparse
import base64
import email.utils
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import config

IST = timezone(timedelta(hours=5, minutes=30))
API = "https://discord.com/api/v10"
CFTC = "https://publicreporting.cftc.gov/resource/6dca-aqww.json"  # the weekly "legacy" report, futures only
BOT_UA = "DiscordBot (https://github.com/helldock0/trade-news-feed, 1.0)"
BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
FLAGS = {"USD": "🇺🇸", "EUR": "🇪🇺", "GBP": "🇬🇧", "JPY": "🇯🇵", "AUD": "🇦🇺",
         "CAD": "🇨🇦", "CHF": "🇨🇭", "NZD": "🇳🇿", "All": "🌐"}
DOTS = {"High": "🔴", "Medium": "🟠"}


# ---------- pure helpers ----------

def ev_key(e):
    return f"{e['title']}|{e['country']}|{e['date']}"


def filter_calendar(raw):
    out = []
    for e in raw:
        if e["country"] in config.CURRENCIES:
            out.append({**e, "ts": int(datetime.fromisoformat(e["date"]).timestamp())})
    return out


def alerts_due(events, alerted, now, window=35 * 60, tag=""):
    return [e for e in events if config.should_alert(e) and 0 < e["ts"] - now <= window
            and tag + ev_key(e) not in alerted]


def upcoming(events, now):
    keys = ("title", "country", "impact", "forecast", "previous", "ts")
    return [{k: e[k] for k in keys} for e in sorted(events, key=lambda e: e["ts"])
            if e["ts"] > now and config.should_alert(e)]


def local(tag):
    return tag.rsplit("}", 1)[-1]  # the tag without its XML namespace


def parse_rss(data):
    """Items of an RSS 2.0 feed or an RSS 1.0 one: same idea, other namespaces and date format."""
    out = []
    for it in ET.fromstring(data).iter():
        if local(it.tag) != "item":
            continue
        kid = {local(c.tag): (c.text or "").strip() for c in it}
        try:
            when = (email.utils.parsedate_to_datetime(kid["pubDate"]) if "pubDate" in kid
                    else datetime.fromisoformat(kid["date"]))
            ts = int(when.timestamp())
        except (KeyError, TypeError, ValueError):
            ts = 0
        link = kid.get("link", "")
        out.append({"id": kid.get("guid") or link, "title": kid.get("title", "").removeprefix("FinancialJuice: "),
                    "link": link, "ts": ts,
                    "text": " ".join(html.unescape(re.sub(r"<[^>]+>", " ", kid.get("description", ""))).split())})
    return out


def parse_results(data):
    """Myfxbook's calendar feed: the events that already have an actual value."""
    out = []
    for it in ET.fromstring(data).iter("item"):
        # the numbers sit in a small HTML table: time left, impact, previous, consensus, actual
        cells = [" ".join(re.sub(r"<[^>]+>", " ", c).split())
                 for c in re.findall(r"<td[^>]*>(.*?)</td>", it.findtext("description") or "", re.S)]
        try:
            ts = int(email.utils.parsedate_to_datetime(it.findtext("pubDate")).timestamp())
        except (TypeError, ValueError):
            continue
        if len(cells) >= 5 and cells[4]:
            out.append({"title": (it.findtext("title") or "").strip(), "ts": ts,
                        "previous": cells[2], "forecast": cells[3], "actual": cells[4]})
    return out


def matches(groups, title):
    return [ch for ch, kws in groups.items()
            if any(re.search(rf"(?<!\w){re.escape(k)}(?!\w)", title, re.I) for k in kws)]


TICKER = re.compile(r"\$[A-Z]{1,5}(?![\w.])")  # FinancialJuice's share tag: "$NVDA", not "$58 billion"


def channels_for(src, title):
    if src in config.FEED_CHANNEL:  # but an option expiry post goes to fx-options, where its AI note is written from it
        return matches({"fx-options": config.ROUTINE["fx-options"]}, title) or [config.FEED_CHANNEL[src]]
    hits = matches(config.ROUTINE, title)  # a routine headline skips the topic channels
    if not hits:
        hits = matches(config.KEYWORDS, title)
        if not {"fed", "central-banks"} & set(hits) and matches({"": config.RATE_WORDS}, title):
            hits.append("central-banks")  # rate talk that names no bank
        if TICKER.search(title):
            hits.append("stocks")
        if RESULT.search(title):
            hits.append("econ-data")
    return ["all-headlines"] + hits if src == "financialjuice" else hits or ["analysis"]


SILENT = 1 << 12  # Discord's flag for a message that arrives without a push or desktop notification


def with_ping_rule(channel, body):
    """body as it goes to Discord: silent, unless config.PING names the channel."""
    return body if channel in config.PING else {**body, "flags": body.get("flags", 0) | SILENT}


def split_messages(lines, limit=1900):
    msgs, cur = [], ""
    for line in lines:
        if cur and len(cur) + 1 + len(line) > limit:
            msgs.append(cur)
            cur = ""
        cur = f"{cur}\n{line}" if cur else line
    return msgs + [cur] if cur else msgs


RESULT = re.compile(r"Actual (\S+) \(Forecast (\S+), Previous")  # "US CPI YoY Actual 3.2% (Forecast 3.1%, Previous 3%)"
NUMBER = re.compile(r"(-?[\d,]*\.?\d+)(.*)")  # the number, then its unit


def is_result(it, events):
    """A data-release headline published within ten minutes after a red-folder event."""
    # shortcut: matched by time only, so same-minute data from another country rides along, add a country check if it gets noisy
    return bool(RESULT.search(it["title"])) and any(config.should_alert(e) and follows(it, e) for e in events)


def follows(it, e):
    return -60 <= it["ts"] - e["ts"] <= 600


def result_note(title):
    """config.surprise's label for a data-release headline, "" when the two numbers cannot be compared."""
    m = RESULT.search(title)
    a, f = (NUMBER.fullmatch(g) for g in m.groups()) if m else (None, None)
    if not a or not f or a[2] != f[2]:  # no forecast given, or different units (K against M)
        return ""
    return config.surprise(float(a[1].replace(",", "")), float(f[1].replace(",", "")))


def note_for(title):
    return next((text for words, text in config.NOTES.items() if words.lower() in title.lower()), "")


def link_to(title, link):
    return f"[{title.replace('[', '(').replace(']', ')')}](<{link}>)"


def headline_line(it):
    note = result_note(it["title"])
    return f"• {link_to(it['title'], it['link'])}" + (f" **{note}**" if note else "")


def with_links(text, links):
    """text with each headline it quotes word for word turned into the link to its source. links: title -> link."""
    # shortcut: a headline the model rewords gets no link, number the headlines in the question if that happens often
    if not links:
        return text
    titles = sorted(links, key=len, reverse=True)  # one pass, longest first: of two titles that overlap, the longer wins
    return re.sub("|".join(map(re.escape, titles)), lambda m: link_to(m[0], links[m[0]]), text)


def result_line(title):
    note = result_note(title)
    return f"• {title}" + (f" **{note}**" if note else "")


def alert_embed(e):
    ts = e["ts"]
    note = note_for(e["title"])
    return {"color": 0xE74C3C, "title": f"{FLAGS.get(e['country'], '')} {e['country']} {e['title']}",
            "description": f"<t:{ts}:t> · <t:{ts}:R>" + (f"\n{note}" if note else ""),
            "fields": [{"name": "Forecast", "value": e["forecast"] or "-", "inline": True},
                       {"name": "Previous", "value": e["previous"] or "-", "inline": True}]}


def event_line(e):
    text = f"<t:{e['ts']}:t> {FLAGS.get(e['country'], e['country'])} {e['title']}"
    return f"{DOTS[e['impact']]} **{text}**" if e["impact"] == "High" else f"{DOTS[e['impact']]} {text}"


def todays_events(events, now):
    day = datetime.fromtimestamp(now, IST).date()
    return sorted((e for e in events if e["impact"] in DOTS
                   and datetime.fromtimestamp(e["ts"], IST).date() == day), key=lambda e: e["ts"])


def daily_embed(events, now):
    text = "\n".join(event_line(e) for e in todays_events(events, now)) or "No medium or high impact events today."
    return {"color": 0x3498DB, "title": f"Today's calendar ({datetime.fromtimestamp(now, IST):%a %d %b})",
            "description": text[:4000]}


def weekly_embed(events):
    lines, last = [], None
    for e in sorted((e for e in events if e["impact"] == "High"), key=lambda e: e["ts"]):
        d = datetime.fromtimestamp(e["ts"], IST).date()
        if d != last:
            lines.append(f"\n**{d:%A %d %b}**")
            last = d
        lines.append(event_line(e))
    return {"color": 0xE74C3C, "title": "High impact events this week",
            "description": ("\n".join(lines).strip() or "No high impact events this week.")[:4000]}


def review_lines(results):
    """Saturday's review: the week's red-folder results by day. Lines, not an embed, so a busy week is split, not cut."""
    lines, last = ["**Week in review: how the red-folder numbers came in**"], None
    for r in sorted(results, key=lambda r: r["ts"]):
        d = datetime.fromtimestamp(r["ts"], IST).date()
        if d != last:
            lines.append(f"\n**{d:%A %d %b}**")
            last = d
        lines.append(result_line(r["title"]))
    return lines if last else lines + ["No results were captured this week."]


def positioning_url(now):
    since = datetime.fromtimestamp(now - 16 * 86400, timezone.utc).date()  # far enough back for two weekly reports
    markets = " OR ".join(f"market_and_exchange_names like '{start}%'" for start in config.POSITIONING.values())
    return CFTC + "?" + urllib.parse.urlencode({
        "$select": "market_and_exchange_names,report_date_as_yyyy_mm_dd,noncomm_positions_long_all,noncomm_positions_short_all",
        "$where": f"report_date_as_yyyy_mm_dd >= '{since}' AND ({markets})",
        "$order": "report_date_as_yyyy_mm_dd DESC", "$limit": 60})


def positioning_lines(rows):
    """Saturday's last section: which way large speculators lean in each market, this week and the week before."""
    def lean(r):
        net = int(r["noncomm_positions_long_all"]) - int(r["noncomm_positions_short_all"])
        return f"net {'long' if net >= 0 else 'short'} {abs(net):,}"

    lines = []
    for name, start in config.POSITIONING.items():
        mine = [r for r in rows if r["market_and_exchange_names"].startswith(start)]  # newest first
        if mine:
            lines.append(f"• {name}: {lean(mine[0])} contracts" + (f" (a week earlier: {lean(mine[1])})" if len(mine) > 1 else ""))
    if not lines:
        return []
    counted = datetime.fromisoformat(rows[0]["report_date_as_yyyy_mm_dd"][:10])
    return [f"\n**How large speculators are positioned** (CFTC futures report, counted {counted:%a %d %b})",
            "Net long means more bets on a rise than on a fall. Net short is the opposite."] + lines


# ---------- questions for the AI notes ----------

def results_question(events, results):
    near = [e for e in events if config.should_alert(e) and any(follows(r, e) for r in results)]
    return ("These numbers were just released.\nScheduled events:\n"
            + "\n".join(f"- {e['country']} {e['title']} (forecast {e['forecast'] or '-'}, previous {e['previous'] or '-'})"
                        for e in near)
            + "\nResults:\n" + "\n".join(f"- {r['title']} {result_note(r['title'])}".rstrip() for r in results)
            + "\n\n" + config.AI_LINES
            + "**What happened:** what the numbers say against their forecasts, in one sentence.\n" + config.AI_TAIL)


def brief_question(recent, events, now):
    heads = "\n".join(f"- {title}" for ts, title, *_ in recent if now - ts < 12 * 3600)
    today = "\n".join(f"- {datetime.fromtimestamp(e['ts'], IST):%H:%M} {e['country']} {e['title']} ({e['impact']} impact)"
                      for e in todays_events(events, now))
    return (f"Headlines from the last 12 hours, oldest first:\n{heads or '- none'}\n\n"
            f"Today's scheduled events, India time:\n{today or '- none'}\n\n"
            "Write the overnight brief. " + config.AI_LINES
            + "**Overnight:** under this label at most five one-line bullets, most important first, each ending with "
              "(small), (medium) or (big) for the reader's markets.\n"
              "**Background:** one sentence on the theme that ties them together.\n"
              "**Watch next:** the one or two scheduled events today that matter most, and why.")


def earlier(recent, heads, channel=None, n=20):
    """The last n headlines that came before the ones a note is about: the story so far. Those of its channel
    when one is named, otherwise all but the routine ones."""
    return [title for _, title, _, src in recent if title not in heads
            and (channel in channels_for(src, title) if channel else not matches(config.ROUTINE, title))][-n:]


def so_far(before):
    return "Earlier headlines, as background only, oldest first:\n" + "\n".join(f"- {t}" for t in before) + "\n\n" if before else ""


def topic_question(channel, heads, before=()):
    return (so_far(before) + f"New headlines in the {channel} channel, oldest first:\n" + "\n".join(f"- {t}" for t in heads) + "\n\n"
            + config.AI_ASKS.get(channel, config.AI_LINES + "**What happened:** one plain sentence that covers the new headlines.\n"
                                 + config.AI_TAIL))


def expiry_table(link, get, ask):
    """The table of an investingLive expiry post, read from its picture by config.VISION_MODELS; "" when the picture
    cannot be found or read. The note is then written from the post's words alone."""
    try:
        # the table is named like "FXO 081226.jpg"; the post's other picture is the category's banner
        found = re.search(r"/cms/media/images/FXO[^\"'?&<>]*\.(?:jpe?g|png|webp)", get(link).decode("utf-8", "replace"))
        if not found:
            print(f"expiry table: no picture in {link}", file=sys.stderr)
            return ""
        picture = get(urllib.parse.urljoin(link, found[0]) + "?width=1024&format=jpg")  # the size and type it was tested with
    except Exception as e:
        print(f"expiry table failed: {e}", file=sys.stderr)
        return ""
    return ask(config.VISION_ASK, True, "data:image/jpeg;base64," + base64.b64encode(picture).decode())[0]


def near_levels(table, pips=50):
    """The levels of a read table within `pips` of their pair's spot price, one line each. Worked out here, not by
    the model: the sums cost a thinking model its whole output allowance (measured 2026-12-09)."""
    out = []
    for pair, spot, rest in re.findall(r"([A-Z]{3}/[A-Z]{3})\W*spot\s*=\s*(\d+\.\d+)\s*\|(.*)", table):
        pip = 0.01 if "JPY" in pair else 0.0001
        for level, size in re.findall(r"(\d+\.\d+)\s*\(([^)]*)\)", rest):
            away = round((float(level) - float(spot)) / pip)
            if abs(away) <= pips:
                out.append(f"- {pair} {level} ({size}): " + (f"{away} pips above" if away > 0 else
                                                            f"{-away} pips below" if away else "at the price"))
    return out


def options_question(text, table, now):
    """The question for the note on the day's option expiries. text: investingLive's post, which names the levels
    that matter. table: its table of every level, as read from the picture, or ""."""
    cut = datetime.fromtimestamp(now, ZoneInfo("America/New_York")).replace(hour=10, minute=0, second=0, microsecond=0)
    return (f"Today's FX option expiry post from investingLive:\n{text[:4000]}\n\n"
            + (f"Its table of today's expiries, one pair a line (spot is the price when the table was made):\n{table}\n\n"
               "The levels within 50 pips of their spot price, already worked out:\n"
               + ("\n".join(near_levels(table)) or "none") + "\n\n" if table else "")
            + f"The 10am New York cut is at {cut.astimezone(IST):%H:%M} India time today.\n\n" + config.AI_ASKS["fx-options"])


def briefs_due(now, done):
    """(name, date) for each note in config.BRIEFS whose time was reached within the last hour, on a weekday of
    that market's own clock, and that `done` (name -> date of its last note) does not show for that day."""
    due = []
    for name, (zone, at) in config.BRIEFS.items():
        there = datetime.fromtimestamp(now, ZoneInfo(zone))
        late = there.hour * 60 + there.minute - int(at[:2]) * 60 - int(at[3:])
        # only within the hour: a feed that comes back in the evening must not post the morning's note
        if there.weekday() < 5 and 0 <= late < 60 and done.get(name) != there.date().isoformat():
            due.append((name, there.date().isoformat()))
    return due


def events_ahead(events, now, hours):
    return "\n".join(f"- {datetime.fromtimestamp(e['ts'], IST):%H:%M} {e['country']} {e['title']} ({e['impact']} impact)"
                     for e in sorted(events, key=lambda e: e["ts"]) if e["impact"] in DOTS and 0 < e["ts"] - now <= hours * 3600)


def session_question(name, about, recent, events, now):
    heads = "\n".join(f"- {title}" for ts, title, *_ in recent if now - ts < 8 * 3600)
    return (f"Headlines from the last 8 hours, oldest first:\n{heads or '- none'}\n\n"
            f"Scheduled events in the next 8 hours, India time:\n{events_ahead(events, now, 8) or '- none'}\n\n"
            f"It is shortly before the {name}. About {about} only. " + config.AI_LINES
            + "**Driving it:** under this label at most three one-line bullets on what is driving it right now, most "
              "important first, each ending with (small), (medium) or (big).\n"
              "**Background:** one sentence on the bigger picture behind them.\n"
              "**Watch next:** the scheduled event or theme that matters most for it in this session.\n"
              "If no headline bears on it, say that in one line instead.")


def must_read_question(heads, picked, before=()):
    return (so_far(before) + "New headlines, oldest first:\n" + "\n".join(f"- {t}" for t in heads)
            + f"\n\nThe reader's rule for what is a must-read:\n{config.MUST_READ}\n\n"
            + ("Your last picks, already sent to the reader:\n" + "\n".join(f"- {p}" for p in picked) + "\n\n" if picked else "")
            + "Pick at most two of the new headlines: those that meet the rule and that you would rate Medium or Big. "
              "Most headlines are neither. One more line on a story you already sent is not a pick, unless it makes "
              "the story bigger; of several that say the same, take one. "
              "If none qualifies, answer with the single word NONE.\n"
              "For each pick: the headline copied exactly as it stands above, alone on its own line, then the lines "
              "below directly under each other, each starting with its label in bold as written. No blank lines, "
              "except one between two picks.\n"
              "**What it means:** one plain sentence.\n" + config.AI_TAIL)


def big_enough(text):
    """A must-read answer without the picks it rates Small. The question asks for Medium and Big only, but a model
    that is not thinking sometimes sends a Small one along. A pick starts at a line that has no bold label."""
    picks = []
    for line in text.split("\n"):
        if not picks or line.strip() and not line.startswith("**"):
            picks.append([])
        picks[-1].append(line)
    small = re.compile(r"\*\*How big:\*\*\W*small", re.I)
    return "\n".join(line for pick in picks if not any(small.match(l) for l in pick) for line in pick).strip()


TV_TILES = 4  # the desk's wall: one big tile and three small ones


def find_all(data, key):
    """Every value kept under key anywhere in parsed JSON."""
    if isinstance(data, dict):
        if key in data:
            yield data[key]
        data = list(data.values())
    if isinstance(data, list):
        for x in data:
            yield from find_all(x, key)


def live_streams(page):
    """[(video id, title)] of what a YouTube channel streams live right now, from its Live tab's page."""
    # shortcut: this reads the page's own data, not an API; if YouTube reshapes it, every channel fails in the log
    # and the wall keeps its last streams. A YouTube Data API key would be the sturdier way then.
    found = re.search(rb"var ytInitialData = (\{.*?\});</script>", page)
    if not found:
        raise ValueError("no ytInitialData in the page: YouTube reshaped it, or sent a consent page")
    data = json.loads(found[1])
    return [(v["contentId"], v["metadata"]["lockupMetadataViewModel"]["title"]["content"])
            for v in find_all(data, "lockupViewModel") if "THUMBNAIL_OVERLAY_BADGE_STYLE_LIVE" in json.dumps(v)]


def tv_question(recent, events, now, streams):
    heads = "\n".join(f"- {title}" for ts, title, *_ in recent[-40:] if now - ts < 3600)
    return (f"Headlines from the last hour, oldest first:\n{heads or '- none'}\n\n"
            f"Scheduled events in the next 2 hours, India time:\n{events_ahead(events, now, 2) or '- none'}\n\n"
            "Live on YouTube right now, as number. channel (what it is good at): the stream's title\n"
            + "\n".join(f"{i}. {name} ({config.TV[name][1]}): {title}" for i, (name, _, title) in enumerate(streams, 1))
            + (f"\n\nThe reader's own rule for the order:\n{config.TV_RULE}" if config.TV_RULE.strip() else "")
            + f"\n\nThe reader's screen shows {min(TV_TILES, len(streams))} of these streams. Which are most likely "
              "showing what matters to the reader's markets right now? Answer with their numbers only, one per line, "
              "the most useful first. Then one last line that starts with 'Why:' and has at most ten words.")


def tv_order(text, streams):
    """An answer to tv_question as (the wall's streams, most useful first; the reason). None when it names none."""
    body, _, why = text.partition("Why:")
    picked = []
    for n in map(int, re.findall(r"^[^\d\n]*(\d+)", body, re.M)):  # the first number on each line
        if 0 < n <= len(streams) and streams[n - 1] not in picked:
            picked.append(streams[n - 1])
    if not picked:
        return None
    picked += [s for s in streams if s not in picked]  # a short answer: the wall fills up in config.TV's order
    return ([{"name": name, "id": vid, "title": title} for name, vid, title in picked[:TV_TILES]],
            " ".join(why.split())[:80])


# ---------- network ----------

def fetch(url):
    # some sites refuse a request that does not say what it accepts
    req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.9",
                                               "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.8"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


class Discord:
    def __init__(self, token):
        self.token, self.guild, self.ids = token, config.GUILD_ID, None

    def channels(self):
        """Looks up the channels, making any that config.CHANNELS names and the server lacks. Once per run, on its first post."""
        existing = self.call("GET", f"/guilds/{self.guild}/channels")
        self.ids = {}
        for cat, names in config.CHANNELS.items():
            cat_id = self.find_or_create(existing, 4, cat, {})
            for name in names:
                self.ids[name] = self.find_or_create(existing, 0, name, {"parent_id": cat_id})

    def find_or_create(self, existing, kind, name, extra):
        for c in existing:
            if c["type"] == kind and c["name"].lower() == name.lower():
                return c["id"]
        made = self.call("POST", f"/guilds/{self.guild}/channels", {"name": name, "type": kind, **extra})
        existing.append(made)
        return made["id"]

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Bot {self.token}", "User-Agent": BOT_UA, "Content-Type": "application/json"}
        for attempt in (0, 1):
            req = urllib.request.Request(API + path, data=data, method=method, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    raw = r.read()
                    return json.loads(raw) if raw else None
            except urllib.error.HTTPError as e:
                text = e.read().decode(errors="replace")
                if e.code == 429 and attempt == 0:
                    time.sleep(json.loads(text).get("retry_after", 1))
                    continue
                raise RuntimeError(f"Discord {method} {path} failed: HTTP {e.code} {text}") from None

    def post(self, channel, body):
        if self.ids is None:
            self.channels()
        # headlines are outside text: never let one ping anybody
        self.call("POST", f"/channels/{self.ids[channel]}/messages",
                  {**with_ping_rule(channel, body), "allowed_mentions": {"parse": []}})


def dry_post(channel, body):
    print(f"--- #{channel}")
    print(json.dumps(body, ensure_ascii=False, indent=1))


def make_ask(keys):
    """keys: provider -> API key. Returns ask(question), or None when no model in config.AI_MODELS has a key."""
    usable = lambda pairs: [(provider, model) for provider, model in pairs if keys.get(provider)]
    models, readers = usable(config.AI_MODELS), usable(config.VISION_MODELS)
    if not models:
        return None

    def ask(question, quick=False, image=None):
        """(answer, model) from the first model that gives one, ("", "") when none does. quick: without thinking.
        image: a picture (a data: URL) for config.VISION_MODELS to read; it is asked without the notes' style."""
        for provider, model in readers if image else models:
            where = config.AI_PROVIDERS[provider]
            messages = ([{"role": "user", "content": [{"type": "text", "text": question},
                                                      {"type": "image_url", "image_url": {"url": image}}]}] if image
                        else [{"role": "system", "content": config.AI_STYLE}, {"role": "user", "content": question}])
            body = {"model": model, **where.get("quick" if quick and "quick" in where else "extra", {}), "messages": messages}
            req = urllib.request.Request(where["url"], data=json.dumps(body).encode(), headers={
                "Authorization": f"Bearer {keys[provider]}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=45) as r:
                    text = (json.loads(r.read())["choices"][0]["message"]["content"] or "").strip()
            except Exception as e:  # rate limit, model withdrawn, no credits, odd reply: the next model gets a try
                print(f"AI {model} failed: {e}", file=sys.stderr)
                text = ""
            if text:
                print(f"AI: {model} answered")  # in the log, so it is clear which model is doing the work
                return text[:3600], model  # two Discord messages at most: run() splits a long note between lines
        return "", ""
    return ask


# ---------- one run ----------

def run(state, now, get, post, ask=None):
    first = not state.get("seen")
    fails = state.setdefault("fails", {})  # source -> runs in a row it has failed
    results = state.setdefault("results", {})  # headline id -> this week's red-folder results, for Saturday's review
    warnings = []
    jobs = []  # AI notes: (channel, heading, question, what to post if no model answers). Written last, so they delay nothing.

    def failed(name, e):
        print(f"{name} failed: {e}", file=sys.stderr)
        fails[name] = fails.get(name, 0) + 1
        if fails[name] == 6:  # say it once, the count starts over when the source works again
            warnings.append(f"⚠️ **{name}** has failed 6 times in a row: {str(e)[:200]}")

    if now - state.get("calendar_fetched", 0) > 3600:
        try:
            state["calendar"] = filter_calendar(json.loads(get(config.CALENDAR_URL)))
            state["calendar_fetched"] = now
            fails.pop("calendar", None)
        except Exception as e:
            failed("calendar", e)
    events = state.setdefault("calendar", [])
    state["upcoming"] = upcoming(events, now)
    state["updated"] = now

    fetched = state.setdefault("fetched", {})  # feed -> when it was last read
    known = state.setdefault("known", [])  # feeds that have been read at least once
    seen_set = set(state.get("seen", []))
    items = []
    for src, url in config.FEEDS.items():
        if src in config.HOME_ONLY and os.environ.get("GITHUB_ACTIONS"):
            continue
        if now - fetched.get(src, 0) < config.FEED_EVERY.get(src, 5) * 60 - 20:  # 20 s of slack for a run that starts late
            continue
        fetched[src] = now
        try:
            new = parse_rss(get(url))
        except Exception as e:
            failed(src, e)
            continue
        fails.pop(src, None)
        if src not in known:
            known.append(src)
            if not seen_set.intersection(it["id"] for it in new):  # a feed added later: its backlog is old news, not posted
                seen_set.update(it["id"] for it in new)
                state.setdefault("seen", []).extend(it["id"] for it in new)
        label = config.FEED_LABEL.get(src)
        for it in new:
            if label:
                it["title"] = f"{label}: {it['title']}"
            channels = channels_for(src, it["title"])
            if is_result(it, events):
                channels.append("red-folder")
            items.append({**it, "src": src, "channels": channels})
    if warnings:
        post("calendar", {"content": "\n".join(warnings)})

    if first:
        state["seen"] = [it["id"] for it in items]
        post("calendar", {"content": "Feed online."})
        return

    if ask and state.get("ai") != config.AI_MODELS:  # AI just switched on, or the model list changed: show it works
        state["ai"] = list(config.AI_MODELS)
        jobs.append(("calendar", "AI notes online", "Say in one short sentence that you are ready to explain market news.",
                     "AI notes are switched on, but no model answered. The feed's log says why."))

    alerted = state.setdefault("alerted", [])
    due = alerts_due(events, alerted, now)
    for e in due:
        post("red-folder", {"embeds": [alert_embed(e)]})
        alerted.append(ev_key(e))
    # Final call on the first run inside the last five and a half minutes, as one message: five minutes before
    # when the feed runs every minute, and the half minute lets a five-minute rhythm that starts late still catch it.
    # Not for an event announced in this same run: that alert already says how soon it is.
    soon = [e for e in alerts_due(events, alerted, now, 5 * 60 + 30, "soon|") if e not in due]
    if soon:
        post("red-folder", {"content": "\n".join(f"⏰ <t:{e['ts']}:R> **{e['country']} {e['title']}**" for e in soon)})
        alerted.extend("soon|" + ev_key(e) for e in soon)
    del alerted[:-500]

    ist = datetime.fromtimestamp(now, IST)
    if ist.hour >= 6:
        if state.get("briefed") != ist.date().isoformat():
            post("calendar", {"embeds": [daily_embed(events, now)]})
            state["briefed"] = ist.date().isoformat()
            jobs.append(("calendar", "Overnight brief", brief_question(state.get("recent", []), events, now), ""))
        week = ist.strftime("%G-W%V")
        if ist.weekday() == 0 and state.get("weekly") != week:
            post("calendar", {"embeds": [weekly_embed(events)]})
            state["weekly"] = week
        if ist.weekday() == 5 and state.get("reviewed") != week:
            lines = review_lines(results.values())
            try:
                lines += positioning_lines(json.loads(get(positioning_url(now))))
            except Exception as e:
                failed("cftc", e)
            for text in split_messages(lines):
                post("calendar", {"content": text})
            if results:
                jobs.append(("calendar", "The week in short", "This week's red-folder results, by day:\n" + "\n".join(lines[1:])
                             + "\n\n" + config.AI_LINES + "**Theme:** the theme of the week, in one sentence.\n"
                               "**Surprises:** the numbers that surprised most, and which way.\n" + config.AI_TAIL, ""))
            state["reviewed"] = week
            results.clear()

    seen = state["seen"]
    fresh = sorted({it["id"]: it for it in items if it["id"] not in seen_set}.values(), key=lambda it: it["ts"])
    new_results = [it for it in fresh if "red-folder" in it["channels"]]
    # keyed by id: a headline that is posted again after a failed run still counts once
    results.update({it["id"]: {"title": it["title"], "ts": it["ts"]} for it in new_results})
    if new_results:
        jobs.append(("red-folder", "What it means", results_question(events, new_results), ""))

    # FinancialJuice words some results as plain news (a rate decision, say). From five minutes after a red-folder
    # event that still has no result, Myfxbook's calendar is asked on each run, until a quarter of an hour has passed.
    waiting = [e for e in events if config.should_alert(e) and 300 <= now - e["ts"] <= 900
               and "result|" + ev_key(e) not in alerted and not any(follows(r, e) for r in results.values())]
    if waiting:
        try:
            rows = parse_results(get(config.RESULTS_URL))
            fails.pop("myfxbook", None)
        except Exception as e:
            rows = []
            failed("myfxbook", e)
        found = {}
        for e in waiting:
            for r in rows:  # same minute, same country: Myfxbook and Forex Factory name events too differently to match by name
                if abs(r["ts"] - e["ts"]) <= 60 and r["title"].startswith(tuple(config.RESULTS_COUNTRY.get(e["country"], ()))):
                    found[f"myfxbook|{r['title']}|{r['ts']}"] = {"ts": r["ts"], "title": (
                        f"{r['title']} Actual {r['actual']} (Forecast {r['forecast'] or '-'}, Previous {r['previous'] or '-'})")}
                    if "result|" + ev_key(e) not in alerted:
                        alerted.append("result|" + ev_key(e))
        if found:
            post("red-folder", {"content": "\n".join(result_line(r["title"]) for r in found.values())})
            results.update(found)
            jobs.append(("red-folder", "What it means", results_question(events, list(found.values())), ""))

    # the last day's headlines: the morning brief is written from them and the desk's terminal page shows them
    recent = state.get("recent", []) + [[it["ts"], it["title"], it["link"], it["src"]] for it in fresh]
    state["recent"] = [r for r in recent if now - r[0] < 86400][-400:]
    by_channel = {}
    for it in fresh:
        for ch in it["channels"]:
            by_channel.setdefault(ch, []).append(it)
    left = {}  # item id -> channels it still has to be posted to
    for ch, its in by_channel.items():
        by_channel[ch] = its[-30:]
        for it in by_channel[ch]:
            left.setdefault(it["id"], set()).add(ch)
    seen.extend(it["id"] for it in fresh if it["id"] not in left)  # trimmed away everywhere
    for ch, its in by_channel.items():
        for text in split_messages([headline_line(it) for it in its]):
            post(ch, {"content": text, "flags": 4})
        # shortcut: if a post fails, items already sent to other channels repeat there next run, upgrade if it ever bites
        for it in its:
            left[it["id"]].discard(ch)
            if not left[it["id"]]:
                seen.append(it["id"])
    del seen[:-3000]

    # investingLive's post has words and a table; FinancialJuice's line there is a bare title, and its pages must
    # never be opened from here (it blocks an address that reads it twice in a minute)
    for it in by_channel.get("fx-options", []):
        if ask and it["src"] == "investinglive":
            table = expiry_table(it["link"], get, ask)
            jobs.append(("fx-options", "How to read today's expiries", options_question(it["text"], table, now), ""))

    pending = state.setdefault("ai_pending", {})  # channel -> headlines waiting for its next AI note
    noted = state.setdefault("ai_noted", {})  # channel -> when its last AI note was asked for
    for ch, every in config.AI_CHANNELS.items():
        # a red-folder result has its note in red-folder already
        pending.setdefault(ch, []).extend(it["title"] for it in by_channel.get(ch, []) if "red-folder" not in it["channels"])
        if pending[ch] and now - noted.get(ch, 0) >= every * 60:
            heads = pending.pop(ch)[-30:]
            jobs.append((ch, "What it means", topic_question(ch, heads, earlier(state["recent"], heads, ch)), ""))
            noted[ch] = now

    if config.MUST_READ.strip():  # the picker reads every new FinancialJuice line but the routine ones
        picks = pending.setdefault("must-read", [])
        picks.extend(it["title"] for it in by_channel.get("all-headlines", []) if not matches(config.ROUTINE, it["title"]))
        if picks and now - noted.get("must-read", 0) >= config.MUST_READ_EVERY * 60 - 20:  # the slack of the feed reads
            heads = pending.pop("must-read")[-60:]
            # no headlines are posted in must-read, so a pick carries the link to its source itself
            sources = {title: link for _, title, link, _ in state["recent"] if title in heads}
            jobs.append(("must-read", "Must read",
                         must_read_question(heads, state.get("picked", []), earlier(state["recent"], heads)), "", sources))
            noted["must-read"] = now

    briefed = state.setdefault("session_briefed", {})  # note in config.BRIEFS -> the day it was last written
    for name, day in briefs_due(now, briefed):
        briefed[name] = day
        for ch, about in config.BRIEF_CHANNELS.items():
            jobs.append((ch, name, session_question(name, about, state["recent"], events, now), ""))

    if ask:
        for channel, heading, question, if_silent, *links in jobs:  # links: only the must-read job brings them
            text, model = ask(question, channel in config.AI_QUICK)
            if channel == "must-read":
                text = big_enough(text)
            if text.strip(" .").upper() == "NONE":  # the must-read picker found nothing worth a post
                continue
            if text:
                shown = with_links(text, links[0] if links else {})
                # a Discord message holds 2000 characters: a longer note goes out as two, split between lines
                for part in split_messages(f"🤖 **{heading}**\n{shown}\n-# AI note by {model}".split("\n")):
                    post(channel, {"content": part})
                if channel == "must-read":  # the last few picks go into the next question, so a story is not sent twice
                    state["picked"] = (state.get("picked", []) + [" ".join(text.split())[:300]])[-6:]
            elif if_silent:
                post(channel, {"content": f"🤖 {if_silent}"})

    # The desk's TV wall reads state["tv"]: the live streams that most likely show what matters now. Not a post.
    # Asked again only once a new headline has come in, so a quiet weekend costs nothing.
    tv, latest = state.setdefault("tv", {}), state["recent"]
    if ask and config.TV and latest and latest[-1][1] != tv.get("last") and now - tv.get("asked", 0) >= config.TV_EVERY * 60:
        tv.update(asked=now, last=latest[-1][1])
        streams = []
        for name, (channel, _) in config.TV.items():
            try:
                streams += [(name, vid, title) for vid, title in live_streams(get(f"https://www.youtube.com/channel/{channel}/streams"))]
            except Exception as e:  # a dropped line or a reshaped page: that channel sits this one out
                print(f"YouTube {name} failed: {e!r}", file=sys.stderr)
        answer = streams and tv_order(ask(tv_question(latest, events, now, streams), "tv" in config.AI_QUICK)[0], streams)
        if answer:  # nothing live, or an answer that names no stream, leaves the wall as it is
            tv["order"], tv["why"] = answer


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    dry = ap.parse_args().dry_run
    token = os.environ.get("DISCORD_BOT_TOKEN")
    if not dry and not token:
        sys.exit("DISCORD_BOT_TOKEN is not set.")
    try:
        with open("state.json", encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    post = dry_post if dry else Discord(token).post
    keys = {provider: os.environ.get(f"{provider.upper()}_API_KEY") for provider in config.AI_PROVIDERS}
    try:
        run(state, int(time.time()), fetch, post, make_ask(keys))
    finally:
        if not dry:
            # written beside the file, then swapped in: the desk's pages read state.json while the feed runs,
            # and a power cut must not leave half a file
            with open("state.json.tmp", "w", encoding="utf-8") as f:
                json.dump(state, f)
            os.replace("state.json.tmp", "state.json")


if __name__ == "__main__":
    main()
