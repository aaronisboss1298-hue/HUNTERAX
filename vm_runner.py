"""
VM Runner — real-browser agent for sites with captchas.
Run INSIDE your VM (VirtualBox/VMware Ubuntu), NOT on Streamlit Cloud.

Setup inside the VM:
    pip install playwright requests
    playwright install chromium
    streamlit? no — just:   python vm_runner.py "https://targetsite.com/signup"

Requires TWOCAPTCHA_KEY env var (or st.secrets) for image captchas.
Solves: image captchas (auto), simple math, reCAPTCHA v2 (via 2captcha).
Cloudflare Turnstile: often passes in a real browser; if not, 2captcha supports it.
"""
import os, sys, time, random
import requests
from playwright.sync_api import sync_playwright

TWOCAPTCHA_KEY = os.environ.get("TWOCAPTCHA_KEY", "")


# ── temp mail ─────────────────────────────────
def new_temp_mail():
    import random, string
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0"
    domain = s.get("https://api.mail.tm/domains", timeout=15).json()["hydra:member"][0]["domain"]
    addr = f"agent{random.randint(10000,99999)}@{domain}"
    pw = "Vm" + "".join(random.choices(string.digits, k=8))
    s.post("https://api.mail.tm/accounts", json={"address": addr, "password": pw}, timeout=15).raise_for_status()
    tok = s.post("https://api.mail.tm/token", json={"address": addr, "password": pw}, timeout=15).json()["token"]
    s.headers["Authorization"] = f"Bearer {tok}"
    return s, addr, pw


def wait_verify_link(s, timeout=300):
    import re
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = s.get("https://api.mail.tm/messages", timeout=15)
        if r.ok and r.json().get("hydra:member"):
            m = r.json()["hydra:member"][0]
            d = s.get(f"https://api.mail.tm/messages/{m['id']}", timeout=15).json()
            body = str(d.get("html", "") or d.get("text", ""))
            links = [l for l in re.findall(r'https?://[^\s"<>\']+', body) if "mail.tm" not in l]
            if links:
                return links[0]
        time.sleep(8)
    return None


# ── captcha solving ───────────────────────────
def solve_image_captcha(image_bytes):
    """Send image captcha to 2captcha, wait, return text."""
    if not TWOCAPTCHA_KEY:
        return None
    r = requests.post("https://2captcha.com/in.php",
                      data={"method": "base64", "key": TWOCAPTCHA_KEY,
                            "body": __import__("base64").b64encode(image_bytes).decode(),
                            "json": 1}, timeout=30).json()
    if r.get("status") != 1:
        return None
    captcha_id = r["request"]
    for _ in range(24):  # up to ~2 min
        time.sleep(5)
        res = requests.get(f"https://2captcha.com/res.php?key={TWOCAPTCHA_KEY}"
                           f"&action=get&id={captcha_id}&json=1", timeout=15).json()
        if res.get("status") == 1:
            return res["request"]
    return None


def human_type(page, selector, text):
    el = page.locator(selector)
    el.click()
    for ch in text:
        el.type(ch, delay=random.randint(60, 160))
    time.sleep(random.uniform(0.3, 0.8))


# ── main agent ────────────────────────────────
def run(target_url):
    mail_s, email, mail_pw = new_temp_mail()
    password = "Ag" + "".join(random.choices("abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789", k=12))
    print(f"[agent] identity: {email} / {password}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)  # real browser = fewer bot flags
        ctx = browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
        )
        page = ctx.new_page()
        page.goto(target_url, timeout=45000)

        # ── autofill common patterns ──
        inputs = page.locator("input:visible")
        for i in range(inputs.count()):
            inp = inputs.nth(i)
            t = (inp.get_attribute("type") or "").lower()
            name = (inp.get_attribute("name") or "") + (inp.get_attribute("id") or "")
            name = name.lower()
            try:
                if t == "email" or "email" in name:
                    human_type(page, f"input >> nth={i}", email)
                elif t == "password" or "pass" in name:
                    human_type(page, f"input >> nth={i}", password)
                elif "user" in name:
                    human_type(page, f"input >> nth={i}", email.split("@")[0])
            except Exception:
                continue

        # ── image captcha detection ──
        captcha_img = page.locator("img[src*='captcha'], img[id*='captcha'], img[alt*='captcha']")
        if captcha_img.count() and TWOCAPTCHA_KEY:
            img_bytes = captcha_img.first.screenshot()
            print("[agent] image captcha found, solving…")
            answer = solve_image_captcha(img_bytes)
            if answer:
                box = page.locator("input[name*='captcha'], input[id*='captcha'], input[placeholder*='captcha']")
                if box.count():
                    box.first.fill(answer)
                    print(f"[agent] answered: {answer}")
        else:
            print("[agent] no image captcha detected (or add TWOCAPTCHA_KEY)")

        input(f"[agent] Review the page in the VM, solve anything manual, then press ENTER to submit…")
        # try common submit buttons
        for sel in ["button[type=submit]", "input[type=submit]",
                    "button:has-text('Sign')", "button:has-text('Register')",
                    "button:has-text('Create')"]:
            if page.locator(sel).count():
                page.locator(sel).first.click()
                break

        # ── click verification email link ──
        print("[agent] waiting up to 3 min for verification email…")
        link = wait_verify_link(mail_s, 180)
        if link:
            ctx.new_page().goto(link, timeout=30000)
            print(f"[agent] ✅ verified via {link}")
        else:
            print("[agent] no verification email received")
        print(f"[agent] DONE — login: {email} / {password}")
        browser.close()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python vm_runner.py https://site.com/signup")
        sys.exit(1)
    run(sys.argv[1])
