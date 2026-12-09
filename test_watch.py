from datetime import datetime

import watch
from feed import IST

# the October 2026 statement, cut down to the parts that matter
PAGE = """<html><script>var a = "The Committee decided to x percent";</script><body>
<p>The Federal Open Market Committee approved the following statement for release by a 10 &ndash; 2 vote:</p>
<p>... The Committee decided to maintain the target range for the federal funds rate at 3-3/4 to 4 percent, in
support of the Federal Reserve's dual mandate.</p>
<p>Voting against the monetary policy action were Lisa D. Cook and Beth M. Hammack, who preferred to raise the
target range for the federal funds rate by 1/4 percentage point at this meeting. For media inquiries ...</p>"""
assert watch.decision(PAGE) == [
    "The Committee decided to maintain the target range for the federal funds rate at 3-3/4 to 4 percent. Vote 10-2.",
    "Voting against the monetary policy action were Lisa D. Cook and Beth M. Hammack, who preferred to raise the "
    "target range for the federal funds rate by 1/4 percentage point at this meeting."]
# a cut, voted for by all: "percentage point" is not the end of the sentence
assert watch.decision("<p>by a 12-0 vote: The Committee decided to lower the target range for the federal funds rate "
                      "by 1/4 percentage point to 3-1/2 to 3-3/4 percent. In considering</p>") == [
    "The Committee decided to lower the target range for the federal funds rate by 1/4 percentage point to "
    "3-1/2 to 3-3/4 percent. Vote 12-0."]
assert watch.decision("<h1>Page not found</h1>") == []

# Thursday 10 Dec 00:30 IST is Wednesday 9 Dec 14:00 in New York: the page is dated the 9th
TS = int(datetime(2026, 12, 10, 0, 30, tzinfo=IST).timestamp())
EV = {"title": "FOMC Statement", "country": "USD", "ts": TS}
events = [{"title": "Federal Funds Rate", "country": "USD", "ts": TS}, EV]
assert watch.due(events, TS - 111) is None and watch.due(events, TS - 110) is EV
assert watch.due(events, TS + 299) is EV and watch.due(events, TS + 300) is None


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
    return PAGE


watch.watch(EV, fetch, lambda ch, body: posts.append((ch, body)), clock, clock.sleep)
URL = "https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm"
assert asked == [(TS - 20, URL), (TS - 18, URL), (TS - 16, URL)]
assert len(posts) == 1 and posts[0][0] == "red-folder"
assert posts[0][1]["content"].splitlines() == [
    "🇺🇸 **Fed decision**, read on federalreserve.gov at 00:29:44 IST, -16 s after the scheduled time",
    *watch.decision(PAGE), f"<{URL}>"]
assert clock() == TS + 300

# never published: gives up when the window closes, without posting
clock, posts = Clock(TS - 20), []
watch.watch(EV, lambda url: "<h1>Page not found</h1>", lambda ch, body: posts.append(body), clock, clock.sleep)
assert posts == [] and clock() == TS + 300

print("all tests passed")
