"""
CRYPTOHUNTER — the unified application.
Everything merged: dashboard, vault, faucet discovery, idea feed,
agent swarm, auto-claimer, wallet watcher, overseer, VM runner.

Dashboard:   streamlit run cryptohunter.py
CLI:         python cryptohunter.py claim|loop|scan|watch|brain|vm
"""

import os
import re
import sys
import json
import time
import random
import string
import requests
import feedparser

# ── streamlit import is safe in CLI mode too (used only for secrets lookup) ──
import streamlit as st

# ═══════════════════════════════════════════════════════════════════
#  SECTION 1 · CONFIG
# ═══════════════════════════════════════════════════════════════════

VAULT_FILE = "my_addresses.json"
FAUCET_DB = "faucets.json"
AGENT_LOG = "agent_log.json"
BUS_FILE = "overseer_bus.json"
BRAIN_FILE = "overseer_brain.json"

MAILTM = "https://api.mail.tm"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

CHAINS = ["Ethereum", "Linea", "BASE", "Arbitrum", "BNB", "Optimism",
          "Polygon", "zkSync", "Avalanche", "Fantom", "Solana", "Bitcoin",
          "Litecoin", "Dogecoin", "Tron", "Cosmos", "Cardano"]

INTERVALS = {"CLAIM_EVERY_MIN": 60, "SCAN_EVERY_HOURS": 12}
EPOCH_SECONDS = 60 * 45


def _cfg(key):
    """Read config from Streamlit secrets, falling back to env vars."""
    try:
        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass
    return os.environ.get(key, "")


def _twocaptcha_key():
    return _cfg("TWOCAPTCHA_KEY")


def _load(path, default):
    try:
        if os.path.exists(path):
            return json.load(open(path))
    except Exception:
        pass
    return default


def _save(path, data):
    try:
        json.dump(data, open(path, "w"), indent=2)
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════════
#  SECTION 2 · VAULT MANAGER  (was vault_manager.py)
# ═══════════════════════════════════════════════════════════════════

def vault_load():
    return _load(VAULT_FILE, {"evm": [], "solana": [], "btc": [], "other": {}})


def vault_validate(kind, addr):
    a = addr.strip()
    if kind == "evm":    return a.startswith("0x") and len(a) == 42
    if kind == "solana": return 32 <= len(a) <= 44 and not a.startswith("0x")
    if kind == "btc":    return a.startswith(("bc1", "1", "3"))
    return len(a) > 10


def kind_for_chain(chain):
    if chain == "Solana": return "solana"
    if chain == "Bitcoin": return "btc"
    if chain in ("Litecoin", "Dogecoin", "Tron", "Cosmos", "Cardano"):
        return "other"
    return "evm"


def add_address(chain, addr, label=""):
    if not addr or not addr.strip():
        return False, "Empty address"
    kind = kind_for_chain(chain)
    if kind in ("evm", "solana", "btc") and not vault_validate(kind, addr):
        return False, f"Invalid {kind} address"
    v = vault_load()
    everywhere = [x["addr"] for g in ("evm", "solana", "btc") for x in v.get(g, [])]
    everywhere += [x["addr"] for items in v.get("other", {}).values() for x in items]
    if addr.strip() in everywhere:
        return False, "Address already saved"
    entry = {"addr": addr.strip(), "label": label or chain}
    if kind == "evm":     v["evm"].append(entry)
    elif kind == "solana": v["solana"].append(entry)
    elif kind == "btc":    v["btc"].append(entry)
    else:                  v["other"].setdefault(chain, []).append(entry)
    _save(VAULT_FILE, v)
    return True, f"Added {chain}"


def remove_address(addr):
    v = vault_load()
    for g in ("solana", "btc", "evm"):
        v[g] = [x for x in v[g] if x["addr"] != addr]
    for chain in v.get("other", {}):
        v["other"][chain] = [x for x in v["other"][chain] if x["addr"] != addr]
    _save(VAULT_FILE, v)


def all_addresses():
    v = vault_load()
    out = [("EVM", x["addr"], x["label"]) for x in v["evm"]]
    out += [("Solana", x["addr"], x["label"]) for x in v["solana"]]
    out += [("Bitcoin", x["addr"], x["label"]) for x in v["btc"]]
    for chain, items in v.get("other", {}).items():
        out += [(chain, x["addr"], x["label"]) for x in items]
    return out


def count():
    return len(all_addresses())


# ═══════════════════════════════════════════════════════════════════
#  SECTION 3 · FAUCET FINDER  (was faucet_finder.py)
# ═══════════════════════════════════════════════════════════════════

FAUCET_SOURCES = {
    "FaucetMonitor": "https://faucetmonitor.com/",
    "FaucetPay": "https://faucetpay.io/",
    "99Bitcoins": "https://www.99bitcoins.com/bitcoin-faucets/",
}


def faucet_load_db():
    return _load(FAUCET_DB, {"faucets": [], "last_scan": 0})


def _fetch(url, timeout=12):
    try:
        r = requests.get(url, headers=UA, timeout=timeout)
        return r.text if r.ok else ""
    except Exception:
        return ""


def _extract_urls(html, base_domain):
    urls = set(re.findall(
        r'https?://[a-zA-Z0-9.-]+\.[a-z]{2,}(?:/[a-zA-Z0-9/_-]*)?', html))
    skip = ("twitter", "facebook", "telegram", "discord", "google",
            "youtube", base_domain, "reddit", "github", "apple", "microsoft")
    return [u for u in urls if not any(s in u for s in skip)]


def _keyword_score(html):
    text = html.lower()
    score = 0
    for kw, pts in {"faucet": 3, "claim free": 4, "satoshi": 2,
                    "every 5 minutes": 2, "roll": 1, "free bitcoin": 2,
                    "free crypto": 2, "withdraw": 1, "reward": 1}.items():
        if kw in text:
            score += pts
    return score


def discover():
    db = faucet_load_db()
    known = {f["url"] for f in db["faucets"]}
    candidates = set()
    for name, url in FAUCET_SOURCES.items():
        html = _fetch(url)
        if html:
            candidates.update(_extract_urls(html, url.split("/")[2]))
    new_faucets = []
    for url in list(candidates)[:60]:
        if url.rstrip("/") in known:
            continue
        page = _fetch(url)
        if not page:
            continue
        score = _keyword_score(page)
        if score >= 4:
            coin = next((c for c in ("BTC", "ETH", "SOL", "DOGE", "LTC", "BNB", "TRX")
                         if c.lower() in page.lower()), "?")
            new_faucets.append({"url": url, "coin": coin, "score": score,
                                "found": time.strftime("%Y-%m-%d")})
        time.sleep(1)
    db["faucets"] = (db["faucets"] + new_faucets)[:500]
    db["last_scan"] = time.time()
    _save(FAUCET_DB, db)
    return new_faucets


def ranked():
    return sorted(faucet_load_db()["faucets"], key=lambda f: -f["score"])


# ═══════════════════════════════════════════════════════════════════
#  SECTION 4 · IDEA FEED  (was idea_feed.py)
# ═══════════════════════════════════════════════════════════════════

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


# ═══════════════════════════════════════════════════════════════════
#  SECTION 5 · AGENT SWARM  (was agent_swarm.py — identity + temp mail)
# ═══════════════════════════════════════════════════════════════════

FIRST = ["alex", "jordan", "sam", "casey", "riley", "morgan", "avery", "quinn",
         "liam", "noah", "mia", "zoe", "eric", "dylan", "kai", "leo"]
LAST = ["smith", "jones", "brown", "davis", "wilson", "moore", "taylor",
        "clark", "lewis", "walker", "young", "king", "scott", "green"]


def make_identity():
    first = random.choice(FIRST)
    last = random.choice(LAST)
    n = random.randint(10, 999)
    return {
        "first_name": first.capitalize(),
        "last_name": last.capitalize(),
        "username": f"{first}{last}{n}",
        "password": "".join(random.choices(string.ascii_letters + string.digits + "!@#$%", k=16)),
    }


class TempMail:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers.update(UA)
        self.token = None
        self.address = None
        self.account_id = None

    def create(self):
        r = self.s.get(f"{MAILTM}/domains", timeout=15)
        r.raise_for_status()
        domain = r.json()["hydra:member"][0]["domain"]

        ident = make_identity()
        self.address = f"{ident['username'].lower()}@{domain}"
        pw = "Agent" + "".join(random.choices(string.digits, k=8))

        r = self.s.post(f"{MAILTM}/accounts",
                        json={"address": self.address, "password": pw},
                        timeout=15)
        if r.status_code not in (200, 201):
            raise RuntimeError(f"mail.tm create failed: {r.text[:150]}")
        self.account_id = r.json()["id"]

        r = self.s.post(f"{MAILTM}/token",
                        json={"address": self.address, "password": pw},
                        timeout=15)
        r.raise_for_status()
        self.token = r.json()["token"]
        self.s.headers["Authorization"] = f"Bearer {self.token}"
        return self.address

    def wait_for_link(self, timeout=300, poll=8):
        """Poll inbox for a verification/activation link. Returns (link, subject)."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            r = self.s.get(f"{MAILTM}/messages", timeout=15)
            if r.ok:
                msgs = r.json().get("hydra:member", [])
                if msgs:
                    msg = msgs[0]
                    detail = self.s.get(f"{MAILTM}/messages/{msg['id']}", timeout=15)
                    if detail.ok:
                        html = detail.json().get("html", "") or detail.json().get("text", "")
                        links = re.findall(r'https?://[^\s"<>\']+', str(html))
                        links = [l for l in links if "mail.tm" not in l]
                        if links:
                            return links[0], msg.get("subject", "")
            time.sleep(poll)
        return None, ""

    def delete(self):
        try:
            if self.account_id:
                self.s.delete(f"{MAILTM}/accounts/{self.account_id}", timeout=10)
        except Exception:
            pass


def api_signup(target_url, field_map, extra_headers=None):
    """API form signup with placeholders {email} {username} {password} {first} {last}."""
    mail = TempMail()
    email = mail.create()
    ident = make_identity()

    payload = {}
    for k, v in field_map.items():
        payload[k] = (v.replace("{email}", email)
                       .replace("{username}", ident["username"])
                       .replace("{password}", ident["password"])
                       .replace("{first}", ident["first_name"])
                       .replace("{last}", ident["last_name"]))

    headers = {"User-Agent": UA["User-Agent"],
               "Referer": target_url, "Origin": target_url.rsplit("/", 3)[0]}
    if extra_headers:
        headers.update(extra_headers)

    try:
        r = requests.post(target_url, data=payload, headers=headers, timeout=20)
        result = {"ok": r.status_code in (200, 201), "status": r.status_code,
                  "email": email, "password": ident["password"],
                  "response": r.text[:200]}
    except Exception as e:
        result = {"ok": False, "status": 0, "email": email,
                  "password": ident["password"], "response": str(e)[:200]}

    if result["ok"]:
        link, subject = mail.wait_for_link(timeout=180)
        if link:
            try:
                requests.get(link, headers=UA, timeout=15)
                result["verified"] = True
                result["verify_link"] = link
            except Exception:
                result["verified"] = False
        else:
            result["verified"] = False
    mail.delete()
    return result


def load_log():
    return _load(AGENT_LOG, {"runs": []})


def log_run(target, result):
    log = load_log()
    entry = {"target": target, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
             "ok": result.get("ok", False), "detail": result}
    log["runs"] = ([entry] + log["runs"])[:100]
    _save(AGENT_LOG, log)


def capabilities():
    return {
        "temp_mail": True,
        "captcha_solver": bool(_twocaptcha_key()),
        "temp_sms": bool(_cfg("FIVESIM_KEY")),
    }


# ═══════════════════════════════════════════════════════════════════
#  SECTION 6 · CAPTCHA SOLVER  (shared: auto_hunter + vm_runner)
# ═══════════════════════════════════════════════════════════════════

def solve_image_captcha(image_bytes):
    import base64
    key = _twocaptcha_key()
    if not key:
        return None
    r = requests.post("https://2captcha.com/in.php",
                      data={"method": "base64", "key": key,
                            "body": base64.b64encode(image_bytes).decode(),
                            "json": 1}, timeout=30).json()
    if r.get("status") != 1:
        return None
    cid = r["request"]
    for _ in range(24):
        time.sleep(5)
        res = requests.get(f"https://2captcha.com/res.php?key={key}"
                           f"&action=get&id={cid}&json=1", timeout=15).json()
        if res.get("status") == 1:
            return res["request"]
    return None


# ═══════════════════════════════════════════════════════════════════
#  SECTION 7 · WALLET WATCHER  (was wallet_watcher.py — on-chain truth)
# ═══════════════════════════════════════════════════════════════════

def balance_received(coin, addr):
    """BTC = total received, ETH = current balance."""
    try:
        if coin == "BTC":
            return float(requests.get(
                f"https://blockchain.info/q/getreceivedbyaddress/{addr}",
                timeout=15).text) / 1e8
        if coin == "ETH":
            r = requests.get(
                "https://eth.blockscout.com/api"
                f"?module=account&action=balance&address={addr}",
                timeout=15).json()
            return int(r.get("result", 0)) / 1e18
    except Exception:
        return 0.0
    return 0.0


def watch_wallets():
    """Print balances for every vaulted address (CLI: `watch`)."""
    for chain, a, lab in all_addresses():
        if chain == "Bitcoin":
            print(f"BTC {a[:14]}…  received {balance_received('BTC', a)}")
        elif chain == "EVM":
            print(f"ETH {a[:14]}…  balance {balance_received('ETH', a)}")


# ═══════════════════════════════════════════════════════════════════
#  SECTION 8 · AUTO HUNTER  (was auto_hunter.py — Playwright claimer)
# ═══════════════════════════════════════════════════════════════════

def claim_targets(min_score=6):
    return [f for f in faucet_load_db()["faucets"] if f["score"] >= min_score]


def pick_address():
    """EVM first, Bitcoin as fallback (FIXED: was 'BTC', which never matched)."""
    addrs = [a for c, a, l in all_addresses() if c == "EVM"]
    btc = [a for c, a, l in all_addresses() if c == "Bitcoin"]
    picked = (addrs + btc) or None
    return picked[0] if picked else None


def claim_faucet(page, url, my_address):
    """Try the common faucet shape: address box + claim/roll button + captcha."""
    result = {"ok": False, "detail": {}}
    try:
        page.goto(url, timeout=30000)
        page.wait_for_load_state("domcontentloaded")

        addr_box = None
        for sel in ["input[placeholder*='address' i]", "input[name*='address' i]",
                    "input[id*='address' i]", "input[name*='wallet' i]",
                    "input[type=text]:visible"]:
            loc = page.locator(sel)
            if loc.count():
                addr_box = loc.first
                break
        if not addr_box:
            result["detail"]["reason"] = "no address field found"
            return result
        addr_box.fill("")
        for ch in my_address:
            addr_box.type(ch, delay=random.randint(20, 80))

        cap_img = page.locator("img[src*='captcha'], img[id*='captcha'], img[alt*='captcha']")
        if cap_img.count() and _twocaptcha_key():
            answer = solve_image_captcha(cap_img.first.screenshot())
            if answer:
                for sel in ["input[name*='captcha' i]", "input[id*='captcha' i]",
                            "input[placeholder*='captcha' i]"]:
                    box = page.locator(sel)
                    if box.count():
                        box.first.fill(answer)
                        break

        for sel in ["button:has-text('Claim')", "input[value*='Claim' i]",
                    "button:has-text('Roll')", "button:has-text('Go')",
                    "button[type=submit]", "input[type=submit]"]:
            btn = page.locator(sel)
            if btn.count():
                btn.first.click()
                page.wait_for_timeout(4000)
                result["ok"] = True
                result["detail"]["address"] = my_address
                return result

        result["detail"]["reason"] = "no claim button found"
    except Exception as e:
        result["detail"]["reason"] = str(e)[:120]
    return result


def claim_cycle():
    addr = pick_address()
    if not addr:
        print("[hunter] vault empty — add an address in the dashboard first")
        return
    from playwright.sync_api import sync_playwright   # lazy: not needed on cloud
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
            viewport={"width": 1280, "height": 800})
        for f in claim_targets():
            r = claim_faucet(ctx.new_page(), f["url"], addr)
            why = r["detail"].get("reason", "")
            print(f"  {'✔' if r['ok'] else '✖'} {f['url']}  {why}")
            log_run(f["url"], r)
            time.sleep(random.uniform(8, 20))
        browser.close()


def auto_loop():
    print("[hunter] 🏹 auto mode — Ctrl+C to stop")
    last_scan = 0
    while True:
        try:
            claim_cycle()
            if time.time() - last_scan > INTERVALS["SCAN_EVERY_HOURS"] * 3600:
                new = discover()
                print(f"[hunter] discovery: {len(new)} new faucets")
                last_scan = time.time()
        except Exception as e:
            print(f"[hunter] cycle error: {e}")
        time.sleep(INTERVALS["CLAIM_EVERY_MIN"] * 60)


# ═══════════════════════════════════════════════════════════════════
#  SECTION 9 · VM RUNNER  (was vm_runner.py — interactive, in-VM only)
# ═══════════════════════════════════════════════════════════════════

def human_type(page, selector, text):
    el = page.locator(selector)
    el.click()
    for ch in text:
        el.type(ch, delay=random.randint(60, 160))
    time.sleep(random.uniform(0.3, 0.8))


def vm_signup(target_url):
    """Real-browser signup agent — run INSIDE your VM, not on Streamlit Cloud."""
    from playwright.sync_api import sync_playwright  # lazy

    mail = TempMail()
    email = mail.create()
    password = "Ag" + "".join(random.choices(
        "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789", k=12))
    print(f"[agent] identity: {email} / {password}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)  # real browser = fewer bot flags
        ctx = browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
        page = ctx.new_page()
        page.goto(target_url, timeout=45000)

        inputs = page.locator("input:visible")
        for i in range(inputs.count()):
            inp = inputs.nth(i)
            t = (inp.get_attribute("type") or "").lower()
            name = ((inp.get_attribute("name") or "") + (inp.get_attribute("id") or "")).lower()
            try:
                if t == "email" or "email" in name:
                    human_type(page, f"input >> nth={i}", email)
                elif t == "password" or "pass" in name:
                    human_type(page, f"input >> nth={i}", password)
                elif "user" in name:
                    human_type(page, f"input >> nth={i}", email.split("@")[0])
            except Exception:
                continue

        captcha_img = page.locator("img[src*='captcha'], img[id*='captcha'], img[alt*='captcha']")
        if captcha_img.count() and _twocaptcha_key():
            print("[agent] image captcha found, solving…")
            answer = solve_image_captcha(captcha_img.first.screenshot())
            if answer:
                box = page.locator("input[name*='captcha'], input[id*='captcha'], "
                                   "input[placeholder*='captcha']")
                if box.count():
                    box.first.fill(answer)
                    print(f"[agent] answered: {answer}")
        else:
            print("[agent] no image captcha detected (or no TWOCAPTCHA_KEY)")

        input("[agent] Review the page, solve anything manual, then press ENTER…")
        for sel in ["button[type=submit]", "input[type=submit]",
                    "button:has-text('Sign')", "button:has-text('Register')",
                    "button:has-text('Create')"]:
            if page.locator(sel).count():
                page.locator(sel).first.click()
                break

        print("[agent] waiting up to 3 min for verification email…")
        link, _ = mail.wait_for_link(timeout=180)
        if link:
            ctx.new_page().goto(link, timeout=30000)
            print(f"[agent] ✅ verified via {link}")
        else:
            print("[agent] no verification email received")
        print(f"[agent] DONE — login: {email} / {password}")

        log_run(target_url, {"ok": True, "email": email, "password": password})
        browser.close()


# ═══════════════════════════════════════════════════════════════════
#  SECTION 10 · OVERSEER  (was overseer.py — the neural core)
# ═══════════════════════════════════════════════════════════════════

def log_event(source, etype, payload=None):
    bus = _load(BUS_FILE, {"events": []})
    bus["events"] = ([{"t": time.strftime("%Y-%m-%d %H:%M:%S"),
                      "src": source, "type": etype,
                      "data": payload or {}}] + bus["events"])[:500]
    _save(BUS_FILE, bus)


def brain():
    b = _load(BRAIN_FILE, None)
    if b is None:
        b = {
            "born": time.time(),
            "epochs": 0,
            "weights": {
                "claim_faucets":   1.0,
                "scan_discovery":  0.6,
                "pull_ideas":      0.4,
                "api_signup":       0.2,
                "verify_wallets":   0.8,
            },
            "faucet_bias": {},
            "results": {"claims_ok": 0, "claims_fail": 0,
                        "new_faucets": 0, "ideas_seen": 0,
                        "paid_onchain": 0.0},
            "last": {"scan": 0, "ideas": 0, "watch": 0},
            "history": [],
        }
        _save(BRAIN_FILE, b)
    return b


def reinforce(b, key, reward):
    lr = 0.15
    w = b["weights"].get(key, 1.0)
    b["weights"][key] = max(0.05, min(3.0, w * (1 + lr * reward)))


def reinforce_faucet(b, url, reward):
    bias = b["faucet_bias"].get(url, 1.0)
    b["faucet_bias"][url] = max(0.0, min(3.0, bias * (1 + 0.25 * reward)))


# ── SENSES ──────────────────────────────────────────────────────────

def sense_vault():
    from collections import Counter
    addrs = all_addresses()
    return {"signal": "vault",
            "count": len(addrs),
            "chains": dict(Counter(c for c, a, l in addrs))}


def sense_faucet_db():
    db = faucet_load_db()
    return {"signal": "faucets",
            "known": len(db["faucets"]),
            "last_scan_age_h": round((time.time() - db["last_scan"]) / 3600, 1)
                               if db["last_scan"] else -1}


def sense_ideas():
    ideas = fetch_ideas()
    return {"signal": "ideas", "count": len(ideas),
            "top": [{"title": i["title"][:60], "heat": i["heat"]}
                    for i in ideas[:5]]}


def sense_run_log():
    runs = load_log()["runs"]
    wins = sum(1 for r in runs[:20] if r["ok"]) or 1
    total = len(runs[:20]) or 1
    return {"signal": "runlog", "recent20_success_pct": round(100 * wins / total),
            "last_runs": len(runs)}


def sense_wallets():
    """On-chain arrivals — the ground-truth reward signal (uses wallet_watcher)."""
    r = {"signal": "wallets", "evm": []}
    for chain, a, lab in all_addresses():
        if chain == "EVM":
            bal = balance_received("ETH", a)
            r["evm"].append({"addr": a[:10] + "…", "eth": round(bal, 6)})
    return r


# ── MUSCLES ────────────────────────────────────────────────────────

def muscle_claim_faucets(b):
    from playwright.sync_api import sync_playwright  # lazy

    targets = [f for f in ranked() if f["score"] >= 6]
    addrs = [a for c, a, l in all_addresses() if c == "EVM"]
    if not addrs:
        return {"action": "claim", "detail": "vault empty"}
    addr = addrs[0]
    ok = fails = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36")
        for f in targets[:15]:
            r = claim_faucet(ctx.new_page(), f["url"], addr)
            reinforce_faucet(b, f["url"], 1.0 if r["ok"] else -1.0)
            ok += r["ok"]
            fails += (not r["ok"])
            log_event("overseer", "claim", {"url": f["url"], "ok": r["ok"],
                                            "reason": r["detail"].get("reason", "")})
            time.sleep(9)
        browser.close()
    reinforce(b, "claim_faucets", 1.0 if ok > fails else -0.5)
    return {"action": "claim", "ok": ok, "fail": fails}


def muscle_discover():
    new = discover()
    log_event("overseer", "discover", {"new": len(new)})
    return {"action": "discover", "new": len(new)}


# ── THE CORTEX ─────────────────────────────────────────────────────

def epoch(superbrain=False):
    import traceback
    b = brain()
    b["epochs"] += 1
    report = {"epoch": b["epochs"], "time": time.strftime("%Y-%m-%d %H:%M:%S"),
              "senses": {}, "actions": []}

    # ── SENSE (cheap reads first) ──
    try: report["senses"]["vault"] = sense_vault()
    except Exception as e: report["senses"]["vault"] = {"error": str(e)[:80]}

    fdb = {}
    try:
        fdb = sense_faucet_db()
        b["results"]["new_faucets"] = fdb["known"]
        report["senses"]["faucets"] = fdb
    except Exception as e: report["senses"]["faucets"] = {"error": str(e)[:80]}

    try:
        rl = sense_run_log()
        report["senses"]["runlog"] = rl
        reinforce(b, "claim_faucets", (rl["recent20_success_pct"] - 50) / 100.0)
    except Exception as e: report["senses"]["runlog"] = {"error": str(e)[:80]}

    try: report["senses"]["wallets"] = sense_wallets()
    except Exception as e: report["senses"]["wallets"] = {"error": str(e)[:80]}

    # ── THINK: rank decisions by learned weight & staleness ──
    decisions = []
    if fdb.get("last_scan_age_h", 99) > 12:
        decisions.append((b["weights"]["scan_discovery"], "discover"))
    if time.time() - b["last"]["ideas"] > 3600 and superbrain:
        decisions.append((b["weights"]["pull_ideas"], "ideas"))
    if b["weights"]["claim_faucets"] > 0.2 and report["senses"]["vault"].get("count", 0) > 0:
        decisions.append((b["weights"]["claim_faucets"], "claim"))
    decisions.sort(reverse=True)

    # ── ACT, strongest connection first ──
    for weight, what in decisions:
        try:
            if what == "discover":
                out = muscle_discover()
                b["results"]["new_faucets"] = out["new"]
                reinforce(b, "scan_discovery", 0.3 if out["new"] else -0.1)
                report["actions"].append(out)
            elif what == "claim":
                out = muscle_claim_faucets(b)
                b["results"]["claims_ok"] += out.get("ok", 0)
                b["results"]["claims_fail"] += out.get("fail", 0)
                report["actions"].append(out)
            elif what == "ideas":
                ideas = sense_ideas()
                b["results"]["ideas_seen"] += ideas["count"]
                b["last"]["ideas"] = time.time()
                report["senses"]["ideas"] = ideas
                log_event("overseer", "ideas", {"count": ideas["count"]})
        except Exception:
            report["actions"].append({"action": what,
                                      "error": traceback.format_exc()[:200]})

    # ── REMEMBER ──
    b["history"] = ([report] + b["history"])[:200]
    _save(BRAIN_FILE, b)
    log_event("cortex", "epoch_complete", {"epoch": b["epochs"],
                                           "actions": len(report["actions"])})
    return report


def brain_live():
    print("[overseer] 🧠 awake. Ctrl+C to stop.")
    while True:
        r = epoch(superbrain=True)
        print(f"[overseer] epoch {r['epoch']} done — "
              f"{len(r['actions'])} actions, weights updated.")
        time.sleep(EPOCH_SECONDS)


def brain_status():
    b = brain()
    print(json.dumps({"epochs": b["epochs"], "weights": b["weights"],
                      "results": b["results"], "faucet_bias": b["faucet_bias"]},
                     indent=2))


# ═══════════════════════════════════════════════════════════════════
#  SECTION 11 · THE DASHBOARD  (was CHUNTER.py)
# ═══════════════════════════════════════════════════════════════════

def _in_streamlit():
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        return get_script_run_ctx() is not None
    except Exception:
        return False


def render_dashboard():
    st.set_page_config(
        page_title="CryptoHunter",
        page_icon="🪙",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    SEED_ADDRESSES = [
        ("Ethereum", "0x1e80BB8C7636B3E04259E2f874a68dd5a47eBa9e"),
        ("Linea",    "0x1e80BB8C7636B3E04259E2f874a68dd5a47eBa9e"),
        ("BASE",     "0x1e80BB8C7636B3E04259E2f874a68dd5a47eBa9e"),
        ("Arbitrum", "0x1e80BB8C7636B3E04259E2f874a68dd5a47eBa9e"),
        ("BNB",      "0x1e80BB8C7636B3E04259E2f874a68dd5a47eBa9e"),
        ("Solana",   "SrZmK7Y39BewD4CDdh3Ry8xGm89e2h7WhcXRx5k9WeU"),
        ("Bitcoin",  "bc1qv459m2xtvlqd0pw4k2lx0w8z4d8c5q3lhs5yhx"),
    ]

    if "seeded" not in st.session_state:
        st.session_state.seeded = True
        if count() == 0:
            for chain, addr in SEED_ADDRESSES:
                add_address(chain, addr, "seeded")

    # ── GLOBAL CUSTOM CSS ──
    st.markdown("""
    <style>
        .stApp {
            background: linear-gradient(180deg, #0b0f1a 0%, #0e1424 100%);
            color: #e8edf5;
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
        }
        .hunter-hero {
            background: linear-gradient(135deg, #1a2340 0%, #101830 60%, #0d1a2e 100%);
            border: 1px solid #243252;
            border-radius: 16px;
            padding: 28px 32px;
            margin-bottom: 8px;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }
        .hunter-hero h1 {
            font-size: 30px; font-weight: 800; letter-spacing: -0.5px; margin: 0;
            background: linear-gradient(90deg, #4f9cff 0%, #8a7bff 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }
        .hunter-hero p { color: #7a8bb0; margin: 6px 0 0 0; font-size: 14px; }
        .hunter-badge {
            background: rgba(79, 156, 255, 0.12);
            border: 1px solid rgba(79, 156, 255, 0.35);
            color: #6db3ff; padding: 6px 14px; border-radius: 999px;
            font-size: 13px; font-weight: 600;
        }
        .hunter-card {
            background: #111828; border: 1px solid #22304e;
            border-radius: 14px; padding: 20px 22px; margin-bottom: 16px;
        }
        .hunter-card h3 {
            margin: 0 0 12px 0; font-size: 16px; font-weight: 700;
            color: #cfe0ff; letter-spacing: 0.2px;
        }
        .stat-grid { display: flex; gap: 14px; }
        .stat-tile {
            flex: 1; background: #131c31; border: 1px solid #22304e;
            border-radius: 12px; padding: 16px 18px;
        }
        .stat-tile .label {
            font-size: 11px; text-transform: uppercase; letter-spacing: 1.2px;
            color: #7a8bb0; margin-bottom: 6px; font-weight: 600;
        }
        .stat-tile .value {
            font-size: 26px; font-weight: 800; color: #ffffff; line-height: 1.1;
        }
        .stat-tile .sub { font-size: 12px; color: #5d6f94; margin-top: 4px; }
        .addr-row {
            background: #131c31; border: 1px solid #22304e; border-radius: 10px;
            padding: 12px 16px; margin-bottom: 8px; display: flex;
            align-items: center; justify-content: space-between; gap: 12px;
        }
        .addr-coin {
            font-size: 11px; font-weight: 700; padding: 4px 10px;
            border-radius: 999px; min-width: 64px; text-align: center;
            letter-spacing: 0.5px;
        }
        .coin-evm     { background: rgba(139,108,255,.15); color: #a892ff; border:1px solid rgba(139,108,255,.35); }
        .coin-solana   { background: rgba(20,241,149,.12);  color: #37e39b;  border:1px solid rgba(20,241,149,.3); }
        .coin-btc      { background: rgba(247,147,26,.12);  color: #f7931a;  border:1px solid rgba(247,147,26,.3); }
        .coin-other    { background: rgba(90,200,250,.12);  color: #5ac8fa;  border:1px solid rgba(90,200,250,.3); }
        .addr-text {
            font-family: 'SF Mono', 'Fira Code', monospace; font-size: 13px;
            color: #d7e1f5; overflow: hidden; text-overflow: ellipsis;
            white-space: nowrap; flex: 1;
        }
        .addr-label { font-size: 12px; color: #7a8bb0; }
        .faucet-row {
            display: flex; align-items: center; justify-content: space-between;
            background: #131c31; border: 1px solid #22304e;
            border-radius: 10px; padding: 12px 16px; margin-bottom: 8px;
        }
        .faucet-score {
            font-weight: 800; font-size: 14px; padding: 4px 12px; border-radius: 8px;
        }
        .score-high { background: rgba(52,211,153,.15); color: #34d399; }
        .score-mid  { background: rgba(251,191,36,.15); color: #fbbf24; }
        .score-low  { background: rgba(148,163,184,.15); color: #94a3b8; }
        .feed-item {
            background: #131c31; border: 1px solid #22304e; border-radius: 10px;
            padding: 14px 18px; margin-bottom: 10px;
            border-left: 3px solid #4f9cff;
        }
        .feed-item a { color: #6db3ff; text-decoration: none; font-weight: 600; font-size: 15px; }
        .feed-item a:hover { text-decoration: underline; }
        .feed-meta { font-size: 12px; color: #7a8bb0; margin-top: 6px; }
        .tag {
            display: inline-block; font-size: 11px; font-weight: 600;
            background: rgba(79,156,255,.12); color: #6db3ff;
            padding: 2px 10px; border-radius: 999px; margin-right: 6px;
            border: 1px solid rgba(79,156,255,.25);
        }
        .stTabs [data-baseweb="tab-list"] { gap: 6px; }
        .stTabs [data-baseweb="tab"] {
            background: #131c31; border: 1px solid #22304e;
            border-radius: 10px 10px 0 0; padding: 10px 22px;
            color: #7a8bb0; font-weight: 600;
        }
        .stTabs [aria-selected="true"] {
            background: #1b2a4d !important; color: #ffffff !important;
            border-bottom: 2px solid #4f9cff !important;
        }
        div[data-testid="stSidebar"] {
            background: #0c1220; border-right: 1px solid #1d2942;
        }
        .stButton > button {
            background: linear-gradient(90deg, #2f6fed 0%, #5a4bf0 100%);
            color: white; border: none; border-radius: 10px;
            font-weight: 700; padding: 8px 24px; transition: all .15s;
        }
        .stButton > button:hover {
            transform: translateY(-1px);
            box-shadow: 0 6px 20px rgba(79,156,255,.35);
        }
        div[data-testid="stExpander"] {
            background: #111828; border: 1px solid #22304e;
            border-radius: 12px;
        }
        .stProgress > div > div {
            background: linear-gradient(90deg, #2f6fed, #8a7bff) !important;
        }
    </style>
    """, unsafe_allow_html=True)

    # ── HEADER ──
    st.markdown("""
    <div class="hunter-hero">
        <div>
            <h1>🪙 CryptoHunter</h1>
            <p>Autonomous free-crypto command center · faucet discovery · airdrop signals · opportunity feed</p>
        </div>
        <div class="hunter-badge">● SYSTEM ONLINE</div>
    </div>
    """, unsafe_allow_html=True)

    # ── SIDEBAR ──
    with st.sidebar:
        st.markdown("### 📊 System Status")
        db = faucet_load_db()
        st.metric("Tracked addresses", count())
        st.metric("Known faucets", len(db["faucets"]))
        last = db["last_scan"]
        st.caption(f"Last faucet scan:\n"
                   f"{time.strftime('%b %d, %Y — %H:%M', time.localtime(last)) if last else 'never'}")
        st.divider()
        st.caption("ℹ️ Background auto-scan (cron) only runs on a local machine — "
                   "on the cloud, use the Scan button in the Faucet tab.")
        st.divider()
        st.caption("v2.0 UNIFIED · Built for autonomous acquisition")

    # ── TOP STAT ROW ──
    addrs = all_addresses()
    db = faucet_load_db()
    st.markdown(f"""
    <div class="stat-grid">
        <div class="stat-tile">
            <div class="label">Tracked Wallets</div>
            <div class="value">{len(addrs)}</div>
            <div class="sub">across all chains</div>
        </div>
        <div class="stat-tile">
            <div class="label">Faucets Cataloged</div>
            <div class="value">{len(db['faucets'])}</div>
            <div class="sub">auto-scored & ranked</div>
        </div>
        <div class="stat-tile">
            <div class="label">Last Discovery Scan</div>
            <div class="value" style="font-size:20px;">{time.strftime('%H:%M', time.localtime(db['last_scan'])) if db['last_scan'] else '—'}</div>
            <div class="sub">{time.strftime('%b %d', time.localtime(db['last_scan'])) if db['last_scan'] else 'run your first scan'}</div>
        </div>
        <div class="stat-tile">
            <div class="label">System Uptime</div>
            <div class="value">●</div>
            <div class="sub">dashboard live</div>
        </div>
    </div>
    """, unsafe_allow_html=True)
    st.write("")

    # ── MAIN TABS ──
    tab_vault, tab_faucet, tab_ideas, tab_agents, tab_brain = st.tabs(
        ["📇  Wallet Vault", "🚰  Faucet Discovery", "💡  Opportunity Feed",
         "🤖  Agent Swarm", "🧠  Overseer"])

    def coin_class(chain):
        if chain == "EVM": return "coin-evm"
        if chain == "Solana": return "coin-solana"
        if chain == "Bitcoin": return "coin-btc"
        return "coin-other"

    # ── TAB 1 · WALLET VAULT ──
    with tab_vault:
        with st.expander("➕  Add new address", expanded=False):
            c1, c2 = st.columns(2)
            with c1:
                chain = st.selectbox("Chain", CHAINS)
                label = st.text_input("Label (optional)", placeholder="e.g. main wallet, farm #2")
            with c2:
                addr = st.text_input("Address", placeholder="Paste address here", key="new_addr")
            if st.button("Add address", type="primary", use_container_width=True):
                ok, msg = add_address(chain, addr, label)
                if ok:
                    st.success(msg)
                    st.rerun()
                else:
                    st.error(msg)

        st.markdown(f"<div class='hunter-card'><h3>📦 Saved Wallets ({len(addrs)})</h3>", unsafe_allow_html=True)
        for chain, a, lab in all_addresses():
            colA, colB = st.columns([10, 1])
            with colA:
                st.markdown(f"""
                <div class="addr-row">
                    <span class="addr-coin {coin_class(chain)}">{chain}</span>
                    <span class="addr-text">{a}</span>
                    <span class="addr-label">{lab or ''}</span>
                </div>
                """, unsafe_allow_html=True)
            with colB:
                if st.button("🗑", key=f"del_{a}", help="Remove"):
                    remove_address(a)
                    st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

    # ── TAB 2 · FAUCET DISCOVERY ──
    with tab_faucet:
        left, right = st.columns([1, 2])
        with left:
            st.markdown("<div class='hunter-card'>", unsafe_allow_html=True)
            st.markdown("<h3>🎯 Run Discovery</h3>", unsafe_allow_html=True)
            st.caption("Crawls faucet aggregators, extracts candidates, scores them against payout-language patterns, and adds genuine faucets to your ranked list.")
            if st.button("🔍  Scan for New Faucets", type="primary", use_container_width=True):
                with st.spinner("Crawling & scoring… this takes ~1–2 min"):
                    new = discover()
                if new:
                    st.success(f"Found {len(new)} new faucets!")
                    st.rerun()
                else:
                    st.info("No new faucets this scan — database is already fresh.")
            st.markdown("</div>", unsafe_allow_html=True)

        with right:
            st.markdown("<div class='hunter-card'>", unsafe_allow_html=True)
            st.markdown("<h3>🏆 Top-Ranked Faucets</h3>", unsafe_allow_html=True)
            top = ranked()[:15]
            if not top:
                st.caption("No faucets yet — run your first discovery scan. ⬅")
            for f in top:
                s = f["score"]
                tier = "score-high" if s >= 8 else "score-mid" if s >= 6 else "score-low"
                st.markdown(f"""
                <div class="faucet-row">
                    <div>
                        <a href="{f['url']}" target="_blank" style="color:#6db3ff;font-weight:600;">{f['url']}</a>
                        <div class="feed-meta">{f['coin']} · discovered {f['found']}</div>
                    </div>
                    <span class="faucet-score {tier}">{s}</span>
                </div>
                """, unsafe_allow_html=True)
            st.markdown("</div>", unsafe_allow_html=True)

    # ── TAB 3 · OPPORTUNITY FEED ──
    with tab_ideas:
        if st.button("🔄  Refresh Live Feed", type="primary"):
            with st.spinner("Pulling from CoinDesk, CryptoSlate, Decrypt…"):
                st.session_state.ideas = fetch_ideas()
        ideas = st.session_state.get("ideas", [])

        st.markdown("<div class='hunter-card'>", unsafe_allow_html=True)
        st.markdown("<h3>📡 Live Opportunity Radar</h3>", unsafe_allow_html=True)
        if ideas:
            for idea in ideas[:20]:
                st.markdown(f"""
                <div class="feed-item">
                    <a href="{idea['link']}" target="_blank">{idea['title']}</a>
                    <div class="feed-meta">
                        <span class="tag">{idea['source']}</span>
                        <span class="tag">heat {idea['heat']}</span>
                        {' '.join(f'<span class="tag">{m}</span>' for m in idea['matched'].split(', '))}
                    </div>
                </div>
                """, unsafe_allow_html=True)
        else:
            st.caption("Hit Refresh to pull the latest earning opportunities from around the web.")
        st.markdown("</div>", unsafe_allow_html=True)

        st.markdown("<div class='hunter-card'>", unsafe_allow_html=True)
        st.markdown("<h3>🎓  Verified Learn-2-Earn Programs</h3>", unsafe_allow_html=True)
        for name, url, kind, note in learn2earn_board():
            st.markdown(f"""
            <div class="feed-item" style="border-left-color:#8a7bff;">
                <a href="{url}" target="_blank">{name}</a>
                <div class="feed-meta"><span class="tag" style="background:rgba(138,123,255,.12);color:#a892ff;border-color:rgba(138,123,255,.25);">{kind}</span> {note}</div>
            </div>
            """, unsafe_allow_html=True)
        st.markdown("</div>", unsafe_allow_html=True)

    # ── TAB 4 · AGENT SWARM ──
    with tab_agents:
        caps = capabilities()

        st.markdown("<div class='hunter-card'>", unsafe_allow_html=True)
        st.markdown("<h3>🤖 Agent Swarm — Disposable Identity Engine</h3>", unsafe_allow_html=True)

        c1, c2, c3 = st.columns(3)
        c1.metric("Temp Mail", "✅ ON" if caps["temp_mail"] else "—")
        c2.metric("Captcha Solver", "✅ ON" if caps["captcha_solver"] else "off")
        c3.metric("Temp SMS", "✅ ON" if caps["temp_sms"] else "off")
        if not caps["captcha_solver"]:
            st.caption("Add TWOCAPTCHA_KEY to Secrets to enable automatic captcha solving.")
        if not caps["temp_sms"]:
            st.caption("Add FIVESIM_KEY to Secrets to enable phone verification.")
        st.caption("⚠️ Casinos ban multi-accounting in their ToS — one account per site is the safe play.")

        st.markdown("#### 🧪 Forge an identity (temp mail, live)")
        if st.button("⚡  Create Agent Identity", type="primary"):
            with st.spinner("Provisioning disposable inbox via mail.tm…"):
                try:
                    mail = TempMail()
                    email = mail.create()
                    st.session_state.agent_mail = (mail, email)
                except Exception as e:
                    st.error(f"Inbox creation failed: {e}")

        if "agent_mail" in st.session_state:
            mail, email = st.session_state.agent_mail
            st.success(f"Live inbox: `{email}`  \nAnything sent here appears below.")
            if st.button("📬  Check inbox (use as verification address on any site)"):
                r = mail.s.get(f"{MAILTM}/messages", timeout=15)
                msgs = r.json().get("hydra:member", []) if r.ok else []
                if msgs:
                    for m in msgs[:5]:
                        st.markdown(f"""
                        <div class="feed-item">
                            <b>{m.get('from', {}).get('address', '?')}</b> — {m.get('subject', '')}
                            <div class="feed-meta">{m.get('intro', '')[:120]}</div>
                        </div>""", unsafe_allow_html=True)
                else:
                    st.info("Inbox empty so far.")

        st.markdown("</div>", unsafe_allow_html=True)

        st.markdown("<div class='hunter-card'>", unsafe_allow_html=True)
        st.markdown("<h3>📜 Agent Run History</h3>", unsafe_allow_html=True)
        runs_log = load_log()["runs"]
        if not runs_log:
            st.caption("No agent runs yet. Browser-driven signups with captcha solving run "
                       "in your VM via `python cryptohunter.py vm <url>` — "
                       "API-based signups can be triggered via `api_signup()` once a target's "
                       "form endpoint is configured.")
        for run in runs_log[:20]:
            ok = "🟢" if run["ok"] else "🔴"
            st.markdown(f"""
            <div class="feed-item">
                {ok} <b>{run['target']}</b>
                <div class="feed-meta">{run['time']} · {run['detail'].get('email', '')}</div>
            </div>""", unsafe_allow_html=True)
        st.markdown("</div>", unsafe_allow_html=True)

    # ── TAB 5 · OVERSEER ──
    with tab_brain:
        try:
            b = brain()
            bus = _load(BUS_FILE, {"events": []})

            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Epochs", b["epochs"])
            c2.metric("Claims OK", b["results"]["claims_ok"])
            c3.metric("Claims Failed", b["results"]["claims_fail"])
            c4.metric("Faucets Known", b["results"]["new_faucets"])

            st.markdown("##### 🔗 Learned connection strengths (weights)")
            for k, w in sorted(b["weights"].items(), key=lambda x: -x[1]):
                st.progress(min(w / 3.0, 1.0), text=f"{k} — {round(w, 2)}")

            st.markdown("##### 🕯 Last epochs")
            for h in b["history"][:8]:
                acts = ", ".join(f"{a['action']}{'✅' if a.get('ok') or a.get('new') else ''}"
                                 for a in h["actions"]) or "idle"
                st.caption(f"Epoch {h['epoch']} · {h['time']} · {acts}")

            st.markdown("##### ⚡ Live event bus")
            for e in bus["events"][:15]:
                st.caption(f"{e['t']} · [{e['src']}] {e['type']} — {str(e['data'])[:100]}")
        except Exception as e:
            st.error(f"Overseer not awake yet: {e}")
            st.caption("Start it:  python cryptohunter.py brain --loop")

    st.markdown(
        "<div style='text-align:center;color:#5d6f94;font-size:12px;'>"
        "CryptoHunter v2.0 UNIFIED — Local & private · Your keys, your crypto · "
        "Built for autonomous acquisition</div>",
        unsafe_allow_html=True)


# ═══════════════════════════════════════════════════════════════════
#  SECTION 12 · ENTRY POINT
# ═══════════════════════════════════════════════════════════════════

# Dashboard renders when launched via `streamlit run cryptohunter.py`
if _in_streamlit():
    render_dashboard()


# CLI dispatch when launched via `python cryptohunter.py <command>`
if __name__ == "__main__" and len(sys.argv) > 1:
    cmd = sys.argv[1]
    if cmd == "claim":
        claim_cycle()
    elif cmd == "loop":
        auto_loop()
    elif cmd == "scan":
        new = discover()
        print(f"[scan] found {len(new)} new faucets")
    elif cmd == "watch":
        watch_wallets()
    elif cmd == "brain":
        if "--status" in sys.argv:
            brain_status()
        elif "--loop" in sys.argv:
            brain_live()
        else:
            print(json.dumps(epoch(superbrain="--superbrain" in sys.argv),
                             indent=2, default=str))
    elif cmd == "vm":
        if len(sys.argv) < 3:
            print("Usage: python cryptohunter.py vm https://site.com/signup")
            sys.exit(1)
        vm_signup(sys.argv[2])
    else:
        print(__doc__)
else:
    pass  # `python cryptohunter.py` with no args → use `streamlit run cryptohunter.py`
