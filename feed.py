"""One run: fetch calendar and news, post new items to Discord, save state.json."""
import argparse
import email.utils
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import config

IST = timezone(timedelta(hours=5, minutes=30))
API = "https://discord.com/api/v10"
OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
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


def parse_rss(data):
    out = []
    for it in ET.fromstring(data).iter("item"):
        link = (it.findtext("link") or "").strip()
        try:
            ts = int(email.utils.parsedate_to_datetime(it.findtext("pubDate")).timestamp())
        except (TypeError, ValueError):
            ts = 0
        title = (it.findtext("title") or "").strip().removeprefix("FinancialJuice: ")
        out.append({"id": (it.findtext("guid") or link).strip(), "title": title, "link": link, "ts": ts})
    return out


def channels_for(src, title):
    if src != "financialjuice":
        return [config.FEED_CHANNEL[src]]
    hits = [ch for ch, kws in config.KEYWORDS.items()
            if any(re.search(rf"(?<!\w){re.escape(k)}(?!\w)", title, re.I) for k in kws)]
    return ["all-headlines"] + hits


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


def headline_line(it):
    note = result_note(it["title"])
    return f"• [{it['title'].replace('[', '(').replace(']', ')')}](<{it['link']}>)" + (f" **{note}**" if note else "")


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
        note = result_note(r["title"])
        lines.append(f"• {r['title']}" + (f" **{note}**" if note else ""))
    return lines if last else lines + ["No results were captured this week."]


# ---------- questions for the AI notes ----------

def results_question(events, results):
    near = [e for e in events if config.should_alert(e) and any(follows(r, e) for r in results)]
    return ("These numbers were just released.\nScheduled events:\n"
            + "\n".join(f"- {e['country']} {e['title']} (forecast {e['forecast'] or '-'}, previous {e['previous'] or '-'})"
                        for e in near)
            + "\nResults:\n" + "\n".join(f"- {r['title']} {result_note(r['title'])}".rstrip() for r in results)
            + "\n\nIn at most three short sentences: what the numbers say, and what that usually means "
              "for the US dollar, gold and US stock indices.")


def brief_question(recent, events, now):
    heads = "\n".join(f"- {title}" for ts, title in recent if now - ts < 12 * 3600)
    today = "\n".join(f"- {datetime.fromtimestamp(e['ts'], IST):%H:%M} {e['country']} {e['title']} ({e['impact']} impact)"
                      for e in todays_events(events, now))
    return (f"Headlines from the last 12 hours, oldest first:\n{heads or '- none'}\n\n"
            f"Today's scheduled events, India time:\n{today or '- none'}\n\n"
            "Write the overnight brief: at most five one-line bullets, most important first. Then one line "
            "starting with 'Today:' that names the one or two scheduled events that matter most, and why.")


# ---------- network ----------

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


class Discord:
    def __init__(self, token):
        self.token = token
        self.guild = config.GUILD_ID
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
        # headlines are outside text: never let one ping anybody
        self.call("POST", f"/channels/{self.ids[channel]}/messages", {**body, "allowed_mentions": {"parse": []}})


def dry_post(channel, body):
    print(f"--- #{channel}")
    print(json.dumps(body, ensure_ascii=False, indent=1))


def make_ask(key):
    def ask(question):
        """(answer, model) from the first model in config.AI_MODELS that gives one, ("", "") when none does."""
        for model in config.AI_MODELS:
            body = {"model": model, "max_completion_tokens": 2000,  # room for a reasoning model to think first
                    "messages": [{"role": "system", "content": config.AI_STYLE}, {"role": "user", "content": question}]}
            req = urllib.request.Request(OPENROUTER, data=json.dumps(body).encode(),
                                         headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=45) as r:
                    text = (json.loads(r.read())["choices"][0]["message"]["content"] or "").strip()
            except Exception as e:  # rate limit, model withdrawn, no credits, odd reply: the next model gets a try
                print(f"AI {model} failed: {e}", file=sys.stderr)
                text = ""
            if text:
                return text[:1700], model  # a Discord message holds 2000 characters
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
        if fails[name] == 6:  # about half an hour: say it once, the count starts over when the source works again
            warnings.append(f"⚠️ **{name}** has failed 6 runs in a row: {str(e)[:200]}")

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

    items = []
    for src, url in config.FEEDS.items():
        try:
            for it in parse_rss(get(url)):
                channels = channels_for(src, it["title"])
                if is_result(it, events):
                    channels.append("red-folder")
                items.append({**it, "channels": channels})
            fails.pop(src, None)
        except Exception as e:
            failed(src, e)
    if warnings:
        post("calendar", {"content": "\n".join(warnings)})

    if first:
        state["seen"] = [it["id"] for it in items]
        post("calendar", {"content": "Feed online."})
        return

    if ask and state.get("ai") != config.AI_MODELS:  # AI just switched on, or the model list changed: show it works
        state["ai"] = list(config.AI_MODELS)
        jobs.append(("calendar", "AI notes online", "Say in one short sentence that you are ready to explain market news.",
                     "AI notes are switched on, but no model answered. The run log on GitHub says why."))

    alerted = state.setdefault("alerted", [])
    due = alerts_due(events, alerted, now)
    for e in due:
        post("red-folder", {"embeds": [alert_embed(e)]})
        alerted.append(ev_key(e))
    # Final call on the run about five minutes before (seven leaves room for a late start), as one message.
    # Not for an event announced in this same run: that alert already says how soon it is.
    soon = [e for e in alerts_due(events, alerted, now, 7 * 60, "soon|") if e not in due]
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
            for text in split_messages(lines):
                post("calendar", {"content": text})
            if results:
                jobs.append(("calendar", "The week in short", "This week's red-folder results, by day:\n" + "\n".join(lines[1:])
                             + "\n\nIn at most five short sentences: the theme of the week, and which numbers surprised.", ""))
            state["reviewed"] = week
            results.clear()

    seen = state["seen"]
    seen_set = set(seen)
    fresh = sorted({it["id"]: it for it in items if it["id"] not in seen_set}.values(), key=lambda it: it["ts"])
    new_results = [it for it in fresh if "red-folder" in it["channels"]]
    # keyed by id: a headline that is posted again after a failed run still counts once
    results.update({it["id"]: {"title": it["title"], "ts": it["ts"]} for it in new_results})
    if new_results:
        jobs.append(("red-folder", "What it means", results_question(events, new_results), ""))
    recent = state.get("recent", []) + [[it["ts"], it["title"]] for it in fresh]
    state["recent"] = [r for r in recent if now - r[0] < 86400][-400:]  # the last day's headlines, for the morning brief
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

    if ask:
        for channel, heading, question, if_silent in jobs:
            text, model = ask(question)
            if text:
                post(channel, {"content": f"🤖 **{heading}**\n{text}\n-# AI note by {model}"})
            elif if_silent:
                post(channel, {"content": f"🤖 {if_silent}"})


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
    key = os.environ.get("OPENROUTER_API_KEY")
    try:
        run(state, int(time.time()), fetch, post, make_ask(key) if key and config.AI_MODELS else None)
    finally:
        if not dry:
            with open("state.json", "w", encoding="utf-8") as f:
                json.dump(state, f)


if __name__ == "__main__":
    main()
