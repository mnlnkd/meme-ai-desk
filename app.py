import streamlit as st
import requests
import pandas as pd

st.set_page_config(
    page_title="Meme AI Desk",
    page_icon="🤖",
    layout="wide"
)

st.title("🤖 MEME AI DESK")
st.caption("SOLANA • PAPER TRADING")
st.warning("Виртуальная торговля. Без реальных денег.")

if "balance" not in st.session_state:
    st.session_state.balance = 45.0
    st.session_state.positions = {}
    st.session_state.history = []

@st.cache_data(ttl=60)
def scan():
    base = "https://api.dexscreener.com"
    r = requests.get(
        base + "/token-profiles/latest/v1",
        timeout=15
    )
    r.raise_for_status()
    tokens = [
        t for t in r.json()
        if t.get("chainId") == "solana"
    ]
    rows = []
    for t in tokens[:15]:
        address = t["tokenAddress"]
        try:
            r = requests.get(
                base + "/token-pairs/v1/solana/" + address,
                timeout=10
            )
            r.raise_for_status()
            pairs = r.json()
            if not pairs:
                continue
            p = max(
                pairs,
                key=lambda x: (x.get("liquidity") or {}).get("usd") or 0
            )
            if p.get("baseToken", {}).get("address") != address:
                continue
            tx = (p.get("txns") or {}).get("h1") or {}
            rows.append({
                "Token": p["baseToken"]["symbol"],
                "Address": address,
                "Price": float(p.get("priceUsd") or 0),
                "Liquidity": (p.get("liquidity") or {}).get("usd"),
                "Volume": (p.get("volume") or {}).get("h24"),
                "Change": (p.get("priceChange") or {}).get("h1"),
                "Buys": tx.get("buys"),
                "Sells": tx.get("sells")
            })
        except (requests.RequestException, ValueError, KeyError):
            continue
    return rows

if st.button("🔄 Сканировать рынок"):
    scan.clear()

try:
    coins = scan()
except (requests.RequestException, ValueError):
    coins = []
    st.error("Ошибка API. Попробуй позже.")

st.metric(
    "Виртуальный баланс",
    f"${st.session_state.balance:.2f}"
)

st.subheader("📡 Сканер Solana")

if coins:
    df = pd.DataFrame(coins)
    st.dataframe(
        df.drop(columns=["Address"]),
        use_container_width=True
    )

    c = st.selectbox(
        "Выбери токен",
        coins,
        format_func=lambda x: x["Token"] + " • " + x["Address"][:8]
    )

    def check(value, condition):
        if value is None:
            return "⚪ UNKNOWN"
        return "🟢 PASS" if condition(value) else "🔴 BLOCK"

    agents = {
        "Scanner": check(c["Price"], lambda x: x > 0),
        "Liquidity": check(c["Liquidity"], lambda x: x >= 20000),
        "Contract": "⚪ UNKNOWN",
        "Holders": "⚪ UNKNOWN",
        "Volume": check(c["Volume"], lambda x: x >= 10000),
        "Momentum": check(c["Change"], lambda x: 0 < x < 30),
        "Buy Pressure": check(
            c["Buys"] if c["Sells"] is not None else None,
            lambda x: x > c["Sells"]
        ),
        "Whales": "⚪ UNKNOWN",
        "Social": "⚪ UNKNOWN",
        "Risk Manager": check(
            st.session_state.balance,
            lambda x: x >= 5
        )
    }

    st.subheader("🧠 10 аналитических модулей")
    cols = st.columns(2)
    for i, (name, result) in enumerate(agents.items()):
        with cols[i % 2]:
            st.write(name)
            st.write(result)

    blocked = any("BLOCK" in v for v in agents.values())
    st.info("Вердикт: BLOCK" if blocked else "Вердикт: WATCH")

    st.subheader("💹 Виртуальная сделка")
    st.caption("Ручной тест. Комиссия 1%, проскальзывание 1%.")

    amount = st.number_input(
        "Сумма покупки ($)",
        min_value=1.0,
        max_value=5.0,
        value=3.0
    )

    key = c["Address"]
    price = c["Price"]
    positions = st.session_state.positions

    if st.button("🟢 Виртуальная покупка"):
        if key in positions:
            st.error("Позиция уже открыта.")
        elif price <= 0 or amount > st.session_state.balance:
            st.error("Недостаточно средств или нет цены.")
        else:
            qty = amount * 0.99 / (price * 1.01)
            positions[key] = {
                "token": c["Token"],
                "qty": qty,
                "cost": amount
            }
            st.session_state.balance -= amount
            st.rerun()

    if st.button("🔴 Виртуальная продажа"):
        if key in positions and price > 0:
            pos = positions.pop(key)
            proceeds = pos["qty"] * price * 0.99 * 0.99
            st.session_state.balance += proceeds
            st.session_state.history.append({
                "Token": pos["token"],
                "PnL": round(proceeds - pos["cost"], 4)
            })
            st.rerun()
        else:
            st.warning("Нет открытой позиции или цены.")

else:
    st.info("Нет доступных токенов. Обнови сканер.")

st.subheader("📂 Открытые позиции")
st.dataframe(
    list(st.session_state.positions.values())
)

st.subheader("📜 История сделок")
st.dataframe(st.session_state.history)

st.metric(
    "Реализованная прибыль / убыток",
    f'${sum(t["PnL"] for t in st.session_state.history):.2f}'
)

st.caption("Meme AI Desk v0.1 • Experimental")
