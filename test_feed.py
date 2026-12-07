import json
from email.utils import formatdate
from datetime import datetime, timedelta, timezone

import config
import feed

# the alert rule in config.py is the user's to tune, so check it once here ...
rule = config.should_alert
assert rule({"impact": "High", "country": "NZD", "title": "Official Cash Rate"})
assert rule({"impact": "Medium", "country": "USD", "title": "ISM Services PMI"})
assert not rule({"impact": "Medium", "country": "USD", "title": "FOMC Member Waller Speaks"})
assert not rule({"impact": "Medium", "country": "EUR", "title": "German ZEW Economic Sentiment"})
assert not rule({"impact": "Low", "country": "USD", "title": "Wholesale Inventories m/m"})
# ... and pin a fixed rule for the rest, so tuning config.py never breaks the feed's own tests
config.should_alert = lambda e: e["impact"] == "High"

IST = feed.IST
NOW = int(datetime(2026, 12, 7, 3, 0, tzinfo=IST).timestamp())  # Monday 03:00 IST, before the 06:00 briefing
SEVEN = int(datetime(2026, 12, 7, 7, 0, tzinfo=IST).timestamp())  # Monday 07:00 IST


def cal_event(title, country, impact, ts):
    date = datetime.fromtimestamp(ts, timezone(timedelta(hours=-5))).isoformat()
    return {"title": title, "country": country, "date": date, "impact": impact, "forecast": "1%", "previous": "2%"}


def rss(items):
    body = "".join(f"<item><title>FinancialJuice: {t}</title><link>https://x/{i}</link>"
                   f"<pubDate>{formatdate(1_800_000_000 + i)}</pubDate><guid>{i}</guid></item>" for i, t in items)
    return f"<rss><channel>{body}</channel></rss>".encode()


def make_get(calendar, fj_items):
    def get(url):
        if url == config.CALENDAR_URL:
            return json.dumps(calendar).encode()
        return rss(fj_items) if url == config.FEEDS["financialjuice"] else b"<rss><channel></channel></rss>"
    return get


def run(state, now, calendar=(), fj=()):
    sent = []
    feed.run(state, now, make_get(list(calendar), list(fj)), lambda ch, body: sent.append((ch, body)))
    return sent


# keyword routing
assert feed.channels_for("financialjuice", "Gold hits record high") == ["all-headlines", "gold"]
assert "gold" not in feed.channels_for("financialjuice", "Goldman Sachs upgrades Apple")
assert feed.channels_for("financialjuice", "Goldman Sachs upgrades Apple") == ["all-headlines"]
assert "central-banks" in feed.channels_for("financialjuice", "Fed's Powell says rates on hold")
assert "central-banks" not in feed.channels_for("financialjuice", "FedEx shares jump")
assert feed.channels_for("investinglive", "anything") == ["analysis"]
assert feed.channels_for("fed", "anything") == ["central-banks"]

# calendar currency filter
raw = [cal_event("A", "USD", "High", NOW), cal_event("B", "CNY", "High", NOW), cal_event("C", "All", "Low", NOW)]
assert [e["title"] for e in feed.filter_calendar(raw)] == ["A", "C"]
assert feed.filter_calendar(raw)[0]["ts"] == NOW

# 35 minute window and alert-once
cal = [cal_event("In10", "USD", "High", NOW + 600), cal_event("In40", "USD", "High", NOW + 2400),
       cal_event("Past", "USD", "High", NOW - 300), cal_event("Med", "USD", "Medium", NOW + 600)]
state = {"seen": ["old"]}
sent = run(state, NOW, cal)
alerts = [b for ch, b in sent if ch == "red-folder"]
assert len(alerts) == 1 and "In10" in alerts[0]["embeds"][0]["title"], sent
assert f"<t:{NOW + 600}:R>" in alerts[0]["embeds"][0]["description"]
assert not [1 for ch, _ in run(state, NOW + 60, cal) if ch == "red-folder"]  # alert only once
later = [b["embeds"][0]["title"] for ch, b in run(state, NOW + 600, cal) if ch == "red-folder"]
assert len(later) == 1 and later[0].endswith("In40")  # enters the window ten minutes on

# briefing once a day, weekly once on Monday, nothing before 06:00 IST
assert not [1 for ch, _ in run({"seen": ["old"]}, NOW, cal) if ch == "calendar"]
state = {"seen": ["old"]}
sent = run(state, SEVEN, cal)
assert [ch for ch, _ in sent].count("calendar") == 2
assert not [1 for ch, _ in run(state, SEVEN + 300, cal) if ch == "calendar"]

# dedupe + first run
fj = [(1, "Gold rallies"), (2, "Dollar slips")]
state = {}
sent = run(state, NOW, [], fj)
assert sent == [("calendar", {"content": "Feed online."})], sent
assert set(state["seen"]) == {"1", "2"}
assert run(state, NOW + 300, [], fj) == []  # nothing new after first run
sent = run(state, NOW + 600, [], fj + [(3, "Goldman buys Gold")])
assert sorted(ch for ch, _ in sent) == ["all-headlines", "gold"]
assert all(b["flags"] == 4 for _, b in sent)
assert run(state, NOW + 900, [], fj + [(3, "Goldman buys Gold")]) == []  # not repeated

# more than 30 new items: newest 30 kept
many = [(i, f"Item {i}") for i in range(100, 140)]
sent = run({"seen": ["old"]}, NOW, [], many)
assert sent[0][1]["content"].count("•") == 30 and "Item 139" in sent[0][1]["content"] and "Item 109" not in sent[0][1]["content"]

# message splitting
lines = [f"• line {i} " + "x" * 90 for i in range(200)]
msgs = feed.split_messages(lines)
assert len(msgs) > 1 and all(len(m) < 1900 for m in msgs)
assert "\n".join(msgs).split("\n") == lines

# upcoming: shape, order, only future alert-worthy events
cal = [cal_event("Later", "EUR", "High", NOW + 7200), cal_event("Soon", "USD", "High", NOW + 600),
       cal_event("Gone", "USD", "High", NOW - 60), cal_event("Meh", "USD", "Low", NOW + 60)]
state = {"seen": ["old"]}
run(state, NOW, cal)
up = state["upcoming"]
assert [e["title"] for e in up] == ["Soon", "Later"]
assert set(up[0]) == {"title", "country", "impact", "forecast", "previous", "ts"}
assert state["updated"] == NOW and state["calendar_fetched"] == NOW

print("all tests passed")
