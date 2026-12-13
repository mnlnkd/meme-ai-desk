import streamlit as st
import requests, pandas as pd, math, time
from datetime import datetime, timezone
st.set_page_config(page_title='Meme AI Desk v0.2',page_icon='🤖',layout='wide')
st.markdown('''<style>.stApp{background:#0b1120;color:#e2e8f0} [data-testid="stMetricValue"],h1,h2,h3,p,label{color:#e2e8f0!important}</style>''',unsafe_allow_html=True)
s=st.session_state
if 'v2' not in s:
    s.v2=dict(balance=45.,positions={},history=[],curve=[45.],running=False,last=0,seen={})
a=s.v2
BASE='https://api.dexscreener.com'
def get(url):
    r=requests.get(url,timeout=8); r.raise_for_status(); return r.json()
def number(x):
    try:
        v=float(x); return v if math.isfinite(v) else None
    except (ValueError,TypeError): return None
@st.cache_data(ttl=55)
def market(address):
    try:
        pairs=get(BASE+'/token-pairs/v1/solana/'+address)
        pairs=[p for p in pairs if p.get('baseToken',{}).get('address')==address]
        if not pairs:return None
        p=max(pairs,key=lambda p:number((p.get('liquidity') or {}).get('usd')) or 0)
        tx=(p.get('txns') or {}).get('h1') or {}
        return dict(address=address,pair=p.get('pairAddress'),token=p['baseToken']['symbol'],price=number(p.get('priceUsd')),liq=number((p.get('liquidity') or {}).get('usd')),vol=number((p.get('volume') or {}).get('h24')),change=number((p.get('priceChange') or {}).get('h1')),buys=number(tx.get('buys')),sells=number(tx.get('sells')))
    except (requests.RequestException,ValueError,KeyError,TypeError):return None
@st.cache_data(ttl=55)
def scan():
    profiles=get(BASE+'/token-profiles/latest/v1')
    return list(dict.fromkeys(t['tokenAddress'] for t in profiles if t.get('chainId')=='solana'))[:8]
@st.cache_data(ttl=55)
def risk(address):
    try:
        r=get('https://api.rugcheck.xyz/v1/tokens/'+address+'/report/summary')
        score=number(r.get('score_normalised')); risks=r.get('risks')
        if r.get('rugged') is True:return 'BLOCK'
        if score is None or not isinstance(risks,list):return 'UNKNOWN'
        if any(str(x.get('level','')).lower()=='danger' for x in risks):return 'BLOCK'
        return 'PASS' if score<=20 else 'BLOCK'
    except (requests.RequestException,ValueError,TypeError,AttributeError):return 'UNKNOWN'
def check(v,fn):return 'UNKNOWN' if v is None else ('PASS' if fn(v) else 'BLOCK')
def agents(c):
    return {'Scanner':check(c['price'],lambda x:x>0),'Liquidity':check(c['liq'],lambda x:x>=20000),'RugCheck':risk(c['address']),'Holders':'UNKNOWN','Volume':check(c['vol'],lambda x:x>=10000),'Momentum':check(c['change'],lambda x:0<x<30),'Buy pressure':check(c['buys'] if c['sells'] is not None else None,lambda x:x>c['sells']),'Whales':'UNKNOWN','Social':'UNKNOWN','Sizer':'PASS' if a['balance']>=3 else 'BLOCK'}
def eligible(g):
    # Missing holder concentration is critical: fail closed until implemented.
    return all(g[k]=='PASS' for k in ['Scanner','Liquidity','RugCheck','Holders','Volume','Momentum','Buy pressure','Sizer'])
def sell(k,c,reason):
    p=a['positions'].pop(k); value=p['qty']*c['price']*.99*.99
    a['balance']+=value; a['history'].append(dict(token=p['token'],pnl=round(value-p['cost'],4),reason=reason,time=datetime.now(timezone.utc).isoformat(timespec='seconds')))
def buy(c):
    k=c['address']; a['positions'][k]=dict(token=c['token'],qty=3*.99/(c['price']*1.01),cost=3.,pair=c['pair']); a['balance']-=3
st.title('🤖 MEME AI DESK v0.2')
st.caption('PAPER TRADING • Только виртуальные деньги')
st.warning('Эксперимент. Автовход заблокирован до подключения проверки держателей. Не круглосуточный сервер.')
@st.fragment(run_every='60s')
def panel():
    left,right=st.columns(2)
    if left.button('▶ START BOT'):a['running']=True
    if right.button('■ STOP BOT'):a['running']=False
    refresh=st.button('Обновить рынок')
    st.write('Режим: '+('AUTO' if a['running'] else 'STOP'))
    try: addresses=scan()
    except (requests.RequestException,ValueError,KeyError,TypeError):addresses=[]; st.error('Сканер недоступен')
    coins={k:c for k in dict.fromkeys(addresses+list(a['positions'])) if (c:=market(k)) is not None}
    if a['running'] and (time.time()-a['last']>=55 or refresh):
        a['last']=time.time()
        for k,p in list(a['positions'].items()):
            c=coins.get(k)
            if not c or not c['price'] or c['price']<=0 or c['pair']!=p['pair']:continue
            ret=p['qty']*c['price']*.99*.99/p['cost']-1
            if ret<=-.10 or ret>=.20:sell(k,c,'Stop loss' if ret<=-.10 else 'Take profit')
        for k in addresses:
            c=coins.get(k)
            if c and k not in a['positions'] and len(a['positions'])<3 and a['balance']>=3 and eligible(agents(c)):buy(c)
    values=[]; missing=False
    for k,p in a['positions'].items():
        c=coins.get(k)
        if not c or not c['price'] or c['price']<=0 or c['pair']!=p['pair']:missing=True
        else:values.append(p['qty']*c['price']*.99*.99)
    equity=None if missing else a['balance']+sum(values)
    st.metric('Свободный баланс',f"${a['balance']:.2f}")
    st.metric('Стоимость портфеля после условной продажи','Нет котировки' if equity is None else f'${equity:.2f}')
    if equity is not None and (not a['curve'] or equity!=a['curve'][-1]):a['curve'].append(equity)
    st.line_chart(pd.DataFrame({'USD':a['curve']}))
    if coins:
        st.dataframe(pd.DataFrame(coins.values())[['token','price','liq','vol','change']],hide_index=True)
        k=st.selectbox('Токен',list(coins),format_func=lambda k:coins[k]['token']+' • '+k[:8]); c=coins[k]; g=agents(c)
        colors={'PASS':'#34d399','BLOCK':'#f87171','UNKNOWN':'#94a3b8'}
        svg=['<svg viewBox="0 0 340 340" width="100%"><circle cx="170" cy="170" r="105" fill="none" stroke="#475569"/><circle cx="170" cy="170" r="48" fill="#142b30" stroke="#34d399"/><text x="170" y="174" text-anchor="middle" fill="white" font-size="14">MEME AI</text>']
        for i,(name,status) in enumerate(g.items()):
            x=170+110*math.sin(i*math.tau/10); y=170-110*math.cos(i*math.tau/10)
            svg.append(f'<circle cx="{x}" cy="{y}" r="26" fill="#182435" stroke="{colors[status]}"/><text x="{x}" y="{y+3}" text-anchor="middle" fill="{colors[status]}" font-size="8">{name}</text>')
        st.markdown(''.join(svg)+'</svg>',unsafe_allow_html=True)
        st.write(g); st.info('AUTO: '+('PASS' if eligible(g) else 'BLOCK / UNKNOWN'))
        st.caption('Ручная симуляция разрешена только при положительной цене и ликвидности; это не рекомендация.')
        if st.button('Тестовая покупка $3',disabled=k in a['positions'] or a['balance']<3 or len(a['positions'])>=3 or not c['price'] or c['price']<=0 or not c['liq'] or c['liq']<=0):buy(c);st.rerun()
        if st.button('Тестовая продажа',disabled=k not in a['positions'] or not c['price'] or c['price']<=0 or (k in a['positions'] and c['pair']!=a['positions'][k]['pair'])):sell(k,c,'Manual');st.rerun()
    st.subheader('Позиции');st.dataframe(pd.DataFrame(a['positions'].values()))
    st.subheader('История');st.dataframe(pd.DataFrame(a['history']))
    st.metric('Реализованный PnL',f"${sum(t['pnl'] for t in a['history']):.2f}")
    st.caption('Данные сессии могут исчезнуть при перезапуске. Комиссия и проскальзывание по 1% на каждую сторону. Стопы проверяются дискретно, не гарантируют цену.')
panel()
