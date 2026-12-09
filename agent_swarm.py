"""
Agent Swarm — disposable identity engine + account agent framework.

Cloud side: builds identities (temp mail via mail.tm), waits for
verification links, logs every run. Browser/captcha work happens in
the local VM via vm_runner.py.

Optional (via Streamlit secrets or env vars):
  TWOCAPTCHA_KEY   — image/bitcoin-click captchas solved automatically
  FIVESIM_KEY      — real temp SMS numbers for phone verification
"""
import os
import requests
import time
import random
import string
import json
import streamlit as st

MAILTM = "https://api.mail.tm"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}


def _cfg(key):
    try:
        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass
    return os.environ.get(key, "")


# ══════════════════════════════════════════════
# IDENTITY GENERATOR
# ══════════════════════════════════════════════
FIRST = ["alex", "jordan", "sam", "casey", "riley", "morgan", "avery", "quinn",
         "liam", "noah", "mia", "zoe", "eric", "dylan", "kai", "leo"]
LAST = ["smith", "jones", "brown", "davis", "wilson", "moore", "taylor",
        "clark", "lewis", "walker", "young", "king", "scott", "green"]


def make_identity():
    first = random.choice(FIRST)
    last = random.choice(LAST)
    n = random.randint(10, 999)
    user = f"{first}.{last}{n}@{random.randint(1,999)}"
    return {
        "first_name": first.capitalize(),
        "last_name": last.capitalize(),
        "username": f"{first}{last}{n}",
        "password": "".join(random.choices(string.ascii_letters + string.digits + "!@#$%", k=16)),
    }


# ══════════════════════════════════════════════
# TEMP MAIL (mail.tm — free, no API key)
# ══════════════════════════════════════════════
class TempMail:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers.update(UA)
        self.token = None
        self.address = None
        self.account_id = None

    def create(self):
        # get an available domain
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
                        import re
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


# ══════════════════════════════════════════════
# API FORM SIGNUP AGENT (no browser needed)
# For sites with plain JSON/FORM signup endpoints
# ══════════════════════════════════════════════
def api_signup(target_url, field_map, extra_headers=None):
    """
    target_url : the signup POST endpoint
    field_map  : dict of form-field-name -> value (use "{email}" "{username}" "{password}" placeholders)
    """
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

    # if there's a verification email, wait for the link and GET it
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


# ══════════════════════════════════════════════
# AGENT RUN LOG (persists to local file; keeps last 100 runs)
# ══════════════════════════════════════════════
LOG_FILE = "agent_log.json"


def load_log():
    try:
        if os.path.exists(LOG_FILE):
            return json.load(open(LOG_FILE))
    except Exception:
        pass
    return {"runs": []}


def log_run(target, result):
    log = load_log()
    entry = {"target": target, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
             "ok": result.get("ok", False), "detail": result}
    log["runs"] = ([entry] + log["runs"])[:100]
    try:
        json.dump(log, open(LOG_FILE, "w"), indent=2)
    except Exception:
        pass


def capabilities():
    return {
        "temp_mail": True,                     # mail.tm, always available
        "captcha_solver": bool(_cfg("TWOCAPTCHA_KEY")),
        "temp_sms": bool(_cfg("FIVESIM_KEY")),
    }
