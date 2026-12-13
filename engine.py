import os
import math
import time
import requests
from datetime import datetime, timezone
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

BASE = 'https://api.dexscreener.com'
TRADE_SIZE = 3.0
MAX_POSITIONS = 3
STOP_LOSS = -0.10
TAKE_PROFIT = 0.20
SCAN_INTERVAL = 60
DB = os.getenv('SUPABASE_URL', '').rstrip('/')
KEY = os.getenv('SUPABASE_KEY', '')
HEADERS = {'apikey': KEY, 'Content-Type': 'application/json', 'Prefer': 'return=representation'}
if KEY and not KEY.startswith('sb_secret_'):
    HEADERS['Authorization'] = 'Bearer ' + KEY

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
        raise RuntimeError('Missing Supabase variables')
    r = requests.get(DB + '/rest/v1/bot_state', headers=HEADERS, params={'id':'eq.1','select':'*'}, timeout=15)
    r.raise_for_status()
    rows = r.json()
    if len(rows) != 1:
        raise ValueError('Missing state')
    d = rows[0]
    positions = {} if d['positions'] == [] else d['positions']
    if not isinstance(positions, dict):
        raise ValueError('Invalid positions')
    return dict(balance=float(d['balance']), running=d['running'], cycles=d['cycles'], positions=positions, history=d['history'], logs=d['scan_log'], updated_at=d['updated_at'])

def save_state(a):
    payload = dict(balance=a['balance'], running=a['running'], cycles=a['cycles'], positions=a['positions'], history=a['history'], scan_log=a['logs'][-200:], updated_at=utc())
    r = requests.patch(DB + '/rest/v1/bot_state', headers=HEADERS, params={'id':'eq.1','updated_at':'eq.'+a['updated_at']}, json=payload, timeout=15)
    r.raise_for_status()
    rows = r.json()
    if len(rows) != 1:
        raise RuntimeError('State conflict')
    a['updated_at'] = rows[0]['updated_at']

def error_name(e):
    if isinstance(e, requests.HTTPError) and e.response is not None:
        return 'HTTP ' + str(e.response.status_code)
    return type(e).__name__

def discover():
    sources = ['token-profiles/latest/v1','token-boosts/latest/v1','token-boosts/top/v1']
    groups, errors = [], []
    for source in sources:
        try:
            rows = get(BASE+'/'+source)
            if not isinstance(rows, list):
                raise ValueError('Invalid response')
            groups.append([t['tokenAddress'] for t in rows if t.get('chainId')=='solana' and t.get('tokenAddress')])
        except Exception as e:
            errors.append(source+': '+error_name(e))
    addresses = []
    for i in range(max(map(len, groups), default=0)):
        for group in groups:
            if i < len(group) and group[i] not in addresses:
                addresses.append(group[i])
    return addresses[:40], errors

def scan():
    addresses, errors = discover()
    if not addresses and errors:
        raise RuntimeError('Scan unavailable')
    return addresses

def market_detail(address, pair=None):
    try:
        pairs = get(BASE+'/token-pairs/v1/solana/'+address)
        pairs = [p for p in pairs if p.get('baseToken',{}).get('address')==address and (not pair or p.get('pairAddress')==pair)]
        if not pairs:
            return None, 'No matching pair'
        p = max(pairs, key=lambda p: number((p.get('liquidity') or {}).get('usd')) or 0)
        tx = (p.get('txns') or {}).get('h1') or {}
        return dict(address=address,pair=p.get('pairAddress'),token=p['baseToken']['symbol'],price=number(p.get('priceUsd')),liq=number((p.get('liquidity') or {}).get('usd')),vol=number((p.get('volume') or {}).get('h24')),change=number((p.get('priceChange') or {}).get('h1')),buys=number(tx.get('buys')),sells=number(tx.get('sells'))), ''
    except Exception as e:
        return None, error_name(e)

def market(address, pair=None):
    return market_detail(address,pair)[0]

def risk_detail(address):
    try:
        r = get('https://api.rugcheck.xyz/v1/tokens/'+address+'/report/summary')
        score, risks = number(r.get('score_normalised')), r.get('risks')
        if r.get('rugged') is True:
            return 'BLOCK','Rugged token'
        if score is None or not isinstance(risks,list):
            return 'UNKNOWN','Missing score or risks'
        if any(str(x.get('level','')).lower()=='danger' for x in risks):
            return 'BLOCK','Danger flag'
        return ('PASS' if score<=20 else 'BLOCK'), f'Score {score:g}; max 20'
    except Exception as e:
        return 'UNKNOWN',error_name(e)

def holders_detail(address):
    try:
        r = get('https://api.rugcheck.xyz/v1/tokens/'+address+'/report')
        rows = r.get('topHolders')
        if not isinstance(rows,list) or len(rows)<10:
            return 'UNKNOWN','Fewer than 10 holders reported'
        vals = [number(x.get('pct')) for x in rows[:10]]
        if any(v is None or v<0 or v>100 for v in vals) or sum(vals)>100.01:
            return 'UNKNOWN','Invalid holder percentages'
        return ('PASS' if max(vals)<=15 and sum(vals)<=40 else 'BLOCK'), f'Max {max(vals):.2f}% (limit 15%); top 10 {sum(vals):.2f}% (limit 40%)'
    except Exception as e:
        return 'UNKNOWN',error_name(e)

def risk(address): return risk_detail(address)[0]
def holders(address): return holders_detail(address)[0]

def check(v, fn):
    return 'UNKNOWN' if v is None else ('PASS' if fn(v) else 'BLOCK')

REQUIRED = ['Scanner','Liquidity','RugCheck','Holders','Volume','Momentum','Buy pressure','Sizer']

def agent_details(c,a):
    g = {}
    for name,key,fn,rule in [('Scanner','price',lambda x:x>0,'> 0'),('Liquidity','liq',lambda x:x>=20000,'>= 20000 USD'),('Volume','vol',lambda x:x>=10000,'>= 10000 USD'),('Momentum','change',lambda x:0<x<30,'0 < change < 30%')]:
        v=c.get(key)
        g[name]=(check(v,fn),f'{v}; required {rule}' if v is not None else 'Missing data')
    b,s=c.get('buys'),c.get('sells')
    g['Buy pressure']=(check(b if s is not None else None,lambda x:x>s),f'Buys {b}; sells {s}')
    g['Sizer']=('PASS' if a['balance']>=TRADE_SIZE else 'BLOCK',f"Balance {a['balance']:.2f}; required {TRADE_SIZE:.2f}")
    g['RugCheck']=risk_detail(c['address'])
    g['Holders']=holders_detail(c['address'])
    g['Whales']=g['Social']=('UNKNOWN','Not implemented')
    return g

def agents(c,a):
    return {k:v[0] for k,v in agent_details(c,a).items()}

def eligible(g):
    return all(g.get(k)=='PASS' for k in REQUIRED)

def valid_price(c):
    return bool(c and c.get('price') is not None and c['price']>0 and c.get('pair'))

def buy(a,c):
    k=c['address']
    if not valid_price(c) or k in a['positions'] or len(a['positions'])>=MAX_POSITIONS or a['balance']<TRADE_SIZE:
        return False
    a['positions'][k]=dict(token=c['token'],qty=TRADE_SIZE*0.99/(c['price']*1.01),cost=TRADE_SIZE,pair=c['pair'])
    a['balance']-=TRADE_SIZE
    return True

def sell(a,k,c,reason):
    if k not in a['positions'] or not valid_price(c): return False
    p=a['positions'][k]
    if c['pair']!=p['pair']: return False
    value=p['qty']*c['price']*0.99*0.99
    a['positions'].pop(k)
    a['balance']+=value
    a['history'].append(dict(token=p['token'],pnl=round(value-p['cost'],4),reason=reason,time=utc()))
    return True

def run_cycle():
    a=load_state()
    if not a['running']: return 'STOP'
    if a['logs']:
        try:
            if time.time()-datetime.fromisoformat(a['logs'][-1]['UTC']).timestamp()<55: return 'WAIT'
        except (ValueError,TypeError,KeyError): pass
    a['cycles']+=1
    passed=opened=closed=scanned=0
    for k,p in list(a['positions'].items()):
        c=market(k,p['pair'])
        if not valid_price(c): continue
        ret=p['qty']*c['price']*0.99*0.99/p['cost']-1
        if ret<=STOP_LOSS: closed+=int(sell(a,k,c,'Stop loss'))
        elif ret>=TAKE_PROFIT: closed+=int(sell(a,k,c,'Take profit'))
    addresses,errors=discover()
    counts=Counter()
    details=[]
    # Bound concurrency; evaluate all mandatory filters, even rejected candidates.
    def evaluate(k):
        c,err=market_detail(k)
        if not valid_price(c): return k,c,None,err or 'Invalid price/pair'
        return k,c,agent_details(c,{'balance':a['balance']}),''
    with ThreadPoolExecutor(max_workers=3) as pool:
        results=list(pool.map(evaluate,addresses))
    for k,c,g,err in results:
        if g is None:
            counts['Market UNKNOWN']+=1
            details.append({'token':k,'reason':err})
            continue
        scanned+=1
        g['Sizer']=('PASS' if a['balance']>=TRADE_SIZE else 'BLOCK',f"Balance {a['balance']:.2f}")
        rejected={name:f'{g[name][0]}: {g[name][1]}' for name in REQUIRED if g[name][0]!='PASS'}
        for name in rejected: counts[name+' '+g[name][0]]+=1
        details.append({'token':c['token'],'address':k,'reason':'; '.join(name+': '+v for name,v in rejected.items()) or 'PASS'})
        if eligible({name:v[0] for name,v in g.items()}):
            passed+=1
            opened+=int(buy(a,c))
    a['logs'].append({'UTC':utc(),'Tokens':scanned,'Passed':passed,'Buys':opened,'Sells':closed,'Status':'PARTIAL/SCAN ERROR' if errors else 'OK','Candidates':len(addresses),'Rejected':'; '.join(f'{k}: {v}' for k,v in counts.items()),'Source errors':'; '.join(errors),'Diagnostics':details})
    # Keep detailed diagnostics only for the latest cycle to bound database size.
    for old in a['logs'][:-1]: old.pop('Diagnostics',None)
    save_state(a)
    return dict(cycles=a['cycles'],scanned=scanned,passed=passed,opened=opened,closed=closed,balance=a['balance'],rejected=dict(counts),source_errors=errors)
