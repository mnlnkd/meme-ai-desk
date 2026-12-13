
import os
import streamlit as st
import requests
import pandas as pd
import math
import time
from datetime import datetime, timezone

st.set_page_config(
    page_title="Meme AI Desk v0.4",
    page_icon="🤖",
    layout="wide"
)

st.markdown("""
<style>
.stApp {background:#0b1120}
[data-testid="stAppViewContainer"] {color:#e2e8f0}
h1,h2,h3,[data-testid="stMetricValue"],
[data-testid="stMetricLabel"] {
color:#e2e8f0!important}
.stButton button {
background:#1e293b;
color:#f8fafc;
border:1px solid #64748b}
.stButton button p {color:#f8fafc!important}
</style>
""", unsafe_allow_html=True)

BASE = "https://api.dexscreener.com"

# SUPABASE / RAILWAY / STREAMLIT

def get_secret(name):
    value = os.getenv(name)
    if value:
        return value.strip()
    try:
        return str(st.secrets[name]).strip()
    except Exception:
        return ""

DB = get_secret("SUPABASE_URL").rstrip("/")
KEY = get_secret("SUPABASE_KEY")

if not DB or not KEY:
    st.error(
        "Проверь SUPABASE_URL и SUPABASE_KEY "
        "в Railway Variables или Streamlit Secrets."
    )
    st.stop()

HEADERS = {
    "apikey": KEY,
    "Content-Type": "application/json",
    "Prefer": "return=representation"
}

if not KEY.startswith(("sb_secret_", "sb_publishable_")):
    HEADERS["Authorization"] = "Bearer " + KEY

def utc():
    return datetime.now(timezone.utc).isoformat()

def load_state():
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

    return dict(
        balance=float(d["balance"]),
        running=d["running"],
        cycles=d["cycles"],
        positions=positions,
        history=d["history"],
        logs=d["scan_log"],
        updated_at=d["updated_at"]
    )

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
        raise ValueError("State conflict")

    a["updated_at"] = rows[0]["updated_at"]

def get(url):
    r = requests.get(url, timeout=8)
    r.raise_for_status()
    return r.json()

def number(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (ValueError, TypeError):
        return None

@st.cache_data(ttl=55)
def scan():
    profiles = get(BASE + "/token-profiles/latest/v1")

    return list(dict.fromkeys(
        t["tokenAddress"] for t in profiles
        if t.get("chainId") == "solana"
    ))[:8]

@st.cache_data(ttl=55)
def market(address):
    try:
        pairs = get(
            BASE + "/token-pairs/v1/solana/" + address
        )

        pairs = [
            p for p in pairs
            if p.get("baseToken", {}).get("address") == address
        ]

        if not pairs:
            return None

        p = max(
            pairs,
            key=lambda p:
            number((p.get("liquidity") or {}).get("usd")) or 0
        )

        tx = (p.get("txns") or {}).get("h1") or {}

        return dict(
            address=address,
            pair=p.get("pairAddress"),
            token=p["baseToken"]["symbol"],
            price=number(p.get("priceUsd")),
            liq=number((p.get("liquidity") or {}).get("usd")),
            vol=number((p.get("volume") or {}).get("h24")),
            change=number((p.get("priceChange") or {}).get("h1")),
            buys=number(tx.get("buys")),
            sells=number(tx.get("sells"))
        )

    except Exception:
        return None

@st.cache_data(ttl=55)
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

@st.cache_data(ttl=120)
def holders(address):
    try:
        r = get(
            "https://api.rugcheck.xyz/v1/tokens/"
            + address + "/report"
        )

        rows = r.get("topHolders")

        if not isinstance(rows, list) or len(rows) < 10:
            return "UNKNOWN"

        vals = [number(x.get("pct")) for x in rows[:10]]

        if any(v is None or v < 0 or v > 100 for v in vals):
            return "UNKNOWN"

        if sum(vals) > 100.01:
            return "UNKNOWN"

        return (
            "PASS"
            if max(vals) <= 15 and sum(vals) <= 40
            else "BLOCK"
        )

    except Exception:
        return "UNKNOWN"

def check(v, fn):
    if v is None:
        return "UNKNOWN"

    return "PASS" if fn(v) else "BLOCK"

def agents(c, a):
    return {
        "Scanner": check(c["price"], lambda x: x > 0),
        "Liquidity": check(c["liq"], lambda x: x >= 20000),
        "RugCheck": risk(c["address"]),
        "Holders": holders(c["address"]),
        "Volume": check(c["vol"], lambda x: x >= 10000),
        "Momentum": check(c["change"], lambda x: 0 < x < 30),
        "Buy pressure": check(
            c["buys"] if c["sells"] is not None else None,
            lambda x: x > c["sells"]
        ),
        "Whales": "UNKNOWN",
        "Social": "UNKNOWN",
        "Sizer": "PASS" if a["balance"] >= 3 else "BLOCK"
    }

def eligible(g):
    return all(g[k] == "PASS" for k in [
        "Scanner",
        "Liquidity",
        "RugCheck",
        "Holders",
        "Volume",
        "Momentum",
        "Buy pressure",
        "Sizer"
    ])

def valid_price(c):
    return c and c["price"] and c["price"] > 0

def buy(a, c):
    k = c["address"]

    a["positions"][k] = dict(
        token=c["token"],
        qty=3 * .99 / (c["price"] * 1.01),
        cost=3.,
        pair=c["pair"]
    )

    a["balance"] -= 3

def sell(a, k, c, reason):
    p = a["positions"].pop(k)

    value = p["qty"] * c["price"] * .99 * .99

    a["balance"] += value

    a["history"].append(dict(
        token=p["token"],
        pnl=round(value - p["cost"], 4),
        reason=reason,
        time=utc()
    ))

def persist(a):
    try:
        save_state(a)
    except Exception:
        st.error(
            "Ошибка сохранения Supabase. "
            "Операция не подтверждена. Обнови страницу."
        )
        st.stop()

st.title("🤖 MEME AI DESK v0.4")

st.caption("PAPER TRADING • Persistent Memory • Railway")

st.warning(
    "Только виртуальные деньги. "
    "Автосканирование работает при активной сессии. "
    "Автовход только после критических проверок."
)

@st.fragment(run_every="60s")
def panel():

    try:
        a = load_state()

    except requests.exceptions.HTTPError as e:
        status = (
            e.response.status_code
            if e.response is not None
            else "UNKNOWN"
        )

        st.error(
            f"🔴 Supabase OFFLINE. HTTP {status}. "
            "Проверь Variables и доступ к bot_state."
        )
        st.stop()

    except Exception:
        st.error(
            "🔴 Supabase OFFLINE. "
            "Проверь подключение и таблицу bot_state."
        )
        st.stop()

    st.success("🟢 SUPABASE CONNECTED")

    left, right = st.columns(2)

    if left.button("▶ START BOT"):
        a["running"] = True
        persist(a)

    if right.button("■ STOP BOT"):
        a["running"] = False
        persist(a)

    refresh = st.button("Обновить рынок")

    if refresh:
        scan.clear()
        market.clear()
        risk.clear()
        holders.clear()

    st.write(
        "Режим: " + ("AUTO" if a["running"] else "STOP")
    )

    try:
        addresses = scan()

    except Exception:
        addresses = []
        st.error("Сканер недоступен")

    coins = {
        k: c for k in dict.fromkeys(
            addresses + list(a["positions"])
        )
        if (c := market(k)) is not None
    }

    last = 0

    if a["logs"]:
        try:
            last = datetime.fromisoformat(
                a["logs"][-1]["UTC"]
            ).timestamp()
        except Exception:
            pass

    if a["running"] and (
        time.time() - last >= 55 or refresh
    ):

        a["cycles"] += 1
        passed = 0
        opened = 0

        for k, p in list(a["positions"].items()):

            c = coins.get(k)

            if not valid_price(c):
                continue

            if c["pair"] != p["pair"]:
                continue

            ret = (
                p["qty"] * c["price"] * .99 * .99
                / p["cost"] - 1
            )

            if ret <= -.10 or ret >= .20:

                sell(
                    a,
                    k,
                    c,
                    "Stop loss" if ret <= -.10 else "Take profit"
                )

        for k in addresses:

            c = coins.get(k)

            if not c:
                continue

            g = agents(c, a)

            if eligible(g):

                passed += 1

                if (
                    k not in a["positions"]
                    and len(a["positions"]) < 3
                    and a["balance"] >= 3
                ):
                    buy(a, c)
                    opened += 1

        a["logs"].append({
            "UTC": utc(),
            "Tokens": len(coins),
            "Passed": passed,
            "Buys": opened
        })

        persist(a)

    values = []
    missing = False

    for k, p in a["positions"].items():

        c = coins.get(k)

        if not valid_price(c) or c["pair"] != p["pair"]:
            missing = True

        else:
            values.append(
                p["qty"] * c["price"] * .99 * .99
            )

    equity = (
        None if missing
        else a["balance"] + sum(values)
    )

    st.metric(
        "Свободный баланс",
        f"${a['balance']:.2f}"
    )

    st.metric(
        "Стоимость портфеля",
        "Нет котировки"
        if equity is None
        else f"${equity:.2f}"
    )

    curve = [45.]

    for trade in a["history"]:
        curve.append(curve[-1] + trade["pnl"])

    st.caption("Кривая реализованного результата")

    st.line_chart(
        pd.DataFrame({"USD": curve})
    )

    if coins:

        st.subheader("Рынок")

        st.dataframe(
            pd.DataFrame(coins.values())[
                ["token", "price", "liq", "vol", "change"]
            ],
            hide_index=True
        )

        k = st.selectbox(
            "Токен",
            list(coins),
            format_func=lambda k:
            coins[k]["token"] + " • " + k[:8]
        )

        c = coins[k]
        g = agents(c, a)

        colors = {
            "PASS": "#34d399",
            "BLOCK": "#f87171",
            "UNKNOWN": "#94a3b8"
        }

        svg = [
            '<svg viewBox="0 0 340 340" width="100%">',
            '<circle cx="170" cy="170" r="105" fill="none" stroke="#475569"/>',
            '<circle cx="170" cy="170" r="48" fill="#142b30" stroke="#34d399"/>',
            '<text x="170" y="174" text-anchor="middle" fill="white" font-size="14">MEME AI</text>'
        ]

        for i, (name, status) in enumerate(g.items()):

            x = 170 + 110 * math.sin(i * math.tau / 10)
            y = 170 - 110 * math.cos(i * math.tau / 10)

            color = colors[status]

            svg.append(
                f'<circle cx="{x}" cy="{y}" r="26" '
                f'fill="#182435" stroke="{color}"/>'
                f'<text x="{x}" y="{y+3}" text-anchor="middle" '
                f'fill="{color}" font-size="8">{name}</text>'
            )

        st.markdown(
            "".join(svg) + "</svg>",
            unsafe_allow_html=True
        )

        st.write(g)

        st.info(
            "AUTO: " + (
                "PASS" if eligible(g)
                else "BLOCK / UNKNOWN"
            )
        )

        st.caption(
            "Ручная симуляция. Не рекомендация."
        )

        can_buy = (
            k not in a["positions"]
            and a["balance"] >= 3
            and len(a["positions"]) < 3
            and valid_price(c)
            and c["liq"] is not None
            and c["liq"] > 0
        )

        if st.button(
            "Тестовая покупка $3",
            disabled=not can_buy
        ):
            buy(a, c)
            persist(a)
            st.rerun()

        can_sell = (
            k in a["positions"]
            and valid_price(c)
            and c["pair"] == a["positions"][k]["pair"]
        )

        if st.button(
            "Тестовая продажа",
            disabled=not can_sell
        ):
            sell(a, k, c, "Manual")
            persist(a)
            st.rerun()

    st.subheader("Журнал AUTO")

    st.metric(
        "Циклы сканирования",
        a["cycles"]
    )

    st.dataframe(
        pd.DataFrame(a["logs"][::-1]),
        hide_index=True
    )

    st.subheader("Позиции")

    st.dataframe(
        pd.DataFrame(a["positions"].values())
    )

    st.subheader("История")

    st.dataframe(
        pd.DataFrame(a["history"])
    )

    pnl = sum(t["pnl"] for t in a["history"])

    n = len(a["history"])

    wins = sum(
        t["pnl"] > 0 for t in a["history"]
    )

    st.metric(
        "Реализованный PnL",
        f"${pnl:.2f}"
    )

    st.metric(
        "Закрытые сделки",
        n
    )

    st.metric(
        "Прибыльные сделки",
        f"{wins/n:.1%}" if n else "—"
    )

    st.download_button(
        "Скачать историю CSV",
        pd.DataFrame(a["history"]).to_csv(index=False),
        "trades.csv",
        "text/csv"
    )

    st.caption(
        "Последнее сохранение: " + a["updated_at"]
    )

    st.caption(
        "Комиссия и проскальзывание по 1% на сторону. "
        "Стопы проверяются дискретно и не гарантируют цену."
    )

panel()

