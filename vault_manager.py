import json, os

VAULT = "my_addresses.json"
CHAINS = ["Ethereum", "Linea", "BASE", "Arbitrum", "BNB", "Optimism",
          "Polygon", "zkSync", "Avalanche", "Fantom", "Solana", "Bitcoin",
          "Litecoin", "Dogecoin", "Tron", "Cosmos", "Cardano"]

def load():
    if not os.path.exists(VAULT):
        return {"evm": [], "solana": [], "btc": [], "other": {}}
    with open(VAULT) as f:
        return json.load(f)

def save(v):
    with open(VAULT, "w") as f:
        json.dump(v, f, indent=2)

def validate(kind, addr):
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
    if kind in ("evm", "solana", "btc") and not validate(kind, addr):
        return False, f"Invalid {kind} address"
    v = load()
    if any(x["addr"] == addr.strip() for g in ("evm","solana","btc")
           for x in v.get(g, [])):
        return False, "Address already saved"
    if kind == "evm":
        v["evm"].append({"addr": addr.strip(), "label": label or chain})
    elif kind == "solana":
        v["solana"].append({"addr": addr.strip(), "label": label or chain})
    elif kind == "btc":
        v["btc"].append({"addr": addr.strip(), "label": label})
    else:
        v["other"].setdefault(chain, []).append({"addr": addr.strip(), "label": label})
    save(v)
    return True, f"Added {chain}"

def remove_address(addr):
    v = load()
    v["solana"] = [x for x in v["solana"] if x["addr"] != addr]
    v["btc"] = [x for x in v["btc"] if x["addr"] != addr]
    for chain in v.get("other", {}):
        v["other"][chain] = [x for x in v["other"][chain] if x["addr"] != addr]
    v["evm"] = [x for x in v["evm"] if x["addr"] != addr]
    save(v)

def all_addresses():
    v = load()
    out = [("EVM", x["addr"], x["label"]) for x in v["evm"]]
    out += [("Solana", x["addr"], x["label"]) for x in v["solana"]]
    out += [("Bitcoin", x["addr"], x["label"]) for x in v["btc"]]
    for chain, items in v.get("other", {}).items():
        out += [(chain, x["addr"], x["label"]) for x in items]
    return out

def count():
    return len(all_addresses())
