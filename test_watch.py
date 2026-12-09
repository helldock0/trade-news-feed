from datetime import datetime

import config
import watch
from feed import IST

W = config.WATCH
# each bank's latest decision page from October/November 2026, cut down to the parts that matter
FED = """<html><script>var a = "The Committee decided to x percent";</script><body>
<p>The Federal Open Market Committee approved the following statement for release by a 10 &ndash; 2 vote:</p>
<p>... The Committee decided to maintain the target range for the federal funds rate at 3-3/4 to 4 percent, in
support of the Federal Reserve's dual mandate.</p>
<p>Voting against the monetary policy action were Lisa D. Cook and Beth M. Hammack, who preferred to raise the
target range for the federal funds rate by 1/4 percentage point at this meeting. For media inquiries ...</p>"""
assert watch.quote(FED, W["USD"]["quote"]) == [
    "The Committee decided to maintain the target range for the federal funds rate at 3-3/4 to 4 percent.",
    "Voting against the monetary policy action were Lisa D. Cook and Beth M. Hammack, who preferred to raise the "
    "target range for the federal funds rate by 1/4 percentage point at this meeting."]
# a cut, voted for by all: "percentage point" is not the end of the sentence
assert watch.quote("<p>The Committee decided to lower the target range for the federal funds rate by 1/4 percentage "
                   "point to 3-1/2 to 3-3/4 percent. In considering</p>", W["USD"]["quote"]) == [
    "The Committee decided to lower the target range for the federal funds rate by 1/4 percentage point to "
    "3-1/2 to 3-3/4 percent."]
ECB = """<title>Monetary policy decisions</title><p>29 October 2026</p><p>The Governing Council today decided to keep the
three key ECB interest rates unchanged. ...</p><p>The interest rates on the deposit facility, the main refinancing
operations and the marginal lending facility will remain unchanged at 2.50%, 2.65% and 2.90% respectively.</p>"""
assert watch.quote(ECB, W["EUR"]["quote"]) == [
    "The Governing Council today decided to keep the three key ECB interest rates unchanged.",
    "The interest rates on the deposit facility, the main refinancing operations and the marginal lending facility "
    "will remain unchanged at 2.50%, 2.65% and 2.90% respectively."]
BOE = """<title>Bank rate increased to 4% - November 2026 Monetary Policy Summary and Minutes</title><p>At its meeting
ending on 4 November 2026, the Monetary Policy Committee (MPC) voted by a majority of 8&ndash;1 to increase Bank Rate by
0.25 percentage points, to 4%. One member voted to increase Bank Rate by 0.5 percentage points, to 4.25%. The conflict</p>"""
assert watch.quote(BOE, W["GBP"]["quote"]) == [
    "Monetary Policy Committee (MPC) voted by a majority of 8–1 to increase Bank Rate by 0.25 percentage points, to 4%.",
    "One member voted to increase Bank Rate by 0.5 percentage points, to 4.25%."]
assert watch.quote("<p>the MPC voted unanimously to maintain Bank Rate at 4%.</p>", W["GBP"]["quote"]) == [
    "MPC voted unanimously to maintain Bank Rate at 4%."]
# before noon the page is there already, with nothing in it yet
assert watch.quote("<title>Monetary Policy Summary and minutes of the Monetary Policy Committee meeting - December 2026 "
                   "(to be published at 12pm)</title><p>Bank Rate</p>", W["GBP"]["quote"]) == []
SNB = """<p>Monetary policy assessment of 24 September 2026</p><h1>Swiss National Bank leaves SNB policy rate unchanged
at 0%</h1><p>The Swiss National Bank is leaving the SNB policy rate unchanged at 0%.</p>"""
assert watch.quote(SNB, W["CHF"]["quote"]) == ["Swiss National Bank leaves SNB policy rate unchanged at 0%."]
assert watch.quote("<p>Swiss National Bank lowers SNB policy rate to -0.25%</p>", W["CHF"]["quote"]) == [
    "Swiss National Bank lowers SNB policy rate to -0.25%."]
# the Bank of Japan's PDF as pdftotext gives it: a hold with one against, then a hike (its title says so)
BOJ = """October 30, 2026\nBank of Japan\nStatement on Monetary Policy\n1. Guideline for money market operations (an 8-1
majority vote) [Note]\nAt the Monetary Policy Meeting (MPM) held today, the Policy Board of the Bank of Japan decided to set
the following guideline for money market operations for the intermeeting period:\nThe Bank will encourage the
uncollateralized overnight call rate to remain at around 1.25\npercent.\n2. Change in the pace of sales of ETFs ...
[Note] Voting for the action: UEDA Kazuo, HIMINO Ryozo, and SATO Ayano. Voting against the action: TAKATA Hajime.
Takata Hajime considered that ... remain at around 1.5 percent."""
assert watch.quote(BOJ, W["JPY"]["quote"]) == [
    "The Bank will encourage the uncollateralized overnight call rate to remain at around 1.25 percent.",
    "Voting against the action: TAKATA Hajime."]
assert watch.quote("""Bank of Japan\nChange in the Guideline for Money Market Operations\n1. At the Monetary Policy Meeting
held today, the Policy Board decided, by a 7-2 majority vote, to set the following guideline ...: [Note]\nThe Bank will
encourage the uncollateralized overnight call rate to remain at around 1.25 percent.1\n2. In accordance with the change in
the guideline ... Voting against the action: ASADA Toichiro and SATO Ayano. Asada Toichiro dissented""", W["JPY"]["quote"]) == [
    "The Bank will encourage the uncollateralized overnight call rate to remain at around 1.25 percent.",
    "Change in the Guideline for Money Market Operations.", "Voting against the action: ASADA Toichiro and SATO Ayano."]
assert all(watch.quote("<h1>Page not found</h1>", bank["quote"]) == [] for bank in W.values())

# Thursday 10 Dec 00:30 IST is Wednesday 9 Dec 14:00 in New York: the page is dated the 9th
TS = int(datetime(2026, 12, 10, 0, 30, tzinfo=IST).timestamp())
EV = {"title": "FOMC Statement", "country": "USD", "ts": TS}
events = [{"title": "Federal Funds Rate", "country": "USD", "ts": TS}, {"title": "BOC Rate Statement", "country": "CAD", "ts": TS},
          {"title": "SNB Monetary Policy Assessment", "country": "CHF", "ts": TS}, EV]
assert watch.due(events, TS - 111) is None and watch.due(events, TS - 110) == ("USD", EV)
assert watch.due(events, TS + 299) == ("USD", EV) and watch.due(events, TS + 300) is None


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


# not found twice, then published: posted once, then it waits out the window so the next start finds it running
clock, asked, posts = Clock(TS - 80), [], []


def fetch(url):
    asked.append((clock(), url))
    if len(asked) < 3:
        raise OSError("HTTP Error 404: Not Found")
    return FED


watch.watch("USD", EV, fetch, lambda ch, body: posts.append((ch, body)), clock, clock.sleep)
URL = "https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm"
assert asked == [(TS - 20, URL), (TS - 18, URL), (TS - 16, URL)]
assert len(posts) == 1 and posts[0][0] == "red-folder"
assert posts[0][1]["content"].splitlines() == [
    "🇺🇸 **Fed decision**, read on federalreserve.gov at 00:29:44 IST, -16 s after the scheduled time",
    *watch.quote(FED, W["USD"]["quote"]), f"<{URL}>"]
assert clock() == TS + 300

# never published: gives up when the window closes, without posting
clock, posts = Clock(TS - 20), []
watch.watch("USD", EV, lambda url: "<h1>Page not found</h1>", lambda ch, body: posts.append(body), clock, clock.sleep)
assert posts == [] and clock() == TS + 300

# the ECB: its list first, then the page the list links to for that day (the earlier decision's link is passed over)
LIST = "https://www.ecb.europa.eu/press/govcdec/mopo/2026/html/index_include.en.html"
day = datetime(2026, 12, 17, 14, 15, tzinfo=watch.ZoneInfo("Europe/Berlin"))
old = '<a href="/press/pr/date/2026/html/ecb.mp261029~9a493adf17.en.html">Monetary policy decisions</a>'
new = '<a href="/press/pr/date/2026/html/ecb.mp261217~0123abcd45.en.html">Monetary policy decisions</a>'
pages = {LIST: old}
assert watch.read(W["EUR"], day, pages.get) == ([], LIST)
pages = {LIST: new + old, "https://www.ecb.europa.eu/press/pr/date/2026/html/ecb.mp261217~0123abcd45.en.html": ECB}
assert watch.read(W["EUR"], day, pages.get) == (
    watch.quote(ECB, W["EUR"]["quote"]), "https://www.ecb.europa.eu/press/pr/date/2026/html/ecb.mp261217~0123abcd45.en.html")
# the Bank of England's address has the month's name in small letters
boe = {"https://www.bankofengland.co.uk/monetary-policy-summary-and-minutes/2026/december-2026": BOE}
assert watch.read(W["GBP"], datetime(2026, 12, 17, 12, tzinfo=watch.ZoneInfo("Europe/London")), boe.get)[0]

# the Bank of Japan: the calendar's 11:30 Tokyo is only the earliest, so it is read until 15:00, and once out the
# calendar moves the time to the real one (12:11 here) without the window moving with it
TSJ = int(datetime(2026, 12, 18, 11, 30, tzinfo=watch.ZoneInfo("Asia/Tokyo")).timestamp())
EVJ = {"title": "BOJ Policy Rate", "country": "JPY", "ts": TSJ}
assert watch.due([EVJ], TSJ - 110) == ("JPY", EVJ) and watch.due([EVJ], TSJ + 12599) == ("JPY", EVJ)
assert watch.due([EVJ], TSJ + 12600) is None and watch.due([{**EVJ, "ts": TSJ + 41 * 60}], TSJ + 12600) is None
clock, posts = Clock(TSJ - 20), []
PDF = "https://www.boj.or.jp/en/mopo/mpmdeci/mpr_2026/k261218a.pdf"
watch.watch("JPY", EVJ, {PDF: BOJ}.__getitem__, lambda ch, body: posts.append(body), clock, clock.sleep)
assert posts[0]["content"].splitlines() == [
    "🇯🇵 **Bank of Japan decision**, read on boj.or.jp at 07:59:40 IST, -20 s after the scheduled time",
    *watch.quote(BOJ, W["JPY"]["quote"]), f"<{PDF}>"]
assert clock() == TSJ + 12600

print("all tests passed")
