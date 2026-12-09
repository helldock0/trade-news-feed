"""Central bank rate decisions, read straight from the bank's own site the moment they are published, and posted in
red-folder (the banks are in config.WATCH). pi/run.sh starts this every minute; it does nothing unless one of
them is about to come out. FinancialJuice is read only every 2 minutes, and its headline can come in after that."""
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

import config
from feed import BROWSER_UA, FLAGS, IST, Discord

# Seconds: how often the page is asked for, from how long before the scheduled time, until how long after it.
# The banks' sites keep a page in their cache for 2 to 60 seconds; get() asks past that cache every time.
EVERY, BEFORE, AFTER = 2, 20, 300


def end(e, bank):
    """When the window closes: AFTER past the calendar's time, or for a bank with no set time the hour "until" on its
    day. That one stays put when the calendar moves the time to the real one, so a decision is not read twice."""
    if "until" not in bank:
        return e["ts"] + AFTER
    day = datetime.fromtimestamp(e["ts"], ZoneInfo(bank["tz"]))
    return day.replace(hour=bank["until"], minute=0, second=0).timestamp()


def due(events, now):
    """(currency, event) of the decision to watch for: one whose window opens within 90 seconds (one cron minute) or
    is open. shortcut: one at a time, so of two banks deciding in the same window only the first is read."""
    for e in events:
        bank = config.WATCH.get(e["country"])
        if bank and e["title"] == bank["event"] and e["ts"] - BEFORE - 90 <= now < end(e, bank):
            return e["country"], e
    return None


def quote(page, patterns):
    """The lines the patterns find in the page, the decision first; [] while the decision is not there."""
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style)\b.*?</\1>", "", page))).split())
    found = [re.search(p, text) for p in patterns]
    return [m.group(0).rstrip(".") + "." for m in found if m] if found[0] else []


def get(url):
    # a new query each time, so a cached copy of the page from before the release is not what comes back; not for
    # the BoJ's PDF: its site has no cache and answers a query with a redirect to the address without it
    pdf = url.endswith(".pdf")
    req = urllib.request.Request(url if pdf else f"{url}?t={time.time_ns()}", headers={"User-Agent": BROWSER_UA})
    with urllib.request.urlopen(req, timeout=5) as r:
        body = r.read()
    if pdf:
        body = subprocess.run(["pdftotext", "-", "-"], input=body, capture_output=True, check=True).stdout
    return body.decode("utf-8", "replace")


def read(bank, day, get):
    """(lines, address of the decision's page): no lines while it is not published."""
    url = bank["page"].format(day).lower()
    page = get(url)
    if "link" in bank:  # the list of decisions: follow its link to the day's page once there is one
        link = re.search(bank["link"].format(day), page)
        if not link:
            return [], url
        url = urljoin(url, html.unescape(link.group(0)))
        page = get(url)
    return quote(page, bank["quote"]), url


def watch(currency, e, get, post, clock=time.time, sleep=time.sleep):
    bank = config.WATCH[currency]
    day = datetime.fromtimestamp(e["ts"], ZoneInfo(bank["tz"]))
    sleep(max(0, e["ts"] - BEFORE - clock()))
    tries, stop = 0, end(e, bank)
    while clock() < stop:
        tries += 1
        try:
            lines, url = read(bank, day, get)
        except Exception:  # "not found" until it is published; a timeout or dropped line is just one more try
            lines = []
        if lines:
            seen = clock()
            at = f"{datetime.fromtimestamp(seen, IST):%H:%M:%S} IST, {seen - e['ts']:.0f} s after the scheduled time"
            site = urlsplit(url).netloc.removeprefix("www.")
            post("red-folder", {"content": "\n".join([f"{FLAGS[currency]} **{bank['bank']} decision**, read on {site} at {at}",
                                                      *lines, f"<{url}>"])})
            print(f"watch: {bank['bank']} decision seen at {at} ({tries} tries)")  # in the log, to compare with FinancialJuice
            # stay until the window closes: the next minute's start then finds this one still running and stops
            sleep(max(0, stop - clock()))
            return
        sleep(EVERY)
    print(f"watch: no {bank['bank']} decision at {bank['page'].format(day).lower()} by "
          f"{datetime.fromtimestamp(stop, IST):%H:%M} IST ({tries} tries)", file=sys.stderr)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    with open("state.json", encoding="utf-8") as f:
        found = due(json.load(f).get("calendar", []), time.time())
    if found:
        discord = Discord(os.environ["DISCORD_BOT_TOKEN"])
        discord.channels()  # looked up now, so the post itself is one request
        watch(*found, get, discord.post)


if __name__ == "__main__":
    main()
