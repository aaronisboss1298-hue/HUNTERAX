import requests, re, json, os, time

FAUCET_DB = "faucets.json"
SOURCES = {
    "FaucetMonitor": "https://faucetmonitor.com/",
    "FaucetPay": "https://faucetpay.io/",
    "99Bitcoins": "https://www.99bitcoins.com/bitcoin-faucets/",
}
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

def load_db():
    if os.path.exists(FAUCET_DB):
        return json.load(open(FAUCET_DB))
    return {"faucets": [], "last_scan": 0}

def save_db(db): json.dump(db, open(FAUCET_DB, "w"), indent=2)

def fetch(url, timeout=12):
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        return r.text if r.ok else ""
    except Exception:
        return ""

def extract_urls(html, base_domain):
    urls = set(re.findall(
        r'https?://[a-zA-Z0-9.-]+\.[a-z]{2,}(?:/[a-zA-Z0-9/_-]*)?', html))
    skip = ("twitter", "facebook", "telegram", "discord", "google",
            "youtube", base_domain, "reddit", "github", "apple", "microsoft")
    return [u for u in urls if not any(s in u for s in skip)]

def keyword_score(html):
    text = html.lower()
    score = 0
    for kw, pts in {"faucet": 3, "claim free": 4, "satoshi": 2,
                    "every 5 minutes": 2, "roll": 1, "free bitcoin": 2,
                    "free crypto": 2, "withdraw": 1, "reward": 1}.items():
        if kw in text: score += pts
    return score

def discover():
    db = load_db()
    known = {f["url"] for f in db["faucets"]}
    candidates = set()
    for name, url in SOURCES.items():
        html = fetch(url)
        if html:
            candidates.update(extract_urls(html, url.split("/")[2]))
    new_faucets = []
    for url in list(candidates)[:60]:
        if url.rstrip("/") in known: continue
        page = fetch(url)
        if not page: continue
        score = keyword_score(page)
        if score >= 4:
            coin = next((c for c in ("BTC","ETH","SOL","DOGE","LTC","BNB","TRX")
                         if c.lower() in page.lower()), "?")
            new_faucets.append({"url": url, "coin": coin, "score": score,
                                "found": time.strftime("%Y-%m-%d")})
        time.sleep(1)
    db["faucets"] = (db["faucets"] + new_faucets)[:500]
    db["last_scan"] = time.time()
    save_db(db)
    return new_faucets

def ranked():
    return sorted(load_db()["faucets"], key=lambda f: -f["score"])
