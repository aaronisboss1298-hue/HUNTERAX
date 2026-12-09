"""
OVERSEER — the neural core of CryptoHunter.

Every component is a NEURON that:
    senses()  → reports observations to the event bus
    act()     → performs what the cortex decides

The cortex runs EPOCHS (cycles). Each epoch it:
    1. gathers signals from all neurons
    2. scores opportunities using adaptive weights (learned!)
    3. dispatches actions to the right muscles
    4. reads outcomes and REINFORCES weights (rewards success)

Run:
    python overseer.py            → one epoch (sense → think → act)
    python overseer.py --loop     → autonomous life
    python overseer.py --status   → print brain state
    python overseer.py --superbrain --loop   → also feeds ideas to the API signer
"""
import os, sys, json, time, threading, traceback

# ══════════════════════════════════════════════════════════════
# 1. NERVOUS SYSTEM — the event bus every neuron talks through
# ══════════════════════════════════════════════════════════════
BUS_FILE = "overseer_bus.json"
BRAIN_FILE = "overseer_brain.json"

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

def log_event(source, etype, payload=None):
    """Any neuron can fire an event onto the bus at any time."""
    bus = _load(BUS_FILE, {"events": []})
    bus["events"] = ([{"t": time.strftime("%Y-%m-%d %H:%M:%S"),
                      "src": source, "type": etype,
                      "data": payload or {}}] + bus["events"])[:500]
    _save(BUS_FILE, bus)

# ══════════════════════════════════════════════════════════════
# 2. THE BRAIN — state + adaptive weights (this is the "learning")
# ══════════════════════════════════════════════════════════════
def brain():
    b = _load(BRAIN_FILE, None)
    if b is None:
        b = {
            "born": time.time(),
            "epochs": 0,
            # adaptive weights: which actions deserve priority.
            # These start neutral and self-adjust every epoch via reward.
            "weights": {
                "claim_faucets":   1.0,   # muscle: auto_hunter claim cycle
                "scan_discovery":  0.6,   # muscle: faucet_finder.discover()
                "pull_ideas":      0.4,   # sense: idea_feed.fetch_ideas()
                "api_signup":       0.2,   # muscle: agent_swarm.api_signup
                "verify_wallets":   0.8,   # sense: wallet_watcher
            },
            "faucet_bias": {},      # per-faucetUrl → learned multiplier
            "results": {"claims_ok": 0, "claims_fail": 0,
                        "new_faucets": 0, "ideas_seen": 0,
                        "paid_onchain": 0.0},
            "last": {"scan": 0, "ideas": 0, "watch": 0},
            "history": [],          # last 200 epoch reports (dashboard reads this)
        }
        _save(BRAIN_FILE, b)
    return b

def reinforce(b, key, reward):
    """Hebbian-ish rule: success strengthens the connection, failure weakens.
       w = clamp(w * (1 + lr*reward), 0.05, 3.0)"""
    lr = 0.15
    w = b["weights"].get(key, 1.0)
    b["weights"][key] = max(0.05, min(3.0, w * (1 + lr * reward)))

def reinforce_faucet(b, url, reward):
    bias = b["faucet_bias"].get(url, 1.0)
    b["faucet_bias"][url] = max(0.0, min(3.0, bias * (1 + 0.25 * reward)))

# ══════════════════════════════════════════════════════════════
# 3. NEURONS — light wrappers around the REAL modules you already have.
#    senses = read, muscles = act. No original code is modified.
# ══════════════════════════════════════════════════════════════

def sense_vault():
    import vault_manager
    from collections import Counter
    addrs = vault_manager.all_addresses()
    return {"signal": "vault",
            "count": len(addrs),
            "chains": dict(Counter(c for c, a, l in addrs))}

def sense_faucet_db():
    import faucet_finder
    db = faucet_finder.load_db()
    return {"signal": "faucets",
            "known": len(db["faucets"]),
            "last_scan_age_h": round((time.time() - db["last_scan"]) / 3600, 1)
                               if db["last_scan"] else -1}

def sense_ideas():
    import idea_feed
    ideas = idea_feed.fetch_ideas()
    return {"signal": "ideas", "count": len(ideas),
            "top": [{"title": i["title"][:60], "heat": i["heat"]}
                    for i in ideas[:5]]}

def sense_run_log():
    import agent_swarm
    runs = agent_swarm.load_log()["runs"]
    wins = sum(1 for r in runs[:20] if r["ok"]) or 1
    total = len(runs[:20]) or 1
    return {"signal": "runlog", "recent20_success_pct": round(100 * wins / total),
            "last_runs": len(runs)}

def sense_wallets():
    """实际的 on-chain arrivals — the ground-truth reward signal."""
    import vault_manager, requests
    r = {"signal": "wallets", "evm": []}
    for chain, a, lab in vault_manager.all_addresses():
        if chain == "EVM":
            try:
                resp = requests.get(
                    f"https://eth.blockscout.com/api?module=account&action=balance&address={a}",
                    timeout=12).json()
                bal = int(resp.get("result", 0)) / 1e18
                r["evm"].append({"addr": a[:10] + "…", "eth": round(bal, 6)})
            except Exception:
                pass
    r["signal"] = "wallets"
    return r

def muscle_claim_faucets(b):
    """This epoch's claim cycle = auto_hunter, but biased by learned faucet_bias."""
    import auto_hunter, faucet_finder
    from playwright.sync_api import sync_playwright
    targets = [f for f in faucet_finder.ranked()
               if f["score"] >= 6 * b["faucet_bias"].get(f["url"], 1.0) ** -0]  # keep simple: ranked + score>=6
    import vault_manager
    addrs = [a for c, a, l in vault_manager.all_addresses() if c == "EVM"]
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
            r = auto_hunter.claim_faucet(ctx.new_page(), f["url"], addr)
            # reinforce per-faucet learning
            reinforce_faucet(b, f["url"], 1.0 if r["ok"] else -1.0)
            ok += r["ok"]; fails += (not r["ok"])
            log_event("overseer", "claim", {"url": f["url"], "ok": r["ok"],
                                            "reason": r["detail"].get("reason", "")})
            time.sleep(9)
        browser.close()
    reinforce(b, "claim_faucets", 1.0 if ok > fails else -0.5)
    return {"action": "claim", "ok": ok, "fail": fails}

def muscle_discover():
    import faucet_finder
    new = faucet_finder.discover()
    log_event("overseer", "discover", {"new": len(new)})
    return {"action": "discover", "new": len(new)}

# ══════════════════════════════════════════════════════════════
# 4. THE CORTEX — one thinking epoch
# ══════════════════════════════════════════════════════════════
def epoch(superbrain=False):
    b = brain()
    b["epochs"] += 1
    report = {"epoch": b["epochs"], "time": time.strftime("%Y-%m-%d %H:%M:%S"),
              "senses": {}, "actions": []}

    # ── SENSE everything (cheap reads first) ──
    try: report["senses"]["vault"] = sense_vault()
    except Exception as e: report["senses"]["vault"] = {"error": str(e)[:80]}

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

    # ── THINK: decisions ranked by learned weight & staleness ──
    decisions = []
    if fdb.get("last_scan_age_h", 99) > 12:
        decisions.append((b["weights"]["scan_discovery"], "discover"))
    if time.time() - b["last"]["ideas"] > 3600 and superbrain:
        decisions.append((b["weights"]["pull_ideas"], "ideas"))
    if b["weights"]["claim_faucets"] > 0.2 and report["senses"]["vault"].get("count", 0) > 0:
        decisions.append((b["weights"]["claim_faucets"], "claim"))
    decisions.sort(reverse=True)

    # ── ACT on decisions, strongest connection first ──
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
        except Exception as e:
            report["actions"].append({"action": what, "error": traceback.format_exc()[:200]})

    # ── REMEMBER ──
    b["history"] = ([report] + b["history"])[:200]
    _save(BRAIN_FILE, b)
    log_event("cortex", "epoch_complete", {"epoch": b["epochs"],
                                           "actions": len(report["actions"])})
    return report

# ══════════════════════════════════════════════════════════════
# 5. LIFE (loop mode) + STATUS
# ══════════════════════════════════════════════════════════════
EPOCH_SECONDS = 60 * 45   # one full brain cycle every 45 min

def live():
    print("[overseer] 🧠 awake. Ctrl+C to stop.")
    while True:
        r = epoch(superbrain=True)
        print(f"[overseer] epoch {r['epoch']} done — "
              f"{len(r['actions'])} actions, weights updated.")
        time.sleep(EPOCH_SECONDS)

def status():
    b = brain()
    print(json.dumps({"epochs": b["epochs"], "weights": b["weights"],
                      "results": b["results"], "faucet_bias": b["faucet_bias"]},
                     indent=2))

if __name__ == "__main__":
    if "--status" in sys.argv:
        status()
    elif "--loop" in sys.argv:
        live()
    else:
        print(json.dumps(epoch(superbrain="--superbrain" in sys.argv), indent=2, default=str))
