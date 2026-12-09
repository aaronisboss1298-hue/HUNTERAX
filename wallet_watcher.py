"""Checks your vaulted addresses for actual received crypto. Run: python wallet_watcher.py"""
public_apis = {
    "BTC": "https://blockchain.info/q/getreceivedbyaddress/{addr}",
    "ETH": "https://eth.blockscout.com/api?module=account&action=balance&address={addr}",
}
def received(coin, addr):
    try:
        if coin == "BTC":
            return float(requests.get(public_apis["BTC"].format(addr=addr), timeout=15).text) / 1e8
        if coin == "ETH":
            r = requests.get(public_apis["ETH"].format(addr=addr), timeout=15).json()
            return int(r.get("result", 0)) / 1e18
    except Exception:
        return 0
if __name__ == "__main__":
    import requests, vault_manager
    for chain, a, lab in vault_manager.all_addresses():
        if chain in ("BTC",):
            print(f"BTC {a[:12]}…  received {received('BTC', a)}")
    for c, a, l in vault_manager.all_addresses():
        if c == "EVM":
            print(f"ETH {a[:12]}…  balance {received('ETH', a)}")
