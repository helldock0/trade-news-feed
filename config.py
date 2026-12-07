# Edit this file to change channels, feeds, keywords or what counts as a red-folder alert.

# The Discord server to post in. It is the first number in the server's web address:
# discord.com/channels/<this number>/...
GUILD_ID = "1579468168232050740"

# category name -> text channels created inside it
CHANNELS = {
    "CALENDAR": ["calendar", "red-folder"],
    "NEWS": ["all-headlines", "forex", "gold", "indices", "central-banks", "analysis"],
}

CURRENCIES = {"USD", "EUR", "GBP", "JPY", "AUD", "CAD", "CHF", "NZD", "All"}

CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

FEEDS = {
    "financialjuice": "https://www.financialjuice.com/feed.ashx?xy=rss",
    "investinglive": "https://investinglive.com/feed/",
    "fed": "https://www.federalreserve.gov/feeds/press_all.xml",
}

# Where each non-FinancialJuice feed goes (FinancialJuice goes to all-headlines plus keyword channels).
FEED_CHANNEL = {"investinglive": "analysis", "fed": "central-banks"}

# A FinancialJuice headline lands in every channel here whose keywords match (whole words, any case).
KEYWORDS = {
    "forex": [
        "dollar", "USD", "euro", "EUR", "pound", "sterling", "GBP", "yen", "JPY", "franc", "CHF",
        "Aussie", "AUD", "loonie", "CAD", "kiwi", "NZD", "DXY", "forex", "FX",
        "CPI", "PPI", "NFP", "payrolls", "nonfarm", "PMI", "GDP", "inflation", "unemployment",
        "jobless claims", "retail sales", "trade balance", "intervention",
    ],
    "gold": [
        "gold", "XAU", "XAUUSD", "bullion", "silver", "Treasury yields", "yields", "real yields",
        "safe haven", "safe-haven", "precious metals", "central bank buying",
    ],
    "indices": [
        "Nasdaq", "S&P 500", "Dow", "Wall Street", "stocks", "equities", "earnings",
        "futures", "NAS100", "US30", "SPX", "VIX", "tech stocks", "rally", "selloff", "sell-off",
    ],
    "central-banks": [
        "Fed", "FOMC", "Powell", "Federal Reserve", "ECB", "Lagarde", "BoE", "Bank of England",
        "Bailey", "BoJ", "Bank of Japan", "Ueda", "SNB", "RBA", "BoC", "RBNZ",
        "rate cut", "rate hike", "rate decision", "interest rate", "dot plot", "hawkish", "dovish",
    ],
}


def should_alert(event) -> bool:
    """event: {"title","country","date","impact","forecast","previous","ts"}, impact is
    Low / Medium / High / Holiday. Decides which events get a red-folder alert."""
    if event["impact"] == "High":
        return True
    # Medium only for US data: the dollar is one side of forex, gold and US indices alike. Speeches are mostly noise.
    return event["impact"] == "Medium" and event["country"] == "USD" and "Speaks" not in event["title"]
