import os
import math
import time
import requests
from datetime import datetime, timezone

BASE = "https://api.dexscreener.com"

TRADE_SIZE = 3.0
MAX_POSITIONS = 3
STOP_LOSS = -0.10
TAKE_PROFIT = 0.20
SCAN_INTERVAL = 60

DB = os.getenv("SUPABASE_URL", "").rstrip("/")
KEY = os.getenv("SUPABASE_KEY", "")

HEADERS = {
    "apikey": KEY,
    "Content-Type": "application/json",
    "Prefer": "return=representation"
}

if KEY and not KEY.startswith("sb_secret_"):
    HEADERS["Authorization"] = "Bearer " + KEY


def utc():
    return datetime.now(timezone.utc).isoformat()


def number(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (ValueError, TypeError):
        return None


def get(url):
    r = requests.get(url, timeout=15)
    r.raise_for_status()
    return r.json()


def load_state():
    if not DB or not KEY:
        raise RuntimeError("Missing Supabase variables")

    r = requests.get(
        DB + "/rest/v1/bot_state",
        headers=HEADERS,
        params={"id": "eq.1", "select": "*"},
        timeout=15
    )

    r.raise_for_status()
    rows = r.json()

    if len(rows) != 1:
        raise ValueError("Missing state")

    d = rows[0]

    positions = d["positions"]

    if positions == []:
        positions = {}

    if not isinstance(positions, dict):
        raise ValueError("Invalid positions")

    return {
        "balance": float(d["balance"]),
        "running": d["running"],
        "cycles": d["cycles"],
        "positions": positions,
        "history": d["history"],
        "logs": d["scan_log"],
        "updated_at": d["updated_at"]
    }


def save_state(a):
    payload = {
        "balance": a["balance"],
        "running": a["running"],
        "cycles": a["cycles"],
        "positions": a["positions"],
        "history": a["history"],
        "scan_log": a["logs"][-200:],
        "updated_at": utc()
    }

    r = requests.patch(
        DB + "/rest/v1/bot_state",
        headers=HEADERS,
        params={
            "id": "eq.1",
            "updated_at": "eq." + a["updated_at"]
        },
        json=payload,
        timeout=15
    )

    r.raise_for_status()
    rows = r.json()

    if len(rows) != 1:
        raise RuntimeError("State conflict")

    a["updated_at"] = rows[0]["updated_at"]


def scan():
    profiles = get(
        BASE + "/token-profiles/latest/v1"
    )

    return list(dict.fromkeys(
        t["tokenAddress"]
        for t in profiles
        if t.get("chainId") == "solana"
        and t.get("tokenAddress")
    ))[:8]


def market(address, pair=None):
    try:
        pairs = get(
            BASE + "/token-pairs/v1/solana/" + address
        )

        pairs = [
            p for p in pairs
            if p.get("baseToken", {}).get("address") == address
        ]

        if pair:
            pairs = [
                p for p in pairs
                if p.get("pairAddress") == pair
            ]

        if not pairs:
            return None

        p = max(
            pairs,
            key=lambda p: number(
                (p.get("liquidity") or {}).get("usd")
            ) or 0
        )

        tx = (p.get("txns") or {}).get("h1") or {}

        return {
            "address": address,
            "pair": p.get("pairAddress"),
            "token": p["baseToken"]["symbol"],
            "price": number(p.get("priceUsd")),
            "liq": number(
                (p.get("liquidity") or {}).get("usd")
            ),
            "vol": number(
                (p.get("volume") or {}).get("h24")
            ),
            "change": number(
                (p.get("priceChange") or {}).get("h1")
            ),
            "buys": number(tx.get("buys")),
            "sells": number(tx.get("sells"))
        }

    except Exception:
        return None


def risk(address):
    try:
        r = get(
            "https://api.rugcheck.xyz/v1/tokens/"
            + address + "/report/summary"
        )

        score = number(r.get("score_normalised"))
        risks = r.get("risks")

        if r.get("rugged") is True:
            return "BLOCK"

        if score is None or not isinstance(risks, list):
            return "UNKNOWN"

        if any(
            str(x.get("level", "")).lower() == "danger"
            for x in risks
        ):
            return "BLOCK"

        return "PASS" if score <= 20 else "BLOCK"

    except Exception:
        return "UNKNOWN"


def holders(address):
    try:
        r = get(
            "https://api.rugcheck.xyz/v1/tokens/"
            + address + "/report"
        )

        rows = r.get("topHolders")

        if not isinstance(rows, list) or len(rows) < 10:
            return "UNKNOWN"

        vals = [
            number(x.get("pct"))
            for x in rows[:10]
        ]

        if any(
            v is None or v < 0 or v > 100
            for v in vals
        ):
            return "UNKNOWN"

        if sum(vals) > 100.01:
            return "UNKNOWN"

        if max(vals) <= 15 and sum(vals) <= 40:
            return "PASS"

        return "BLOCK"

    except Exception:
        return "UNKNOWN"


def check(v, fn):
    if v is None:
        return "UNKNOWN"

    return "PASS" if fn(v) else "BLOCK"


def agents(c, a):
    return {
        "Scanner": check(
            c["price"], lambda x: x > 0
        ),
        "Liquidity": check(
            c["liq"], lambda x: x >= 20000
        ),
        "RugCheck": risk(c["address"]),
        "Holders": holders(c["address"]),
        "Volume": check(
            c["vol"], lambda x: x >= 10000
        ),
        "Momentum": check(
            c["change"], lambda x: 0 < x < 30
        ),
        "Buy pressure": check(
            c["buys"] if c["sells"] is not None else None,
            lambda x: x > c["sells"]
        ),
        "Whales": "UNKNOWN",
        "Social": "UNKNOWN",
        "Sizer": (
            "PASS"
            if a["balance"] >= TRADE_SIZE
            else "BLOCK"
        )
    }


def eligible(g):
    required = [
        "Scanner",
        "Liquidity",
        "RugCheck",
        "Holders",
        "Volume",
        "Momentum",
        "Buy pressure",
        "Sizer"
    ]

    return all(g.get(k) == "PASS" for k in required)


def valid_price(c):
    return bool(
        c
        and c.get("price") is not None
        and c["price"] > 0
        and c.get("pair")
    )


def buy(a, c):
    k = c["address"]

    if not valid_price(c):
        return False

    if k in a["positions"]:
        return False

    if len(a["positions"]) >= MAX_POSITIONS:
        return False

    if a["balance"] < TRADE_SIZE:
        return False

    a["positions"][k] = {
        "token": c["token"],
        "qty": TRADE_SIZE * 0.99 / (c["price"] * 1.01),
        "cost": TRADE_SIZE,
        "pair": c["pair"]
    }

    a["balance"] -= TRADE_SIZE

    return True


def sell(a, k, c, reason):
    if k not in a["positions"]:
        return False

    if not valid_price(c):
        return False

    p = a["positions"][k]

    if c["pair"] != p["pair"]:
        return False

    value = p["qty"] * c["price"] * 0.99 * 0.99

    a["positions"].pop(k)
    a["balance"] += value

    a["history"].append({
        "token": p["token"],
        "pnl": round(value - p["cost"], 4),
        "reason": reason,
        "time": utc()
    })

    return True


def run_cycle():
    a = load_state()

    if not a["running"]:
        return "STOP"

    if a["logs"]:
        try:
            last = datetime.fromisoformat(
                a["logs"][-1]["UTC"]
            ).timestamp()

            if time.time() - last < 55:
                return "WAIT"

        except (ValueError, TypeError, KeyError):
            pass

    a["cycles"] += 1

    passed = 0
    opened = 0
    closed = 0
    scanned = 0
    scan_error = False

    for k, p in list(a["positions"].items()):
        c = market(k, p["pair"])

        if not valid_price(c):
            continue

        ret = (
            p["qty"] * c["price"] * 0.99 * 0.99
            / p["cost"] - 1
        )

        if ret <= STOP_LOSS:
            if sell(a, k, c, "Stop loss"):
                closed += 1

        elif ret >= TAKE_PROFIT:
            if sell(a, k, c, "Take profit"):
                closed += 1

    try:
        addresses = scan()
    except Exception:
        addresses = []
        scan_error = True

    for k in addresses:
        c = market(k)

        if not valid_price(c):
            continue

        scanned += 1

        g = agents(c, a)

        if eligible(g):
            passed += 1

            if buy(a, c):
                opened += 1

    a["logs"].append({
        "UTC": utc(),
        "Tokens": scanned,
        "Passed": passed,
        "Buys": opened,
        "Sells": closed,
        "Status": "SCAN ERROR" if scan_error else "OK"
    })

    save_state(a)

    return {
        "cycles": a["cycles"],
        "scanned": scanned,
        "passed": passed,
        "opened": opened,
        "closed": closed,
        "balance": a["balance"]
    }
