"""
AutoHunter — autonomous faucet claimer + opportunity enactor.
Run:  python auto_hunter.py            (claims once, exits)
      python auto_hunter.py --loop     (runs forever: claim every CLAIM_EVERY min,
                                        rediscovery every SCAN_EVERY hours)

Requirements (already installed if you did the VM setup):
    requests playwright
Optional:
    TWOCAPTCHA_KEY env var — auto image-captcha solving (near-mandatory for autonomy)
"""
import os, sys, time, json, random
import requests
from playwright.sync_api import sync_playwright
import faucet_finder
import agent_swarm

INTERVALS = {"CLAIM_EVERY_MIN": 60, "SCAN_EVERY_HOURS": 12}  # tune to taste
TWOCAPTCHA_KEY = os.environ.get("TWOCAPTCHA_KEY", "")
LOG_FILE = "agent_log.json"

def load_targets():
    """Enabled faucets = everything scored >= MIN_SCORE in our local DB."""
    db = faucet_finder.load_db()
    min_score = 6
    return [f for f in db["faucets"] if f["score"] >= min_score]

# ---------- captcha ----------
def solve_image_captcha(image_bytes):
    if not TWOCAPTCHA_KEY:
        return None
    import base64
    r = requests.post("https://2captcha.com/in.php",
                      data={"method": "base64", "key": TWOCAPTCHA_KEY,
                            "body": base64.b64encode(image_bytes).decode(),
                            "json": 1}, timeout=30).json()
    if r.get("status") != 1:
        return None
    cid = r["request"]
    for _ in range(24):
        time.sleep(5)
        res = requests.get(f"https://2captcha.com/res.php?key={TWOCAPTCHA_KEY}"
                           f"&action=get&id={cid}&json=1", timeout=15).json()
        if res.get("status") == 1:
            return res["request"]
    return None

def pick_address():
    """Grab one EVM address from the vault (faucets mostly pay EVM/BTC)."""
    import vault_manager
    addrs = [a for c, a, l in vault_manager.all_addresses() if c == "EVM"]
    btc  = [a for c, a, l in vault_manager.all_addresses() if c == "BTC"]
    return (addrs + btc) or None

# ---------- the generic claimer ----------
def claim_faucet(page, url, my_address):
    """Try the common faucet shape: address box + claim/roll button + captcha."""
    result = {"ok": False, "detail": {}}
    try:
        page.goto(url, timeout=30000)
        page.wait_for_load_state("domcontentloaded")

        # 1) find address-ish input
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
        for ch in my_address:                       # human-ish typing
            addr_box.type(ch, delay=random.randint(20, 80))

        # 2) image captcha?
        cap_img = page.locator("img[src*='captcha'], img[id*='captcha'], img[alt*='captcha']")
        if cap_img.count() and TWOCAPTCHA_KEY:
            answer = solve_image_captcha(cap_img.first.screenshot())
            if answer:
                for sel in ["input[name*='captcha' i]", "input[id*='captcha' i]",
                            "input[placeholder*='captcha' i]"]:
                    box = page.locator(sel)
                    if box.count():
                        box.first.fill(answer)
                        break

        # 3) click whichever claim button exists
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

# ---------- logging (same format the dashboard reads) ----------
def log_run(target, result):
    log = agent_swarm.load_log()
    log["runs"] = ([{"target": target,
                     "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                     "ok": result.get("ok", False), "detail": result}] + log["runs"])[:100]
    json.dump(log, open(LOG_FILE, "w"), indent=2)

# ---------- main cycles ----------
def claim_cycle():
    addr = pick_address()
    if not addr:
        print("[hunter] vault empty — add an address in the dashboard first"); return
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
            viewport={"width": 1280, "height": 800})
        for f in load_targets():
            r = claim_faucet(ctx.new_page(), f["url"], addr)
            why = r["detail"].get("reason", "")
            print(f"  {'✔' if r['ok'] else '✖'} {f['url']}  {why}")
            log_run(f, r)
            time.sleep(random.uniform(8, 20))       # be polite, look human
        browser.close()

def scan_cycle():
    print("[hunter] discovery scan…")
    new = faucet_finder.discover()
    print(f"[hunter] {len(new)} new faucets")

if __name__ == "__main__":
    loop = "--loop" in sys.argv
    if not loop:
        claim_cycle(); sys.exit(0)
    last_scan = 0
    while True:
        try:
            claim_cycle()
            if time.time() - last_scan > INTERVALS["SCAN_EVERY_HOURS"] * 3600:
                scan_cycle(); last_scan = time.time()
        except Exception as e:
            print(f"[hunter] cycle error: {e}")
        time.sleep(INTERVALS["CLAIM_EVERY_MIN"] * 60)
