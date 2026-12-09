"""The Fed's rate decision, read straight from federalreserve.gov the moment it is published, and posted in
red-folder. pi/run.sh starts this every minute; it does nothing unless the calendar's "FOMC Statement" is
about to come out. FinancialJuice is read only every 2 minutes, and its headline can come in after that."""
import html
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

import config
from feed import BROWSER_UA, IST, Discord

# Seconds: how often the page is asked for, from how long before the scheduled time, until how long after it.
# The Fed's site keeps its "not found" page in its cache for about 2 seconds, so asking faster gains nothing.
EVERY, BEFORE, AFTER = 2, 20, 300
NY = ZoneInfo("America/New_York")


def due(events, now):
    """The FOMC statement to watch for: one whose window opens within 90 seconds (one cron minute) or is open."""
    for e in events:
        if e["title"] == "FOMC Statement" and e["ts"] - BEFORE - 90 <= now < e["ts"] + AFTER:
            return e
    return None


def decision(page):
    """The decision with its vote, then any dissent, as lines; [] while the page is not the statement."""
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style)\b.*?</\1>", "", page))).split())
    act = re.search(r"The Committee decided to [^.]*?\bpercent\b", text)  # "...at 3-3/4 to 4 percent"
    if not act:
        return []
    vote = re.search(r"by an? (\d+)\W+(\d+) vote", text)
    against = re.search(r"Voting against .{0,300}?(?:meeting|\bpercent)\.", text)  # names have dots: "Lisa D. Cook"
    return [f"{act.group(0)}." + (f" Vote {vote[1]}-{vote[2]}." if vote else "")] + ([against.group(0)] if against else [])


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": BROWSER_UA}), timeout=5) as r:
        return r.read().decode("utf-8", "replace")


def watch(e, get, post, clock=time.time, sleep=time.sleep):
    url = config.FOMC_STATEMENT.format(datetime.fromtimestamp(e["ts"], NY))
    sleep(max(0, e["ts"] - BEFORE - clock()))
    tries = 0
    while clock() < e["ts"] + AFTER:
        tries += 1
        try:
            lines = decision(get(url))
        except Exception:  # "not found" until it is published; a timeout or dropped line is just one more try
            lines = []
        if lines:
            seen = clock()
            at = f"{datetime.fromtimestamp(seen, IST):%H:%M:%S} IST, {seen - e['ts']:.0f} s after the scheduled time"
            post("red-folder", {"content": "\n".join([f"🇺🇸 **Fed decision**, read on federalreserve.gov at {at}",
                                                      *lines, f"<{url}>"])})
            print(f"watch: Fed statement seen at {at} ({tries} tries)")  # in the log, to compare with FinancialJuice
            # stay until the window closes: the next minute's start then finds this one still running and stops
            sleep(max(0, e["ts"] + AFTER - clock()))
            return
        sleep(EVERY)
    print(f"watch: no Fed statement at {url} by {AFTER // 60} min after the scheduled time ({tries} tries)", file=sys.stderr)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    with open("state.json", encoding="utf-8") as f:
        e = due(json.load(f).get("calendar", []), time.time())
    if e:
        discord = Discord(os.environ["DISCORD_BOT_TOKEN"])
        discord.channels()  # looked up now, so the post itself is one request
        watch(e, get, discord.post)


if __name__ == "__main__":
    main()
