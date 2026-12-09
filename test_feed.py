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
config.MUST_READ = ""  # their rule as well: off here, and set where the picker is tested
config.TV, config.TV_RULE = {}, ""  # the same for the TV wall's channels and rule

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


def make_get(calendar, fj_items, extra=None):
    def get(url):
        for start, body in (extra or {}).items():
            if url.startswith(start):
                return body
        if url == config.CALENDAR_URL:
            return json.dumps(calendar).encode()
        return rss(fj_items) if url == config.FEEDS["financialjuice"] else b"<rss><channel></channel></rss>"
    return get


def run(state, now, calendar=(), fj=(), ask=None, extra=None):
    sent = []
    feed.run(state, now, make_get(list(calendar), list(fj), extra), lambda ch, body: sent.append((ch, body)), ask)
    return sent


def old():
    """The state of a feed that has run before: something seen, every feed read at least once."""
    return {"seen": ["old"], "known": list(config.FEEDS)}


# keyword routing
assert feed.channels_for("financialjuice", "Gold hits record high") == ["all-headlines", "gold"]
assert "gold" not in feed.channels_for("financialjuice", "Goldman Sachs upgrades Apple")
assert feed.channels_for("financialjuice", "Goldman Sachs upgrades Apple") == ["all-headlines"]
assert feed.channels_for("financialjuice", "FedEx shares jump") == ["all-headlines"]
assert feed.channels_for("investinglive", "anything") == ["analysis"]
assert feed.channels_for("investinglive", "FX option expiries for 8 December 10am New York cut") == ["fx-options"]
assert feed.channels_for("fed", "anything") == ["fed"]
# the Fed has its own channel; rate talk goes to central-banks only when no bank is named
assert feed.channels_for("financialjuice", "Fed's Powell says rates on hold") == ["all-headlines", "fed"]
assert feed.channels_for("financialjuice", "Fed's Waller: A rate cut is likely") == ["all-headlines", "fed"]
assert feed.channels_for("financialjuice", "ECB's Boone: Price stability will be my top priority.") == ["all-headlines", "central-banks"]
assert feed.channels_for("financialjuice", "Markets price a rate cut in March") == ["all-headlines", "central-banks"]
# routine headlines get their own channel and skip the topic channels (real headlines of 2026-12-07)
assert feed.channels_for("financialjuice", "Tuesday FX Options Expiries") == ["all-headlines", "fx-options"]
assert feed.channels_for("financialjuice", "US Treasury Latest Biweekly Purchases") == ["all-headlines", "bond-auctions"]
assert feed.channels_for("financialjuice", "US 10-Year Note Auction High Yield Actual 4.175%") == ["all-headlines", "bond-auctions"]
assert feed.channels_for("financialjuice", "US 3-Year Note High Yield Actual 4.819% (Forecast -, Previous 4.627%)") == ["all-headlines", "bond-auctions"]
assert feed.channels_for("financialjuice", "Fed bids for 3-Month bills total $7.3 bln") == ["all-headlines", "bond-auctions"]
# closing prices are routine too; other oil news goes to energy, not indices; stock futures still go to indices
assert feed.channels_for("financialjuice", "NYMEX WTI crude Jan. futures settle at $81.59 a barrel") == ["all-headlines", "settlements"]
assert feed.channels_for("financialjuice", "NYMEX Nat Gas Jan. futures settle at $3.4770/MMBtu") == ["all-headlines", "settlements"]
assert feed.channels_for("financialjuice", "OPEC's November crude production slipped on Saudi setback - Survey.") == ["all-headlines", "energy"]
assert feed.channels_for("financialjuice", "US stock index futures slip") == ["all-headlines", "indices"]
assert feed.channels_for("financialjuice", "UKMTO: LNG tanker struck by an unknown projectile while transiting the Strait of Hormuz") \
    == ["all-headlines", "energy", "geopolitics"]
assert feed.channels_for("financialjuice", "JD Vance on Iran: Not in stage of major combat operations") == ["all-headlines", "geopolitics"]
assert "geopolitics" not in feed.channels_for("financialjuice", "Fed's Warsh warns on inflation")  # "war" is a whole word
assert feed.channels_for("financialjuice", "House GOP leaders prepare to advance bare-bones funding bill - Politico") == ["all-headlines", "us-politics"]
assert feed.channels_for("financialjuice", "Trump: If Democrats force shutdown, troops will be removed - Truth Social") \
    == ["all-headlines", "geopolitics", "us-politics"]
# sorted by shape, not by words: a share tag goes to stocks, a released number to econ-data
assert feed.channels_for("financialjuice", "Nvidia taps Russell Reynolds to find chief compliance officer. $NVDA") == ["all-headlines", "stocks"]
assert "stocks" not in feed.channels_for("financialjuice", "Treasury WI 3y yield 4.827% before $58 billion auction")
assert feed.channels_for("financialjuice", "US Consumer Credit Actual 6.154B (Forecast 13.1B, Previous 27.84B)") == ["all-headlines", "econ-data"]
assert feed.channels_for("financialjuice", "US CPI YoY Actual 3.2% (Forecast 3.1%, Previous 3.0%)") == ["all-headlines", "forex", "econ-data"]

# only the channels in config.PING make phones ring: every other post goes out as a silent message
config.PING = ["red-folder"]
assert feed.with_ping_rule("red-folder", {"content": "x"}) == {"content": "x"}
assert feed.with_ping_rule("forex", {"content": "x", "flags": 4}) == {"content": "x", "flags": 4 | 4096}
assert feed.with_ping_rule("calendar", {"embeds": []}) == {"embeds": [], "flags": 4096}

# calendar currency filter
raw = [cal_event("A", "USD", "High", NOW), cal_event("B", "CNY", "High", NOW), cal_event("C", "All", "Low", NOW)]
assert [e["title"] for e in feed.filter_calendar(raw)] == ["A", "C"]
assert feed.filter_calendar(raw)[0]["ts"] == NOW

# 35 minute window and alert-once
cal = [cal_event("In10", "USD", "High", NOW + 600), cal_event("In40", "USD", "High", NOW + 2400),
       cal_event("Past", "USD", "High", NOW - 300), cal_event("Med", "USD", "Medium", NOW + 600)]
state = old()
sent = run(state, NOW, cal)
alerts = [b for ch, b in sent if ch == "red-folder"]
assert len(alerts) == 1 and "In10" in alerts[0]["embeds"][0]["title"], sent
assert f"<t:{NOW + 600}:R>" in alerts[0]["embeds"][0]["description"]
assert not [1 for ch, _ in run(state, NOW + 60, cal) if ch == "red-folder"]  # alert only once
later = [b["embeds"][0]["title"] for ch, b in run(state, NOW + 600, cal) if ch == "red-folder"]
assert len(later) == 1 and later[0].endswith("In40")  # enters the window ten minutes on

# briefing once a day, weekly once on Monday, nothing before 06:00 IST
assert not [1 for ch, _ in run(old(), NOW, cal) if ch == "calendar"]
state = old()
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
sent = run(old(), NOW, [], many)
assert sent[0][1]["content"].count("•") == 30 and "Item 139" in sent[0][1]["content"] and "Item 109" not in sent[0][1]["content"]

# message splitting
lines = [f"• line {i} " + "x" * 90 for i in range(200)]
msgs = feed.split_messages(lines)
assert len(msgs) > 1 and all(len(m) < 1900 for m in msgs)
assert "\n".join(msgs).split("\n") == lines

# upcoming: shape, order, only future alert-worthy events
cal = [cal_event("Later", "EUR", "High", NOW + 7200), cal_event("Soon", "USD", "High", NOW + 600),
       cal_event("Gone", "USD", "High", NOW - 60), cal_event("Meh", "USD", "Low", NOW + 60)]
state = old()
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
week = old()
sent = run(week, NOW + 300, cal, fj)
red = [b["content"] for ch, b in sent if ch == "red-folder"]
assert len(red) == 1 and red[0].count("•") == 1 and "x/1>" in red[0] and red[0].endswith("**above**"), sent
assert list(week["results"]) == ["1"]  # remembered for Saturday
assert not [1 for ch, _ in run(old(), NOW + 300, [], fj) if ch == "red-folder"]  # no event, no result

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
state = old()
assert len([1 for ch, b in run(state, NOW, cal) if ch == "red-folder" and "embeds" in b]) == 2  # 33 minutes before
assert not [1 for ch, _ in run(state, NOW + 1640, cal) if ch == "red-folder"]  # 6 minutes before: too early
calls = [b for ch, b in run(state, NOW + 1700, cal) if ch == "red-folder"]  # 5 minutes before
assert len(calls) == 1 and calls[0]["content"].count(f"<t:{NOW + 2000}:R>") == 2 and "Twin" in calls[0]["content"], calls
assert not [1 for ch, _ in run(state, NOW + 1760, cal) if ch == "red-folder"]  # only once
late = [b for ch, b in run(old(), NOW + 1700, cal) if ch == "red-folder"]
assert len(late) == 2 and all("embeds" in b for b in late), late  # first seen this late: the announcement is enough

# a source that keeps failing is reported once, on the sixth run in a row; the count starts over when it works
def broken(url):
    if url == config.FEEDS["financialjuice"]:
        raise OSError("HTTP Error 403: Forbidden")
    return make_get([], [])(url)


state, sent = old(), []
for i in range(8):
    feed.run(state, NOW + i * 300, broken, lambda ch, body: sent.append((ch, body)))
assert len(sent) == 1 and sent[0][0] == "calendar" and "financialjuice" in sent[0][1]["content"], sent
run(state, NOW + 2700)
assert "financialjuice" not in state["fails"]

# AI notes: written last, one per job, signed with the model; a first run with AI proves it works
asked = []


def fake_ask(question, quick=False):
    asked.append(question)
    return "It means X.", "test/model"


notes = lambda sent: [(ch, b["content"]) for ch, b in sent if b.get("content", "").startswith("🤖")]
cal = [cal_event("CPI y/y", "USD", "High", NOW)]
state = old()
sent = run(state, NOW + 300, cal, [(1, CPI, NOW + 20), (2, "Dollar jumps after CPI", NOW + 30)], fake_ask)
# (the CPI line is in econ-data too, but a red-folder result gets its note in red-folder only)
assert notes(sent) == notes(sent[-2:]) and [ch for ch, _ in notes(sent)] == ["calendar", "red-folder"], sent
assert notes(sent)[0][1] == "🤖 **AI notes online**\nIt means X.\n-# AI note by test/model"
assert notes(sent)[1][1].startswith("🤖 **What it means**\nIt means X.")
assert "USD CPI y/y (forecast 1%, previous 2%)" in asked[1] and f"- {CPI} above" in asked[1], asked[1]
assert not notes(run(state, NOW + 600, cal, [], fake_ask))  # no result, no note; the online check is not repeated
assert state["recent"] == [[NOW + 20, CPI, "https://x/1", "financialjuice"],
                           [NOW + 30, "Dollar jumps after CPI", "https://x/2", "financialjuice"]]
silent = notes(run(old(), NOW + 300, cal, [(1, CPI, NOW + 20)], lambda q, quick=False: ("", "")))
assert len(silent) == 1 and "no model answered" in silent[0][1], silent  # a note that fails is dropped, the check says so
assert not notes(run(old(), NOW + 300, cal, [(1, CPI, NOW + 20)]))  # no key, no AI notes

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

# topic channels: one AI note per channel at most every half hour, covering what came in meanwhile
state = {**old(), "ai": config.AI_MODELS}
geo = notes(run(state, NOW, [], [(1, "Iran fires missiles", NOW - 30)], fake_ask))
assert [ch for ch, _ in geo] == ["geopolitics"] and "- Iran fires missiles" in asked[-1], geo
assert not notes(run(state, NOW + 600, [], [(2, "Israel answers", NOW + 590)], fake_ask))  # ten minutes on: it waits
geo = notes(run(state, NOW + 1800, [], [], fake_ask))  # half an hour on: the waiting headline gets its note
assert [ch for ch, _ in geo] == ["geopolitics"], geo
# ... with the channel's earlier headline as background, the story so far, and every note in the labelled layout
q = asked[-1]
assert q.index("background only") < q.index("- Iran fires missiles") < q.index("New headlines") < q.index("- Israel answers"), q
assert all(label in q for label in ("**What happened:**", "**Background:**", "**How big:**", "**Usually means:**", "**Watch next:**")), q
assert not notes(run(state, NOW + 3600, [], [], fake_ask))  # nothing new, no note

# option expiries: investingLive's post goes to fx-options and gets a note there explaining it; FinancialJuice's line does not
post_text = ("That being for USD/JPY at the 161.00 level, with the strike sitting just a little over 40 pips above the spot "
             "price. The expiries could help to keep a lid on any upside moves in the session ahead.")
il = (f"<rss><channel><item><title>FX option expiries for 7 December 10am New York cut</title><link>https://il/1</link>"
      f"<pubDate>{formatdate(NOW - 60, usegmt=True)}</pubDate><guid>il1</guid>"
      f"<description><![CDATA[<p>{post_text}</p><p>It isn&#x27;t enough alone.</p>]]></description></item></channel></rss>").encode()
assert feed.parse_rss(il)[0]["text"] == post_text + " It isn't enough alone."
state = {**old(), "ai": config.AI_MODELS}
sent = run(state, NOW, [], [(1, "Monday FX Options Expiries", NOW - 30)], fake_ask, {config.FEEDS["investinglive"]: il})
assert [ch for ch, _ in notes(sent)] == ["fx-options"] and notes(sent)[0][1].startswith("🤖 **How to read today's expiries**")
assert [ch for ch, b in sent if "https://il/1" in b.get("content", "")] == ["fx-options"], sent  # in fx-options, not analysis
assert post_text in asked[-1] and "**How to read it:**" in asked[-1] and "**Watch next:**" in asked[-1], asked[-1]
assert "Its table" not in asked[-1]  # the page had no picture: the note is written from the post's words alone
# the cut is 10am New York: 20:30 in India in winter, 19:30 in US summer time
assert "cut is at 20:30 India time" in feed.options_question("x", "", NOW)
assert "cut is at 19:30 India time" in feed.options_question("x", "", int(datetime(2026, 7, 6, 9, 0, tzinfo=IST).timestamp()))

# ... with the table's picture on the post's page, a vision model reads it first and the note gets every level
page = (b'<img src="https://il/cms/media/Processed/Categories/featured/FXO%20FX%20OPTION%20EXPIRIES-featured-1.jpg?width=768">'
        b'<img src="https://il/cms/media/images/FXO%20081226.jpg?width=1024&amp;format=webp" alt="FXO 081226.jpg">')
fetched = []


def pages(url):
    fetched.append(url)
    return {"https://il/1": page, "https://il/cms/media/images/FXO%20081226.jpg?width=1024&format=jpg": b"JPG"}[url]


def seeing(question, quick=False, image=None):
    asked.append((question, quick, image))
    return ("USD/JPY spot=160.57 | 161.00 (1.2bn)", "test/eyes") if image else ("It means X.", "test/model")


assert feed.expiry_table("https://il/1", pages, seeing) == "USD/JPY spot=160.57 | 161.00 (1.2bn)"
assert fetched[-1].endswith("FXO%20081226.jpg?width=1024&format=jpg") and asked[-1] == (config.VISION_ASK, True, "data:image/jpeg;base64,SlBH")
n = len(asked)
assert feed.expiry_table("https://il/1", lambda url: b"<p>no picture</p>", seeing) == ""  # no picture: no read


def down(url):
    raise OSError("HTTP Error 503")


assert feed.expiry_table("https://il/1", down, seeing) == "" and len(asked) == n  # page down: "", and nothing asked
state, sent, urls = {**old(), "ai": config.AI_MODELS}, [], []
get = make_get([], [(1, "Monday FX Options Expiries", NOW - 30)],
               {config.FEEDS["investinglive"]: il, "https://il/1": page, "https://il/cms/": b"JPG"})
feed.run(state, NOW, lambda url: urls.append(url) or get(url), lambda ch, body: sent.append((ch, body)), seeing)
assert [ch for ch, _ in notes(sent)] == ["fx-options"] and asked[-1][2] is None, asked[-1]
assert "https://il/1" in urls and "https://x/1" not in urls, urls  # FinancialJuice's page is never opened
assert "Its table of today's expiries" in asked[-1][0] and "USD/JPY spot=160.57 | 161.00 (1.2bn)" in asked[-1][0], asked[-1][0]
assert "**Near the price:**" in asked[-1][0] and "- USD/JPY 161.00 (1.2bn): 43 pips above" in asked[-1][0], asked[-1][0]
# the levels near the price are worked out here: 50 pips (0.0050, or 0.50 for yen pairs), as read on 2026-12-08
read = """EUR/USD spot=1.0869 | - 1.0780 (€647m), - 1.0800 (€1.7bn), - 1.0900 (€673m)
USD/JPY spot=160.57 | - 159.50 ($923m), - 160.00 ($849m), - 161.00 ($1.2bn), - 162.00 ($1.9bn)
GBP/USD spot=1.2991 | none
**USD/CAD** spot=1.4258 | -1.4200 ($550m)
AUD/USD spot=0.6573 | - 0.6605 (A$603m), - 0.6675 (A$1.1bn)
EUR/GBP spot=0.8365 | - 0.8360 (€514m)
NZD/USD spot=0.54.04 | - 0.5400 (NZ$1bn)"""
assert feed.near_levels(read) == ["- EUR/USD 1.0900 (€673m): 31 pips above", "- USD/JPY 161.00 ($1.2bn): 43 pips above",
                                  "- AUD/USD 0.6605 (A$603m): 32 pips above", "- EUR/GBP 0.8360 (€514m): 5 pips below"]
assert feed.near_levels("garbled") == [] and "within 50 pips of their spot price, already worked out:\nnone" in \
    feed.options_question("x", "GBP/USD spot=1.2991 | none", NOW)

# each channel's note is asked in its own way: speakers one by one, numbers explained
state = {**old(), "ai": config.AI_MODELS}
CREDIT = "US Consumer Credit Actual 6.154B (Forecast 13.1B, Previous 27.84B)"
both = notes(run(state, NOW, [], [(1, "Fed's Waller: Cuts can wait", NOW - 30), (2, CREDIT, NOW - 20)], fake_ask))
assert [ch for ch, _ in both] == ["fed", "econ-data"], both
assert "- Fed's Waller: Cuts can wait" in asked[-2] and "per speaker" in asked[-2] and CREDIT not in asked[-2]
assert f"- {CREDIT}" in asked[-1] and "what it measures" in asked[-1]

# a long note goes out as two messages, split between lines and never inside one
long_note = "\n".join(f"**Line {i}:** " + "x" * 80 for i in range(30))
state = {**old(), "ai": config.AI_MODELS}
sent = run(state, NOW, [], [(1, "Iran fires missiles", NOW - 30)], lambda q, quick=False: (long_note, "test/model"))
parts = [b["content"] for ch, b in sent if ch == "geopolitics" and "flags" not in b]
assert len(parts) == 2 and all(len(p) <= 1900 for p in parts), parts
assert "\n".join(parts) == f"🤖 **What it means**\n{long_note}\n-# AI note by test/model"

# market-open notes: London's 07:45 is 13:15 IST in winter and 12:15 in summer; weekdays, once, within the hour
at = lambda *when: int(datetime(*when, tzinfo=IST).timestamp())
LONDON = at(2026, 12, 7, 13, 15)
assert feed.briefs_due(LONDON - 60, {}) == [] and feed.briefs_due(LONDON, {}) == [("London open", "2026-12-07")]
assert feed.briefs_due(LONDON + 3540, {}) and not feed.briefs_due(LONDON + 3600, {})  # an hour late: not any more
assert feed.briefs_due(LONDON + 5 * 86400, {}) == []  # Saturday
assert feed.briefs_due(at(2026, 7, 6, 12, 15), {}) == [("London open", "2026-07-06")]
assert feed.briefs_due(at(2026, 12, 7, 19, 45), {}) == [("New York open", "2026-12-07")]
state = {**old(), "ai": config.AI_MODELS, "briefed": "2026-12-07", "weekly": "2026-W50"}
del asked[:]
opening = notes(run(state, LONDON, [cal_event("CPI y/y", "USD", "High", LONDON + 7200)], [(1, "Gold rallies", LONDON - 600)], fake_ask))
assert [(ch, text.split("\n")[0]) for ch, text in opening] == [(ch, "🤖 **London open**") for ch in config.BRIEF_CHANNELS], opening
assert "- Gold rallies" in asked[0] and "- 15:15 USD CPI y/y (High impact)" in asked[0] and "About gold only" in asked[1], asked[0]
assert not notes(run(state, LONDON + 60, [], [], fake_ask))  # once a day

# must-read: off without a rule (as everywhere above); with one, a pick at most every ten minutes from the new
# lines, routine ones left out; nothing is posted when the model finds none
config.MUST_READ, config.MUST_READ_EVERY = "Anything that moves gold.", 10
state = {**old(), "ai": config.AI_MODELS}
picks = notes(run(state, NOW, [], [(1, "Gold rallies", NOW - 30), (2, "Tuesday FX Options Expiries", NOW - 20)], fake_ask))
assert [(ch, text.split("\n")[0]) for ch, text in picks] == [("must-read", "🤖 **Must read**")], picks
assert "- Gold rallies" in asked[-1] and "Expiries" not in asked[-1] and "Anything that moves gold." in asked[-1]
assert "Your last picks" not in asked[-1] and state["picked"] == ["It means X."]
assert not notes(run(state, NOW + 300, [], [(3, "Gold slips", NOW + 290)], fake_ask))  # five minutes on: it waits
del asked[:]
assert not notes(run(state, NOW + 600, [], [], lambda q, quick=False: asked.append(q) or ("NONE.", "test/model")))
assert len(asked) == 1 and "- Gold slips" in asked[0]  # asked, and nothing met the rule
assert "already sent to the reader:\n- It means X." in asked[0] and state["picked"] == ["It means X."]  # it is told its last picks
# a pick quotes its headline; the quote becomes the link to the source, and of two titles that overlap the longer wins
assert feed.with_links('"Gold up" and "Gold up again".', {"Gold up": "https://a", "Gold up again": "https://b"}) \
    == '"[Gold up](<https://a>)" and "[Gold up again](<https://b>)".'
state = {**old(), "ai": config.AI_MODELS}
picks = notes(run(state, NOW, [], [(1, "Gold rallies", NOW - 30)], lambda q, quick=False: ('"Gold rallies": it matters.', "test/model")))
assert picks == [("must-read", '🤖 **Must read**\n"[Gold rallies](<https://x/1>)": it matters.\n-# AI note by test/model')], picks
assert state["picked"] == ['"Gold rallies": it matters.']  # remembered without the link
# a pick the model itself rates Small is dropped; the picker is asked without thinking, a note with it
two = "Tanker hit\n**What it means:** a.\n**How big:** Big. Gold.\n\nNvidia line\n**What it means:** b.\n**How big:** Small. Nothing new."
assert feed.big_enough(two) == "Tanker hit\n**What it means:** a.\n**How big:** Big. Gold."
assert feed.big_enough("Nvidia line\n**How big:** small") == "" and feed.big_enough("It means X.") == "It means X."
config.AI_QUICK, modes = ["must-read", "tv"], []


def modal(question, quick=False):
    modes.append(quick)
    return two, "test/model"


sent = notes(run({**old(), "ai": config.AI_MODELS}, NOW, [], [(1, "Iran fires missiles", NOW - 30)], modal))
assert modes == [False, True] and [ch for ch, _ in sent] == ["geopolitics", "must-read"], sent
assert "Nvidia line" in sent[0][1] and sent[1][1] == f"🤖 **Must read**\n{feed.big_enough(two)}\n-# AI note by test/model"
config.MUST_READ = ""

# the desk's TV wall: the feed reads what config.TV's channels stream live (each channel's Live tab) and the AI
# picks the wall's streams, at most every half hour and only once news has come in; the pick is kept in the
# state for the page, not posted; nothing live, or an answer that names no stream, changes nothing
def yt_page(*streams):
    """A channel's Live tab, cut down to what the feed reads (layout as served 2026-12-09): (video id, title, live?)."""
    badge = lambda live: {"thumbnailBadgeViewModel": {"badgeStyle": f"THUMBNAIL_OVERLAY_BADGE_STYLE_{'LIVE' if live else 'DEFAULT'}"}}
    items = [{"richItemRenderer": {"content": {"lockupViewModel": {
        "contentImage": {"thumbnailViewModel": {"overlays": [{"thumbnailBottomOverlayViewModel": {"badges": [badge(live)]}}]}},
        "metadata": {"lockupMetadataViewModel": {"title": {"content": title}}}, "contentId": vid}}}} for vid, title, live in streams]
    return f'<script nonce="x">var ytInitialData = {json.dumps({"contents": {"richGridRenderer": {"contents": items}}})};</script>'.encode()


assert feed.live_streams(yt_page(("b1", "Bloomberg Live", True), ("b0", "Yesterday's show", False))) == [("b1", "Bloomberg Live")]
streams = [("Bloomberg", "b1", "Bloomberg Live"), ("Reuters", "r1", "LIVE: Powell speaks"), ("Reuters", "r2", "LIVE: Beirut"),
           ("DW News", "d1", "DW Live"), ("DW News", "d2", "DW Business")]
wall = lambda *picks: [{"name": name, "id": vid, "title": title} for name, vid, title in picks]
# numbers it knows, first one on each line, once each; the wall fills up from the top of the list, four at most
assert feed.tv_order("2. Reuters: Powell\n- 3\n2\n9\nWhy: Fed chair\n speaks at 2", streams) \
    == (wall(streams[1], streams[2], streams[0], streams[3]), "Fed chair speaks at 2")
assert feed.tv_order("I cannot say.", streams) is None and feed.tv_order("0\n6", streams) is None and feed.tv_order("", []) is None
config.TV = {"Bloomberg": ["UCb", "markets"], "Reuters": ["UCr", "raw pictures"], "DW News": ["UCd", "Europe"]}
pages = {"https://www.youtube.com/channel/UCb/streams": yt_page(("b1", "Bloomberg Live", True)),
         "https://www.youtube.com/channel/UCr/streams": yt_page(("r1", "LIVE: Powell speaks", True), ("r0", "Old", False)),
         "https://www.youtube.com/channel/UCd/streams": b"<html>a page YouTube reshaped</html>"}  # DW sits out
state, tv_asks = {**old(), "ai": config.AI_MODELS}, []
tv_ask = lambda q, quick=False: tv_asks.append(q) or ("2\n1\nWhy: test", "test/model")
sent = run(state, NOW, [], [(1, "Dollar slips", NOW - 30)], tv_ask, pages)
assert [ch for ch, _ in sent] == ["all-headlines", "forex"] and len(tv_asks) == 1, sent
assert "- Dollar slips" in tv_asks[0] and "\n2. Reuters (raw pictures): LIVE: Powell speaks\n" in tv_asks[0]
assert "shows 2 of these" in tv_asks[0] and "DW" not in tv_asks[0] and "own rule" not in tv_asks[0]
assert (state["tv"]["order"], state["tv"]["why"]) == (wall(streams[1], streams[0]), "test")
run(state, NOW + 1800, [], [], tv_ask, pages)  # half an hour on, but nothing new: not asked
run(state, NOW + 1920, [], [(2, "Dollar jumps", NOW + 1910)], lambda q, quick=False: tv_asks.append(q) or ("No idea.", "test/model"), pages)
assert len(tv_asks) == 2 and state["tv"]["order"][0]["id"] == "r1" and state["tv"]["asked"] == NOW + 1920
config.TV_RULE = "Bloomberg first in New York hours."
run(state, NOW + 2040, [], [(3, "Dollar flat", NOW + 2030)], tv_ask, pages)  # two minutes on: it waits
assert len(tv_asks) == 2 and "own rule for the order:\nBloomberg first" in feed.tv_question(state["recent"], [], NOW, streams)
run(state, NOW + 3900, [], [(4, "Dollar dips", NOW + 3890)], tv_ask)  # no page read: nothing live, so nothing asked
assert len(tv_asks) == 2 and state["tv"]["order"][0]["id"] == "r1" and state["tv"]["asked"] == NOW + 3900
config.TV, config.TV_RULE = {}, ""

# RSS 1.0: namespaced items, ISO dates
rdf = (b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/" '
       b'xmlns:dc="http://purl.org/dc/elements/1.1/"><channel><items/></channel><item rdf:about="https://b/1">'
       b"<title> Rate held </title><link>https://b/1</link><dc:date>2026-12-07T10:00:00+11:00</dc:date></item></rdf:RDF>")
assert feed.parse_rss(rdf) == [{"id": "https://b/1", "title": "Rate held", "link": "https://b/1",
                                "ts": int(datetime(2026, 12, 6, 23, 0, tzinfo=timezone.utc).timestamp()), "text": ""}]

# a keyword-sorted feed other than FinancialJuice stays out of all-headlines, and falls back to analysis
assert feed.channels_for("fxstreet", "Gold price slips as Fed decision looms") == ["gold", "fed"]
assert feed.channels_for("fxstreet", "Week ahead: five things to watch") == ["analysis"]

# each feed is read no more often than config says; a feed added later starts silently, with its label
reads = []


def counting(url):
    reads.append(url)
    if url == config.FEEDS["ecb"]:
        return b"<rss><channel><item><title>Lane: Interview</title><link>https://e/1</link><guid>e1</guid></item></channel></rss>"
    return make_get([], [])(url)


state, sent = {"seen": ["old"], "known": [s for s in config.FEEDS if s != "ecb"]}, []
for minute in range(6):
    feed.run(state, NOW + minute * 60, counting, lambda ch, body: sent.append((ch, body)))
count = lambda name: reads.count(config.FEEDS[name])
assert (count("financialjuice"), count("investinglive"), count("ecb")) == (3, 2, 1), reads  # every 2, 5 and 30 minutes
assert sent == [] and "e1" in state["seen"] and "ecb" in state["known"]  # the backlog of a new feed is not posted
later = b"<rss><channel><item><title>Lagarde: Speech</title><link>https://e/2</link><guid>e2</guid></item></channel></rss>"
sent = run(state, NOW + 1800, extra={config.FEEDS["ecb"]: later})
assert sent == [("central-banks", {"content": "• [ECB: Lagarde: Speech](<https://e/2>)", "flags": 4})], sent

# feeds that refuse GitHub's servers are not asked from there
import os
del reads[:]
os.environ["GITHUB_ACTIONS"] = "true"
feed.run(old(), NOW, counting, lambda ch, body: None)
del os.environ["GITHUB_ACTIONS"]
assert config.FEEDS["ecb"] in reads and not {config.FEEDS[s] for s in config.HOME_ONLY} & set(reads), reads

# no result headline five minutes after a red-folder event: Myfxbook's calendar is asked, same minute and country
cell = lambda *values: "".join(f"&lt;td&gt; {v} &lt;/td&gt;" for v in values)
myfx = lambda ts: (f"<rss><channel><item><title>Australia RBA Interest Rate Decision</title><pubDate>{formatdate(ts, usegmt=True)}</pubDate>"
                   f"<description>&lt;table&gt;&lt;tr&gt;{cell('-5 min', '', '4.85%', '4.85%', '4.6%')}&lt;/tr&gt;&lt;/table&gt;</description></item>"
                   f"<item><title>Japan Something</title><pubDate>{formatdate(ts, usegmt=True)}</pubDate>"
                   f"<description>&lt;table&gt;&lt;tr&gt;{cell('', '', '1', '1', '2')}&lt;/tr&gt;&lt;/table&gt;</description></item>"
                   f"<item><title>Australia Not Out Yet</title><pubDate>{formatdate(ts, usegmt=True)}</pubDate>"
                   f"<description>&lt;table&gt;&lt;tr&gt;{cell('', '', '1', '1', '')}&lt;/tr&gt;&lt;/table&gt;</description></item></channel></rss>").encode()
assert feed.parse_results(myfx(NOW)) == [
    {"title": "Australia RBA Interest Rate Decision", "ts": NOW, "previous": "4.85%", "forecast": "4.85%", "actual": "4.6%"},
    {"title": "Japan Something", "ts": NOW, "previous": "1", "forecast": "1", "actual": "2"}]
cal = [cal_event("Cash Rate", "AUD", "High", NOW), cal_event("RBA Rate Statement", "AUD", "High", NOW)]
state = old()
assert not run(state, NOW + 240, cal, extra={config.RESULTS_URL: myfx(NOW)})  # four minutes after: still FinancialJuice's turn
sent = run(state, NOW + 360, cal, extra={config.RESULTS_URL: myfx(NOW)})
RBA = "Australia RBA Interest Rate Decision Actual 4.6% (Forecast 4.85%, Previous 4.85%)"
assert sent == [("red-folder", {"content": f"• {RBA} **below**"})], sent
assert [r["title"] for r in state["results"].values()] == [RBA]  # kept for Saturday, once for both events
assert not run(state, NOW + 420, cal, extra={config.RESULTS_URL: myfx(NOW)})  # not asked or posted again
state = old()
run(state, NOW + 120, cal, [(1, "RBA Cash Rate Actual 4.6% (Forecast 4.85%, Previous 4.85%)", NOW + 5)])
assert not [1 for ch, _ in run(state, NOW + 360, cal, extra={config.RESULTS_URL: myfx(NOW)}) if ch == "red-folder"]  # had one

# Saturday's review ends with the positioning of large speculators, newest report first
cot = lambda market, day, long, short: {"market_and_exchange_names": market, "report_date_as_yyyy_mm_dd": f"{day}T00:00:00.000",
                                        "noncomm_positions_long_all": str(long), "noncomm_positions_short_all": str(short)}
rows = [cot("EURO FX - CHICAGO MERCANTILE EXCHANGE", "2026-12-08", 237157, 332251), cot("GOLD - COMMODITY EXCHANGE INC.", "2026-12-08", 205002, 53764),
        cot("EURO FX - CHICAGO MERCANTILE EXCHANGE", "2026-12-01", 233159, 356063), cot("EURO FX/BRITISH POUND XRATE", "2026-12-08", 9, 1)]
assert feed.positioning_lines(rows)[2:] == ["• Euro: net short 95,094 contracts (a week earlier: net short 122,904)",
                                            "• Gold: net long 151,238 contracts"]
assert feed.positioning_lines([]) == [] and "Tue 08 Dec" in feed.positioning_lines(rows)[0]
posts = [b.get("content", "") for ch, b in run(old(), SAT, extra={feed.CFTC: json.dumps(rows).encode()}) if ch == "calendar"]
assert any(p.endswith("• Gold: net long 151,238 contracts") and "No results were captured" in p for p in posts), posts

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
    assert body["messages"][0]["content"] == config.AI_STYLE
    assert (req.full_url, req.get_header("Authorization"), body.get("slow")) in (
        ("https://one/chat", "Bearer k1", None), ("https://two/chat", "Bearer k2", False), ("https://two/chat", "Bearer k2", "no"))
    calls.append(body.get("slow"))
    if body["model"] == "a:free":
        raise OSError("HTTP Error 429: Too Many Requests")
    return FakeReply({"choices": [{"message": {"content": " fine " if body["model"] == "b" else None}}]})


feed.urllib.request.urlopen = fake_urlopen
config.AI_PROVIDERS = {"one": {"url": "https://one/chat"},
                       "two": {"url": "https://two/chat", "extra": {"slow": False}, "quick": {"slow": "no"}},
                       "three": {"url": "https://three/chat"}}
config.AI_MODELS = [["three", "never asked: no key"], ["one", "a:free"], ["two", "b"]]
assert feed.make_ask({"one": "k1", "two": "k2", "three": ""})("why?") == ("fine", "b") and calls == ["a:free", None, "b", False]
# asked quick, a provider sends its "quick" settings in place of "extra"; one that has none sends what it always does
assert feed.make_ask({"one": "k1", "two": "k2"})("why?", quick=True) == ("fine", "b") and calls[4:] == ["a:free", None, "b", "no"]
config.AI_MODELS = [["one", "a:free"], ["two", "c"]]
assert feed.make_ask({"one": "k1", "two": "k2"})("why?") == ("", "")  # one fails, one answers with nothing
assert feed.make_ask({"one": "", "two": None}) is None and feed.make_ask({}) is None  # no key, no AI notes


# a picture goes to config.VISION_MODELS only, with the question and no notes' style
def eyes(req, timeout=None):
    body = json.loads(req.data)
    calls.append(body["model"])
    assert body["messages"] == [{"role": "user", "content": [{"type": "text", "text": "read"},
                                                             {"type": "image_url", "image_url": {"url": "data:x"}}]}]
    return FakeReply({"choices": [{"message": {"content": "table"}}]})


feed.urllib.request.urlopen = eyes
config.VISION_MODELS = [["one", "v1"], ["two", "v2"]]
del calls[:]
assert feed.make_ask({"two": "k2"})("read", True, "data:x") == ("table", "v2") and calls == ["v2"]

print("all tests passed")
