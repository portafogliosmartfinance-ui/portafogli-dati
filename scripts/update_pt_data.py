#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Aggiorna i dati aggregati per i grafici dello shop.

- growth / smooth / dynamic : indice del portafoglio MODELLO vs BENCHMARK di mercato.
- flow                       : RENDITA cumulata (cedole e dividendi generati, in % del capitale),
                               = total-return / price-return - 1. È un portafoglio da reddito.

Scrive SOLO dati aggregati (nessun ticker, nessun peso) in  data/pt-data.json.
Nessuna API key. Dipendenze: solo standard library. Fonte NAV per ISIN: justETF.

Le COMPOSIZIONI dei portafogli (ISIN + pesi) sono il prodotto riservato dello shop:
NON sono incluse in questo repository. Vengono lette dalla variabile d'ambiente
PT_MODEL_JSON (in GitHub Actions: il secret PT_MODEL_JSON).
"""
import json, os, sys, time, ssl, urllib.request
from datetime import datetime, date, timedelta
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

OUT = os.path.join(os.path.dirname(__file__), "..", "data", "pt-data.json")

# ------------------------------------------------------------------ config riservata
_CFG = os.environ.get("PT_MODEL_JSON", "").strip()
if not _CFG:
    raise SystemExit("PT_MODEL_JSON mancante: imposta il secret con le composizioni dei portafogli.")
try:
    _cfg = json.loads(_CFG)
except Exception as e:
    raise SystemExit(f"PT_MODEL_JSON non e' JSON valido: {e}")

CASH       = _cfg.get("cash", "__CASH__")
EQ_BENCH   = _cfg["eq_bench"]     # azionario benchmark (Vanguard FTSE All-World)
BOND_BENCH = _cfg["bond_bench"]   # obbligazionario benchmark (Amundi Core Global Aggregate Bond)
MODEL      = _cfg["model"]
BENCH_EQ   = _cfg["bench_eq"]     # quota azionaria benchmark per i growth (flow escluso)

KIND = {"growth":"growth", "smooth":"growth", "dynamic":"growth", "flow":"income"}
WINDOWS = ["1W","YTD","1A","5A","10A","MAX"]

# ------------------------------------------------------------------ fetch
_ctx = ssl.create_default_context(); _ctx.check_hostname=False; _ctx.verify_mode=ssl.CERT_NONE
_cache = {}
_CACHE_DIR=os.environ.get("PT_CACHE_DIR")  # se impostata, cache NAV su disco (utile per reti instabili)
def fetch_nav(isin, divs=True):
    key=(isin, divs)
    if key in _cache: return _cache[key]
    cpath=os.path.join(_CACHE_DIR, f"{isin}_{'d' if divs else 'p'}.json") if _CACHE_DIR else None
    if cpath and os.path.exists(cpath):
        try:
            raw=json.load(open(cpath, encoding="utf-8"))
            out={datetime.strptime(k,"%Y-%m-%d").date():float(v) for k,v in raw.items()}
            if out: _cache[key]=out; return out
        except Exception: pass
    url=(f"https://www.justetf.com/api/etfs/{isin}/performance-chart"
         f"?locale=en&currency=EUR&valuesType=MARKET_VALUE&reduceData=false"
         f"&includeDividends={'true' if divs else 'false'}")
    last=None
    for attempt in range(6):
        try:
            req=urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0","Accept":"application/json"})
            with urllib.request.urlopen(req, timeout=40, context=_ctx) as r:
                d=json.loads(r.read().decode("utf-8"))
            out={}
            for pt in d.get("series", []):
                try: out[datetime.strptime(pt["date"],"%Y-%m-%d").date()]=float(pt["value"]["raw"])
                except Exception: pass
            if not out: raise ValueError("serie vuota")
            _cache[key]=out
            if cpath:
                try:
                    os.makedirs(_CACHE_DIR, exist_ok=True)
                    json.dump({d.isoformat():v for d,v in out.items()}, open(cpath,"w",encoding="utf-8"))
                except Exception: pass
            return out
        except Exception as e:
            last=e; time.sleep(2.0*(attempt+1))
    raise RuntimeError(f"impossibile scaricare un ISIN (divs={divs}): {last}")

# ------------------------------------------------------------------ util serie
def union_dates(*maps):
    s=set()
    for m in maps: s |= set(m.keys())
    return sorted(s)

def fill_on(grid, s):
    out={}; sk=sorted(s.items()); idx=0; cur=None
    for dte in grid:
        while idx < len(sk) and sk[idx][0] <= dte:
            cur=sk[idx][1]; idx+=1
        out[dte]=cur
    return out

def portfolio_index(grid, filled, weights, start):
    tot=sum(weights.values()); w={k:v/tot*100.0 for k,v in weights.items()}
    base={k:filled[k][start] for k in w if k!=CASH}
    out=[]
    for dte in grid:
        if dte < start: continue
        acc=0.0; ok=True
        for k,wk in w.items():
            if wk==0: continue
            if k==CASH: acc += wk
            else:
                v=filled[k][dte]; b=base[k]
                if v is None or b in (None,0): ok=False; break
                acc += wk*(v/b)
        if ok: out.append((dte, acc/100.0*100.0))
    return out

def window_start(win, end):
    if win=="1W":  return end - timedelta(days=7)
    if win=="YTD": return date(end.year,1,1)
    if win=="1A":  return end - timedelta(days=365)
    if win=="5A":  return end - timedelta(days=365*5)
    if win=="10A": return end - timedelta(days=365*10)
    return None

def val_at(series, d):
    for dte,v in series:
        if dte>=d: return v
    return None

def downsample(series):
    if len(series)<=500:
        return [[d.isoformat(), round(v,2)] for d,v in series]
    cut=series[-1][0]-timedelta(days=420); out=[]
    for i,(d,v) in enumerate(series):
        if d>=cut or i%5==0 or i==0 or i==len(series)-1:
            out.append([d.isoformat(), round(v,2)])
    return out

def growth_payload(series, end):
    ch={}
    for win in WINDOWS:
        ws = window_start(win,end) if win!="MAX" else series[0][0]
        if series[0][0] <= ws:
            sv=val_at(series,ws)
            if sv: ch[win]=round((series[-1][1]/sv-1)*100,2)
    if len(series)>=2: ch["today"]=round((series[-1][1]/series[-2][1]-1)*100,2)
    return {"series":downsample(series), "change":ch}

def income_payload(series, end):
    # series = rendita cumulata % dall'inizio (parte da 0). change = rendita accumulata nella finestra.
    ch={}
    for win in WINDOWS:
        ws = window_start(win,end) if win!="MAX" else series[0][0]
        if series[0][0] <= ws:
            sv=val_at(series,ws)
            if sv is not None: ch[win]=round(series[-1][1]-sv,2)
    return {"series":downsample(series), "change":ch}

# ------------------------------------------------------------------ main
def main():
    # ISIN a total-return (modelli + benchmark)
    tot_isins=set([EQ_BENCH,BOND_BENCH])
    for w in MODEL.values(): tot_isins |= {k for k in w if k!=CASH}
    tot_isins=sorted(tot_isins)
    print(f"Scarico {len(tot_isins)} ETF (total return)...")
    tot={}
    for i,isin in enumerate(tot_isins):
        tot[isin]=fetch_nav(isin,True)
        print(f"  [{i+1}/{len(tot_isins)}] ok: {len(tot[isin])} punti"); time.sleep(0.2)

    # ISIN a price-return per la rendita di flow
    flow_isins=[k for k in MODEL["flow"] if k!=CASH]
    print(f"Scarico {len(flow_isins)} ETF (price return, per rendita Flow)...")
    pr={}
    for isin in flow_isins:
        pr[isin]=fetch_nav(isin,False); time.sleep(0.2)

    grid=union_dates(*tot.values())
    filled={k:fill_on(grid,tot[k]) for k in tot}
    end=grid[-1]

    # Data di partenza COMUNE a tutti i portafogli growth: cosi' il tasto MAX confronta
    # lo stesso identico periodo per ognuno (niente distorsioni da storici di lunghezza
    # diversa: p.es. le crypto di Growth partono solo dal 2021 e trainano tutti a quella data).
    common_growth=max(min(tot[EQ_BENCH].keys()), min(tot[BOND_BENCH].keys()))
    for gk in (k for k in MODEL if KIND[k]=="growth"):
        common_growth=max(common_growth, max(min(tot[k].keys()) for k in MODEL[gk] if k!=CASH))
    print(f"Start comune growth: {common_growth.isoformat()}")

    out={"updated":datetime.utcnow().replace(microsecond=0).isoformat()+"Z",
         "end_date":end.isoformat(),
         "note":"Solo dati aggregati. Valori indicizzati; performance passate non indicative di risultati futuri.",
         "portfolios":{}}

    for key,weights in MODEL.items():
        if KIND[key]=="growth":
            common=common_growth
            eqw=BENCH_EQ[key]
            m=growth_payload(portfolio_index(grid,filled,weights,common), end)
            b=growth_payload(portfolio_index(grid,filled,{EQ_BENCH:eqw,BOND_BENCH:100-eqw},common), end)
            wins=[w for w in WINDOWS if w in m["change"] and w in b["change"]]
            out["portfolios"][key]={"type":"growth","windows":wins,"start":common.isoformat(),
                                    "model":m,"benchmark":b}
            print(f"{key:8s} [growth] {wins}  MAX modello={m['change'].get('MAX')}% bench={b['change'].get('MAX')}%")
        else:  # income (flow)
            gf=union_dates(*[tot[k] for k in flow_isins], *[pr[k] for k in flow_isins])
            fT={k:fill_on(gf,tot[k]) for k in flow_isins}
            fP={k:fill_on(gf,pr[k]) for k in flow_isins}
            start=max(min(tot[k].keys()) for k in flow_isins)
            wnc={k:v for k,v in weights.items() if k!=CASH}
            T=dict(portfolio_index(gf,fT,wnc,start))
            P=dict(portfolio_index(gf,fP,wnc,start))
            inc=[]
            for dte in gf:
                if dte in T and dte in P and P[dte]:
                    inc.append((dte,(T[dte]/P[dte]-1)*100.0))
            pay=income_payload(inc, end)
            wins=[w for w in WINDOWS if w in pay["change"]]
            out["portfolios"][key]={"type":"income","windows":wins,"start":start.isoformat(),
                                    "income":pay}
            print(f"{key:8s} [income] {wins}  rendita MAX={pay['change'].get('MAX')}%")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    payload=json.dumps(out,ensure_ascii=False,separators=(",",":"))
    with open(OUT,"w",encoding="utf-8") as f:
        f.write(payload)
    # versione JS (variabile globale) per funzionare anche in apertura file:// (doppio clic)
    JS_OUT=OUT[:-5]+".js" if OUT.endswith(".json") else OUT+".js"
    with open(JS_OUT,"w",encoding="utf-8") as f:
        f.write("window.PT_DATA="+payload+";")
    print(f"\nScritto {OUT} ({os.path.getsize(OUT)//1024} KB) + {os.path.basename(JS_OUT)}")

if __name__=="__main__":
    sys.exit(main())
