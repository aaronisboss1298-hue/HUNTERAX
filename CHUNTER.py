import streamlit as st
import time
import agent_swarm
from vault_manager import (add_address, all_addresses, remove_address,
                            CHAINS, count)
from faucet_finder import discover, ranked, load_db
from idea_feed import fetch_ideas, learn2earn_board

st.set_page_config(
    page_title="CryptoHunter",
    page_icon="🪙",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ═════════════════════════════════════════════
# SEED VAULT ON FIRST RUN (replaces old setup script)
# ═════════════════════════════════════════════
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

# ═════════════════════════════════════════════
# GLOBAL CUSTOM CSS — professional dark fintech look
# ═════════════════════════════════════════════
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

# ═════════════════════════════════════════════
# HEADER
# ═════════════════════════════════════════════
st.markdown("""
<div class="hunter-hero">
    <div>
        <h1>🪙 CryptoHunter</h1>
        <p>Autonomous free-crypto command center · faucet discovery · airdrop signals · opportunity feed</p>
    </div>
    <div class="hunter-badge">● SYSTEM ONLINE</div>
</div>
""", unsafe_allow_html=True)

# ═════════════════════════════════════════════
# SIDEBAR — status dashboard
# ═════════════════════════════════════════════
with st.sidebar:
    st.markdown("### 📊 System Status")
    db = load_db()
    st.metric("Tracked addresses", count())
    st.metric("Known faucets", len(db["faucets"]))
    last = db["last_scan"]
    st.caption(f"Last faucet scan:\n"
               f"{time.strftime('%b %d, %Y — %H:%M', time.localtime(last)) if last else 'never'}")
    st.divider()
    st.caption("ℹ️ Background auto-scan (cron) only runs on a local machine — "
               "on the cloud, use the Scan button in the Faucet tab.")
    st.divider()
    st.caption("v1.1 · Built for autonomous acquisition")

# ═════════════════════════════════════════════
# TOP STAT ROW
# ═════════════════════════════════════════════
addrs = all_addresses()
db = load_db()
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

# ═════════════════════════════════════════════
# MAIN TABS
# ═════════════════════════════════════════════
tab_vault, tab_faucet, tab_ideas, tab_agents, tab_brain = st.tabs(
    ["📇  Wallet Vault", "🚰  Faucet Discovery", "💡  Opportunity Feed",
     "🤖  Agent Swarm", "🧠  Overseer"])


# ───────────────────────────────────────────
# TAB 1 · WALLET VAULT
# ───────────────────────────────────────────
def coin_class(chain):
    if chain == "EVM": return "coin-evm"
    if chain == "Solana": return "coin-solana"
    if chain == "Bitcoin": return "coin-btc"
    return "coin-other"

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

# ───────────────────────────────────────────
# TAB 2 · FAUCET DISCOVERY
# ───────────────────────────────────────────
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

# ───────────────────────────────────────────
# TAB 3 · OPPORTUNITY FEED
# ───────────────────────────────────────────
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
    # ───────────────────────────────────────────
# TAB 4 · AGENT SWARM
# ───────────────────────────────────────────
with tab_agents:
    caps = agent_swarm.capabilities()

    st.markdown("<div class='hunter-card'>", unsafe_allow_html=True)
    st.markdown("<h3>🤖 Agent Swarm — Disposable Identity Engine</h3>", unsafe_allow_html=True)

    c1, c2, c3 = st.columns(3)
    c1.metric("Temp Mail", "✅ ON" if caps["temp_mail"] else "—")
    c2.metric("Captcha Solver", "✅ ON" if caps["captcha_solver"] else "off")
    c3.metric("Temp SMS", "✅ ON" if caps["temp_sms"] else "off")
    if not caps["captcha_solver"]:
        st.caption("Add TWOCAPTCHA_KEY to Secrets to enable automatic captcha solving in the VM runner.")
    if not caps["temp_sms"]:
        st.caption("Add FIVESIM_KEY to Secrets to enable phone verification.")
    st.caption("⚠4 Casinos ban multi-accounting in their ToS — one account per site is the safe play. Choose targets wisely.")

    # ── Demo: forge a disposable identity + live inbox ──
    st.markdown("#### 🧪 Forge an identity (temp mail, live)")
    if st.button("⚡  Create Agent Identity", type="primary"):
        with st.spinner("Provisioning disposable inbox via mail.tm…"):
            try:
                mail = agent_swarm.TempMail()
                email = mail.create()
                st.session_state.agent_mail = (mail, email)
            except Exception as e:
                st.error(f"Inbox creation failed: {e}")

    if "agent_mail" in st.session_state:
        mail, email = st.session_state.agent_mail
        st.success(f"Live inbox: `{email}`  \nAnything sent here appears below.")
        if st.button("📬  Check inbox (use as verification address on any site)"):
            r = mail.s.get(f"{agent_swarm.MAILTM}/messages", timeout=15)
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

    # ── Run log ──
    st.markdown("<div class='hunter-card'>", unsafe_allow_html=True)
    st.markdown("<h3>📜 Agent Run History</h3>", unsafe_allow_html=True)
    runs_log = agent_swarm.load_log()["runs"]
    if not runs_log:
        st.caption("No agent runs yet. Browser-driven signups with captcha solving run in your VM via `vm_runner.py` — see the repo README. API-based signups can be triggered here once a target's form-endpoint is configured.")
    for run in runs_log[:20]:
        ok = "🟢" if run["ok"] else "🔴"
        st.markdown(f"""
        <div class="feed-item">
            {ok} <b>{run['target']}</b>
            <div class="feed-meta">{run['time']} · {run['detail'].get('email', '')}</div>
        </div>""", unsafe_allow_html=True)
    st.markdown("</div>", unsafe_allow_html=True)
# ───────────────────────────────────────────
# TAB 5 · OVERSEER (the neural core)
# ───────────────────────────────────────────
with tab_brain:
    try:
        import overseer
        b = overseer.brain()
        bus = overseer._load(overseer.BUS_FILE, {"events": []})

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
        st.caption("Start it in the VM:  python overseer.py --loop")


st.markdown(
    "<div style='text-align:center;color:#5d6f94;font-size:12px;'>"
    "CryptoHunter v1.1 — Local & private · Your keys, your crypto · Built for autonomous acquisition</div>",
    unsafe_allow_html=True)
