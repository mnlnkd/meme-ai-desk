
import os
import hmac
from datetime import datetime, timezone
import streamlit as st
import pandas as pd
from engine import load_state, save_state, market, scan, agent_details, eligible, valid_price, buy, sell

st.set_page_config(page_title='Meme AI Desk v0.6', page_icon='🤖', layout='wide')
st.markdown('''<style>
:root {color-scheme:dark;}
.stApp,[data-testid="stHeader"],[data-testid="stSidebar"] {background:#111827;color:#d4dce8;}
.stApp h1,.stApp h2,.stApp h3 {color:#d4dce8;}
[data-testid="stMetric"] {background:#1b2535;border-radius:12px;padding:12px;}
[data-testid="stMetricValue"],[data-testid="stMetricLabel"] {color:#d4dce8;}
.stButton button,.stDownloadButton button,[data-testid="stFormSubmitButton"] button {background:#243448;color:#d4dce8;border:1px solid #42536a;border-radius:10px;min-height:44px;}
.stButton button:disabled {background:#202938;color:#8995a7;border-color:#303d50;}
[data-testid="stAlert"] {background:#202c3b;color:#d4dce8;border-radius:10px;}
[data-testid="stAlert"] p {color:#d4dce8;}
</style>''',unsafe_allow_html=True)
password=os.getenv('APP_PASSWORD','')
if not password:
    st.error('Не задан APP_PASSWORD'); st.stop()
if not st.session_state.get('authenticated',False):
    st.title('🔐 MEME AI DESK')
    with st.form('login'):
        entered=st.text_input('Пароль',type='password')
        submitted=st.form_submit_button('Войти')
    if submitted:
        if hmac.compare_digest(entered.encode(),password.encode()):
            st.session_state.authenticated=True; st.rerun()
        else: st.error('Неверный пароль')
    st.stop()
st.title('🤖 MEME AI DESK v0.6')
st.caption('Автономный терминал • Только виртуальные деньги')
if st.sidebar.button('Выйти'):
    st.session_state.authenticated=False; st.rerun()

@st.cache_data(ttl=55)
def quote(k,pair=None): return market(k,pair)
@st.cache_data(ttl=55)
def candidates(): return scan()
@st.cache_data(ttl=55)
def checks(c,balance): return agent_details(c,{'balance':balance})
def persist(a):
    try: save_state(a); st.rerun()
    except Exception: st.error('Изменение не подтверждено. Обнови страницу.')

@st.fragment(run_every='60s')
def panel():
    try: a=load_state()
    except Exception: st.error('База Supabase недоступна'); return
    st.caption('🟢 Supabase подключена')
    st.write('🟢 Автоматический режим включён' if a['running'] else '⚪ Автоматический режим остановлен')
    l,r=st.columns(2)
    if l.button('▶ Запустить',disabled=a['running'],use_container_width=True):
        a['running']=True; persist(a)
    if r.button('■ Остановить',disabled=not a['running'],use_container_width=True):
        a['running']=False; persist(a)
    logs=a['logs']; last=logs[-1] if logs else {}
    if last:
        try:
            age=(datetime.now(timezone.utc)-datetime.fromisoformat(last['UTC'])).total_seconds()
            st.caption(f'Последний цикл: {last["UTC"]} • {max(0,int(age))} сек. назад')
            if a['running'] and age>300: st.warning('Нет свежего цикла более 5 минут. Проверь Worker; возможен долгий ответ API.')
        except (ValueError,TypeError,KeyError): st.caption('Время цикла недоступно')
    if st.button('Обновить котировки'):
        quote.clear(); candidates.clear(); checks.clear()
    rows=[]; total=0; missing=False
    for k,p in a['positions'].items():
        c=quote(k,p['pair']); value=None
        if valid_price(c) and c['pair']==p['pair']:
            value=p['qty']*c['price']*.99*.99; total+=value
        else: missing=True
        rows.append({'Токен':p['token'],'Вложено':p['cost'],'Стоимость':value,'Результат':None if value is None else value-p['cost']})
    history=a['history']; pnl=sum(t['pnl'] for t in history); n=len(history)
    st.subheader('Портфель')
    l,r=st.columns(2); l.metric('Свободный баланс',f'${a["balance"]:.2f}'); r.metric('Стоимость портфеля','Нет котировки' if missing else f'${a["balance"]+total:.2f}')
    l,r=st.columns(2); l.metric('Реализованный результат',f'${pnl:.4f}'); r.metric('Открытые позиции',len(rows))
    l,r=st.columns(2); l.metric('Закрытые сделки',n); r.metric('Доля прибыльных',f'{sum(t["pnl"]>0 for t in history)/n:.1%}' if n else '—')
    curve=[45.0]
    for t in history: curve.append(curve[-1]+t['pnl'])
    st.caption('Кривая реализованного результата'); st.line_chart(pd.DataFrame({'USD':curve}))
    st.subheader('Активность Worker')
    l,r=st.columns(2); l.metric('Циклы',a['cycles']); r.metric('Проверено',last.get('Tokens','—'))
    l,r=st.columns(2); l.metric('Кандидаты',last.get('Candidates','—')); r.metric('Прошли фильтры',last.get('Passed','—'))
    st.caption('Статус последнего цикла: '+str(last.get('Status','—')))
    if last.get('Source errors'): st.warning(str(last['Source errors']))
    st.subheader('Причины отклонения')
    if last.get('Rejected'): st.write(last['Rejected'])
    if last.get('Diagnostics'):
        st.dataframe(pd.DataFrame(last['Diagnostics']).rename(columns={'token':'Токен','address':'Адрес','reason':'Причина'}),hide_index=True)
    else: st.caption('Диагностика появится после нового цикла движка v0.6.')
    if logs:
        st.dataframe(pd.DataFrame([{k:v for k,v in x.items() if k!='Diagnostics'} for x in logs[::-1]]).rename(columns={'UTC':'Время UTC','Tokens':'Проверено','Passed':'Прошли','Buys':'Покупки','Sells':'Продажи','Status':'Статус','Candidates':'Кандидаты','Rejected':'Отклонения','Source errors':'Ошибки источников'}),hide_index=True)
    st.subheader('Проверка токена')
    st.caption('Рынок загружается по запросу, чтобы не дублировать все запросы Worker.')
    if st.button('Загрузить список токенов'):
        try: st.session_state['addresses']=candidates()
        except Exception: st.warning('Сканер недоступен')
    addresses=list(dict.fromkeys(list(a['positions'])+st.session_state.get('addresses',[])))
    if addresses:
        k=st.selectbox('Адрес токена',addresses)
        p=a['positions'].get(k); c=quote(k,p['pair'] if p else None)
        if valid_price(c):
            st.write(c['token']); st.write(f'Цена: ${c["price"]:.8g}')
            g=checks(c,a['balance']); statuses={name:v[0] for name,v in g.items()}
            st.dataframe(pd.DataFrame([{'Агент':name,'Статус':{'PASS':'Пройден','BLOCK':'Отклонён','UNKNOWN':'Нет данных'}.get(v[0],v[0]),'Причина':v[1]} for name,v in g.items()]),hide_index=True)
            st.caption('Все обязательные фильтры пройдены' if eligible(statuses) else 'Автоматический вход запрещён')
            st.caption('Ручная симуляция доступна только при выключенном AUTO.')
            can_buy=not a['running'] and not p and a['balance']>=3 and len(rows)<3 and (c.get('liq') or 0)>0
            if st.button('Тестовая покупка $3',disabled=not can_buy):
                if buy(a,c): persist(a)
            if st.button('Тестовая продажа',disabled=a['running'] or not p or (p and p['pair']!=c['pair'])):
                if sell(a,k,c,'Manual'): persist(a)
        else: st.caption('Нет котировки')
    st.subheader('Открытые позиции')
    if rows: st.dataframe(pd.DataFrame(rows),hide_index=True)
    else: st.caption('Нет открытых позиций')
    st.subheader('История сделок')
    if history: st.dataframe(pd.DataFrame(history[::-1]).rename(columns={'token':'Токен','pnl':'Результат','reason':'Причина','time':'Время UTC'}),hide_index=True)
    else: st.caption('Нет закрытых сделок')
    st.download_button('Скачать историю CSV',pd.DataFrame(history).to_csv(index=False),'trades.csv','text/csv')
    st.caption('Последнее сохранение: '+str(a['updated_at']))
    st.caption('Комиссия и проскальзывание по 1% на сторону. Стопы проверяются дискретно.')
panel()
