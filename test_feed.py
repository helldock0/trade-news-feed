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
# the notes table is theirs too: only check that specific entries win over general ones
note = feed.note_for
assert note("Non-Farm Employment Change") != note("ADP Non-Farm Employment Change")
assert note("Unemployment Claims") != note("Unemployment Rate") != note("Employment Change")
assert note("Monetary Policy Meeting Minutes") == note("FOMC Meeting Minutes") != note("Monetary Policy Statement")
assert all(note(t) for t in ("Core CPI m/m", "Federal Funds Rate", "Official Cash Rate", "Fed Chair Powell Speaks"))
assert note("Bank Holiday") == ""
# ... and pin fixed rules for the rest, so tuning config.py never breaks the feed's own tests
config.should_alert = lambda e: e["impact"] == "High"
config.surprise = lambda actual, forecast: "above" if actual > forecast else "below" if actual < forecast else "in line"

IST = feed.IST
NOW = int(datetime(2026, 12, 7, 3, 0, tzinfo=IST).timestamp())  # Monday 03:00 IST, before the 06:00 briefing
SEVEN = int(datetime(2026, 12, 7, 7, 0, tzinfo=IST).timestamp())  # Monday 07:00 IST


def cal_event(title, country, impact, ts):
    date = datetime.fromtimestamp(ts, timezone(timedelta(hours=-5))).isoformat()
    return {"title": title, "country": country, "date": date, "impact": impact, "forecast": "1%", "previous": "2%"}


def rss(items):
    body = "".join(f"<item><title>FinancialJuice: {t}</title><link>https://x/{i}</link>"
                   f"<pubDate>{formatdate(ts[0] if ts else 1_800_000_000 + i, usegmt=True)}</pubDate><guid>{i}</guid></item>"
                   for i, t, *ts in items)
    return f"<rss><channel>{body}</channel></rss>".encode()


def make_get(calendar, fj_items):
    def get(url):
        if url == config.CALENDAR_URL:
            return json.dumps(calendar).encode()
        return rss(fj_items) if url == config.FEEDS["financialjuice"] else b"<rss><channel></channel></rss>"
    return get


def run(state, now, calendar=(), fj=(), ask=None):
    sent = []
    feed.run(state, now, make_get(list(calendar), list(fj)), lambda ch, body: sent.append((ch, body)), ask)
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

# the alert carries the plain-language note
embed = feed.alert_embed({"title": "Core CPI m/m", "country": "USD", "ts": NOW, "forecast": "", "previous": ""})
assert embed["description"] == f"<t:{NOW}:t> · <t:{NOW}:R>\n{feed.note_for('Core CPI m/m')}"

# surprise label: only when both numbers are there and in the same unit
label = feed.result_note
CPI = "US CPI YoY Actual 3.2% (Forecast 3.1%, Previous 3.0%)"
assert label(CPI) == "above"
assert label("US Jobless Claims Actual 220K (Forecast 225K, Previous 219K)") == "below"
assert label("UK GDP MoM Actual -0.1% (Forecast -0.1%, Previous 0.2%)") == "in line"
assert label("US 3-Month Bill High Yield Actual 4.255% (Forecast -, Previous 4.220%)") == ""
assert label("US New Home Sales Actual 1.02M (Forecast 980K, Previous 950K)") == ""
assert label("Gold hits record high") == ""

# results: a data headline within ten minutes after a red-folder event also lands in red-folder
cal = [cal_event("CPI y/y", "USD", "High", NOW)]
fj = [(1, CPI, NOW + 20), (2, CPI, NOW + 3600), (3, "Dollar jumps after CPI", NOW + 30)]
week = {"seen": ["old"]}
sent = run(week, NOW + 300, cal, fj)
red = [b["content"] for ch, b in sent if ch == "red-folder"]
assert len(red) == 1 and red[0].count("•") == 1 and "x/1>" in red[0] and red[0].endswith("**above**"), sent
assert list(week["results"]) == ["1"]  # remembered for Saturday
assert not [1 for ch, _ in run({"seen": ["old"]}, NOW + 300, [], fj) if ch == "red-folder"]  # no event, no result

# Saturday review: the week's results once, in calendar, then the list starts over
SAT = int(datetime(2026, 12, 12, 7, 0, tzinfo=IST).timestamp())
posts = [b.get("content", "") for ch, b in run(week, SAT) if ch == "calendar"]
review = [p for p in posts if "Week in review" in p]
assert len(review) == 1 and "**Monday 07 Dec**" in review[0] and review[0].endswith(f"• {CPI} **above**"), posts
assert week["results"] == {} and week["reviewed"] == "2026-W50"
assert not [1 for _, b in run(week, SAT + 300) if "Week in review" in b.get("content", "")]
assert feed.review_lines([])[-1] == "No results were captured this week."

# final call: one message about five minutes before, only for events announced in an earlier run
cal = [cal_event("Soon", "USD", "High", NOW + 2000), cal_event("Twin", "USD", "High", NOW + 2000)]
state = {"seen": ["old"]}
assert len([1 for ch, b in run(state, NOW, cal) if ch == "red-folder" and "embeds" in b]) == 2  # 33 minutes before
assert not [1 for ch, _ in run(state, NOW + 1500, cal) if ch == "red-folder"]  # 8 minutes before: too early
calls = [b for ch, b in run(state, NOW + 1700, cal) if ch == "red-folder"]  # 5 minutes before
assert len(calls) == 1 and calls[0]["content"].count(f"<t:{NOW + 2000}:R>") == 2 and "Twin" in calls[0]["content"], calls
assert not [1 for ch, _ in run(state, NOW + 1760, cal) if ch == "red-folder"]  # only once
late = [b for ch, b in run({"seen": ["old"]}, NOW + 1700, cal) if ch == "red-folder"]
assert len(late) == 2 and all("embeds" in b for b in late), late  # first seen this late: the announcement is enough

# a source that keeps failing is reported once, on the sixth run in a row; the count starts over when it works
def broken(url):
    if url == config.FEEDS["financialjuice"]:
        raise OSError("HTTP Error 403: Forbidden")
    return make_get([], [])(url)


state, sent = {"seen": ["old"]}, []
for i in range(8):
    feed.run(state, NOW + i * 300, broken, lambda ch, body: sent.append((ch, body)))
assert len(sent) == 1 and sent[0][0] == "calendar" and "financialjuice" in sent[0][1]["content"], sent
run(state, NOW + 2700)
assert "financialjuice" not in state["fails"]

# AI notes: written last, one per job, signed with the model; a first run with AI proves it works
asked = []


def fake_ask(question):
    asked.append(question)
    return "It means X.", "test/model"


notes = lambda sent: [(ch, b["content"]) for ch, b in sent if b.get("content", "").startswith("🤖")]
cal = [cal_event("CPI y/y", "USD", "High", NOW)]
state = {"seen": ["old"]}
sent = run(state, NOW + 300, cal, [(1, CPI, NOW + 20), (2, "Dollar jumps after CPI", NOW + 30)], fake_ask)
assert notes(sent) == notes(sent[-2:]) and [ch for ch, _ in notes(sent)] == ["calendar", "red-folder"], sent
assert notes(sent)[0][1] == "🤖 **AI notes online**\nIt means X.\n-# AI note by test/model"
assert notes(sent)[1][1].startswith("🤖 **What it means**\nIt means X.")
assert "USD CPI y/y (forecast 1%, previous 2%)" in asked[1] and f"- {CPI} above" in asked[1], asked[1]
assert not notes(run(state, NOW + 600, cal, [], fake_ask))  # no result, no note; the online check is not repeated
assert state["recent"] == [[NOW + 20, CPI], [NOW + 30, "Dollar jumps after CPI"]]
silent = notes(run({"seen": ["old"]}, NOW + 300, cal, [(1, CPI, NOW + 20)], lambda q: ("", "")))
assert len(silent) == 1 and "no model answered" in silent[0][1], silent  # a note that fails is dropped, the check says so
assert not notes(run({"seen": ["old"]}, NOW + 300, cal, [(1, CPI, NOW + 20)]))  # no key, no AI notes

# morning brief: the last twelve hours of headlines and today's events go into the question
del asked[:]
cal = [cal_event("Retail Sales m/m", "USD", "High", SEVEN + 3600)]
brief = notes(run(state, SEVEN, cal, [], fake_ask))
assert [(ch, text.split("\n")[0]) for ch, text in brief] == [("calendar", "🤖 **Overnight brief**")], brief
assert "- Dollar jumps after CPI" in asked[0] and "- 08:00 USD Retail Sales m/m (High impact)" in asked[0], asked[0]

# Saturday: a few lines on the week when there were results; headlines older than a day are dropped
del asked[:]
week_notes = notes(run(state, SAT, [], [], fake_ask))
assert [text.split("\n")[0] for _, text in week_notes] == ["🤖 **Overnight brief**", "🤖 **The week in short**"], week_notes
assert f"• {CPI} **above**" in asked[1] and state["recent"] == [] and "- none" in asked[0]

# the AI call: the first model that answers wins, a failing one is skipped
calls = []


class FakeReply:
    def __init__(self, body):
        self.read = lambda: json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_urlopen(req, timeout=None):
    body = json.loads(req.data)
    calls.append(body["model"])
    assert req.get_header("Authorization") == "Bearer k" and body["messages"][0]["content"] == config.AI_STYLE
    if body["model"] == "a:free":
        raise OSError("HTTP Error 429: Too Many Requests")
    return FakeReply({"choices": [{"message": {"content": " fine " if body["model"] == "b" else None}}]})


feed.urllib.request.urlopen, config.AI_MODELS = fake_urlopen, ["a:free", "b"]
assert feed.make_ask("k")("why?") == ("fine", "b") and calls == ["a:free", "b"]
config.AI_MODELS = ["a:free", "c"]
assert feed.make_ask("k")("why?") == ("", "")  # one fails, one answers with nothing

print("all tests passed")
