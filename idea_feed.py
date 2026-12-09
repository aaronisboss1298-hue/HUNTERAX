import feedparser

RSS_FEEDS = {
    "CoinDesk": "https://www.coindesk.com/arc/outboundfeeds/rss/",
    "CryptoSlate": "https://cryptoslate.com/feed/",
    "Decrypt": "https://decrypt.co/feed",
}
MONEY_KWS = ("airdrop", "free", "faucet", "earn", "reward", "points",
             "incentive", "quest", "learn", "giveaway", "testnet",
             "retroactive", "claim", "allocation", "hackathon", "grant")

def fetch_ideas():
    ideas = []
    for name, url in RSS_FEEDS.items():
        try:
            feed = feedparser.parse(url)
            for e in feed.entries[:15]:
                blob = (getattr(e, "title", "") + " " +
                        getattr(e, "summary", "")).lower()
                hits = [k for k in MONEY_KWS if k in blob]
                if hits:
                    ideas.append({"source": name,
                                  "title": getattr(e, "title", ""),
                                  "link": getattr(e, "link", ""),
                                  "matched": ", ".join(hits[:3]),
                                  "published": getattr(e, "published", ""),
                                  "heat": len(hits)})
        except Exception:
            continue
    ideas.sort(key=lambda i: -i["heat"])
    return ideas

def learn2earn_board():
    return [
        ("Coinbase Earn", "https://www.coinbase.com/earn", "Learn modules", "$3–$10 per module"),
        ("Layer3 Quests", "https://layer3.xyz", "Quests → CUBEs", "High airdrop expectation"),
        ("Galxe Campaigns", "https://galxe.com", "Loyalty points", "Hundreds of projects"),
        ("Zealy Quests", "https://zealy.io", "XP for tasks", "Token rewards"),
        ("Binance Learn & Earn", "https://www.binance.com/en/activity/learn-and-earn", "Quiz rewards", "Simple quizzes"),
        ("FaucetPay Hub", "https://faucetpay.io", "Verified faucets", "Micro-earnings hub"),
    ]
