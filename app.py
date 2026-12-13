
import os
import hmac
import math
import streamlit as st
import pandas as pd

from engine import (
    load_state,
    save_state,
    scan,
    market,
    agents,
    eligible,
    valid_price,
    buy,
    sell
)

st.set_page_config(
    page_title="Meme AI Desk v0.5",
    page_icon="🤖",
    layout="wide"
)

st.markdown("""
<style>
.stApp {
    background: #0b1120;
}
[data-testid="stHeader"] {
    background: #0b1120;
}
[data-testid="stAppViewContainer"] {
    color: #e2e8f0;
}
h1,h2,h3,p,label,
[data-testid="stMetricValue"],
[data-testid="stMetricLabel"] {
    color: #e2e8f0!important;
}
.stButton button {
    background: #1e293b;
    color: #f8fafc;
    border: 1px solid #64748b;
    border-radius: 12px;
}
.stButton button p {
    color: #f8fafc!important;
}
</style>
""", unsafe_allow_html=True)

PASSWORD = os.getenv("APP_PASSWORD", "")

if not PASSWORD:
    st.error("Добавь APP_PASSWORD в Railway Variables")
    st.stop()

if not st.session_state.get("authenticated", False):

    st.title("🔐 MEME AI DESK")
    st.caption("PRIVATE CONTROL CENTER")

    with st.form("login"):
        password = st.text_input(
            "Пароль",
            type="password"
        )

        submitted = st.form_submit_button("Войти")

    if submitted:
        if hmac.compare_digest(
            password.encode("utf-8"),
            PASSWORD.encode("utf-8")
        ):
            st.session_state.authenticated = True
            st.rerun()
        else:
            st.error("Неверный пароль")

    st.stop()

st.title("🤖 MEME AI DESK v0.5")
st.caption("PAPER TRADING • AUTONOMOUS ENGINE")

if st.sidebar.button("🔒 Выйти"):
    st.session_state.authenticated = False
    st.rerun()

st.warning(
    "Только виртуальные деньги. "
    "Автономная торговля требует "
    "отдельного запущенного Worker."
)


@st.cache_data(ttl=55)
def cached_scan():
    return scan()


@st.cache_data(ttl=55)
def cached_market(address, pair=None):
    return market(address, pair)


@st.cache_data(ttl=55)
def cached_agents(c, balance):
    return agents(c, {"balance": balance})


def persist(a):
    try:
        save_state(a)
        return True
    except Exception:
        st.error(
            "Изменение не подтверждено. "
            "Обнови страницу и повтори."
        )
        return False


@st.fragment(run_every="60s")
def panel():

    try:
        a = load_state()
    except Exception:
        st.error("🔴 SUPABASE OFFLINE")
        st.stop()

    st.success("🟢 SUPABASE CONNECTED")

    if a["running"]:
        st.success("AUTO MODE: ENABLED")
    else:
        st.info("AUTO MODE: STOPPED")

    logs = a["logs"]

    if logs:
        st.caption(
            "Последний цикл: "
            + str(logs[-1].get("UTC", "—"))
        )
    else:
        st.caption("Циклов пока нет")

    left, right = st.columns(2)

    if left.button(
        "▶ START BOT",
        disabled=a["running"]
    ):
        a["running"] = True

        if persist(a):
            st.rerun()

    if right.button(
        "■ STOP BOT",
        disabled=not a["running"]
    ):
        a["running"] = False

        if persist(a):
            st.rerun()

    if st.button("🔄 Обновить рынок"):
        cached_scan.clear()
        cached_market.clear()
        cached_agents.clear()

    try:
        addresses = cached_scan()
    except Exception:
        addresses = []
        st.warning("Сканер временно недоступен")

    coins = {}

    for k in dict.fromkeys(
        addresses + list(a["positions"])
    ):
        position = a["positions"].get(k)

        pair = (
            position.get("pair")
            if position else None
        )

        c = cached_market(k, pair)

        if c is not None:
            coins[k] = c

    values = []
    position_rows = []
    missing = False

    for k, p in a["positions"].items():

        c = coins.get(k)
        value = None
        pnl = None

        if (
            valid_price(c)
            and c["pair"] == p["pair"]
        ):
            value = (
                p["qty"]
                * c["price"]
                * 0.99
                * 0.99
            )

            pnl = value - p["cost"]
            values.append(value)

        else:
            missing = True

        position_rows.append({
            "Token": p["token"],
            "Cost": p["cost"],
            "Value": (
                round(value, 4)
                if value is not None else None
            ),
            "PnL": (
                round(pnl, 4)
                if pnl is not None else None
            )
        })

    equity = (
        None
        if missing
        else a["balance"] + sum(values)
    )

    history = a["history"]

    pnl = sum(t["pnl"] for t in history)
    n = len(history)
    wins = sum(t["pnl"] > 0 for t in history)

    st.subheader("💰 PORTFOLIO")

    c1, c2 = st.columns(2)

    c1.metric(
        "Свободный баланс",
        f"${a['balance']:.2f}"
    )

    c2.metric(
        "Стоимость портфеля",
        "Нет котировки"
        if equity is None
        else f"${equity:.2f}"
    )

    c3, c4 = st.columns(2)

    c3.metric(
        "Реализованный PnL",
        f"${pnl:.4f}"
    )

    c4.metric(
        "Открытые позиции",
        len(a["positions"])
    )

    c5, c6 = st.columns(2)

    c5.metric(
        "Закрытые сделки",
        n
    )

    c6.metric(
        "Win Rate",
        f"{wins/n:.1%}" if n else "—"
    )

    curve = [45.0]

    for trade in history:
        curve.append(
            curve[-1] + trade["pnl"]
        )

    st.caption(
        "Кривая реализованного результата"
    )

    st.line_chart(
        pd.DataFrame({"USD": curve})
    )

    st.divider()

    st.subheader("📡 MARKET SCANNER")

    if coins:

        df = pd.DataFrame(
            coins.values()
        )

        st.dataframe(
            df[
                [
                    "token",
                    "price",
                    "liq",
                    "vol",
                    "change"
                ]
            ],
            hide_index=True
        )

        k = st.selectbox(
            "Выбери токен",
            list(coins),
            format_func=lambda k: (
                coins[k]["token"]
                + " • "
                + k[:8]
            )
        )

        c = coins[k]

        st.caption("Token address")
        st.code(k)

        g = cached_agents(
            c,
            a["balance"]
        )

        st.subheader("🧠 AGENT NETWORK")

        colors = {
            "PASS": "#34d399",
            "BLOCK": "#f87171",
            "UNKNOWN": "#94a3b8"
        }

        svg = [
            '<svg viewBox="0 0 340 340" width="100%">',
            '<circle cx="170" cy="170" r="110" '
            'fill="none" stroke="#334155"/>',
            '<circle cx="170" cy="170" r="49" '
            'fill="#142b30" stroke="#34d399"/>',
            '<text x="170" y="165" '
            'text-anchor="middle" fill="white" '
            'font-size="13">MEME AI</text>',
            '<text x="170" y="182" '
            'text-anchor="middle" fill="#34d399" '
            'font-size="11">ENGINE</text>'
        ]

        for i, (name, status) in enumerate(
            g.items()
        ):

            angle = i * math.tau / len(g)

            x = 170 + 110 * math.sin(angle)
            y = 170 - 110 * math.cos(angle)

            color = colors.get(
                status,
                "#94a3b8"
            )

            svg.append(
                f'<line x1="170" y1="170" '
                f'x2="{x}" y2="{y}" '
                f'stroke="{color}" '
                f'opacity="0.35"/>'
            )

            svg.append(
                f'<circle cx="{x}" cy="{y}" '
                f'r="26" fill="#182435" '
                f'stroke="{color}" '
                f'stroke-width="2"/>'
            )

            svg.append(
                f'<text x="{x}" y="{y+3}" '
                f'text-anchor="middle" '
                f'fill="{color}" '
                f'font-size="8">{name}</text>'
            )

        st.markdown(
            "".join(svg) + "</svg>",
            unsafe_allow_html=True
        )

        for name, status in g.items():

            symbol = {
                "PASS": "🟢",
                "BLOCK": "🔴",
                "UNKNOWN": "⚪"
            }.get(status, "⚪")

            st.write(
                f"{symbol} {name}: {status}"
            )

        if eligible(g):
            st.success("AUTO SIGNAL: PASS")
        else:
            st.warning(
                "AUTO SIGNAL: BLOCK / UNKNOWN"
            )

        st.subheader("🧪 MANUAL PAPER TRADE")

        st.caption(
            "Ручная симуляция доступна "
            "только при выключенном AUTO."
        )

        can_buy = (
            not a["running"]
            and k not in a["positions"]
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

            if buy(a, c):
                if persist(a):
                    st.rerun()

        can_sell = (
            not a["running"]
            and k in a["positions"]
            and valid_price(c)
            and c["pair"]
            == a["positions"][k]["pair"]
        )

        if st.button(
            "Тестовая продажа",
            disabled=not can_sell
        ):

            if sell(a, k, c, "Manual"):
                if persist(a):
                    st.rerun()

    else:
        st.info("Нет доступных котировок")

    st.divider()

    st.subheader("⚡ WORKER ACTIVITY")

    st.metric(
        "Циклы сканирования",
        a["cycles"]
    )

    if logs:
        st.dataframe(
            pd.DataFrame(logs[::-1]),
            hide_index=True
        )
    else:
        st.info("Журнал пока пуст")

    st.subheader("📂 OPEN POSITIONS")

    if position_rows:
        st.dataframe(
            pd.DataFrame(position_rows),
            hide_index=True
        )
    else:
        st.info("Нет открытых позиций")

    st.subheader("📜 TRADE HISTORY")

    if history:
        st.dataframe(
            pd.DataFrame(history[::-1]),
            hide_index=True
        )
    else:
        st.info("Нет закрытых сделок")

    st.download_button(
        "⬇ Скачать историю CSV",
        pd.DataFrame(history).to_csv(
            index=False
        ),
        "trades.csv",
        "text/csv"
    )

    st.caption(
        "Последнее сохранение: "
        + str(a["updated_at"])
    )

    st.caption(
        "PAPER TRADING ONLY • "
        "MEME AI DESK v0.5"
    )


panel()
