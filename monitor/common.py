"""Shared data utilities. No LLM or trading endpoints."""
import os, json, math, re, time
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
import pandas as pd
import requests
from bs4 import BeautifulSoup
NY=ZoneInfo("America/New_York")
BASELINE="AAPL AMGN AMZN AXP BA CAT CRM CSCO CVX DIS GOOGL GS HD HON IBM JNJ JPM KO MCD MMM MRK MSFT NKE NVDA PG SHW TRV UNH V WMT".split()
ROSTER_URL="https://en.wikipedia.org/wiki/Dow_Jones_Industrial_Average"
def now(): return datetime.now(timezone.utc)
def stamp(): return now().isoformat()
def clean(x):
    if isinstance(x,pd.DataFrame):
        return clean(x.rename_axis("_row").reset_index().to_dict("records"))
    if isinstance(x,pd.Series): return clean(x.to_dict())
    if isinstance(x,dict): return {str(k):clean(v) for k,v in x.items()}
    if isinstance(x,(list,tuple)): return [clean(v) for v in x]
    if isinstance(x,(datetime,pd.Timestamp)): return x.isoformat()
    if hasattr(x,"item"):
        try: return clean(x.item())
        except Exception: pass
    if isinstance(x,float) and not math.isfinite(x): return None
    if x is pd.NA or x is pd.NaT: return None
    if x is None or isinstance(x,(str,int,float,bool)): return x
    return str(x)
def num(x):
    try:
        v=float(x)
        return v if math.isfinite(v) else None
    except (ValueError,TypeError): return None
def get_json(url,**kw):
    r=requests.get(url,timeout=25,**kw); r.raise_for_status(); return r.json()
def roster():
    try:
        r=requests.get(ROSTER_URL,headers={"User-Agent":"Mozilla/5.0 US30 research"},timeout=20);r.raise_for_status()
        soup=BeautifulSoup(r.text,"html.parser")
        for table in soup.select("table.wikitable"):
            rows=table.find_all("tr")
            if not rows: continue
            heads=[x.get_text(" ",strip=True).lower() for x in rows[0].find_all(["th","td"])]
            ix=next((i for i,h in enumerate(heads) if h in ("symbol","ticker","ticker symbol")),None)
            if ix is None: continue
            tickers=[]
            for row in rows[1:]:
                cols=row.find_all(["td","th"],recursive=False)
                if len(cols)>ix:
                    t=cols[ix].get_text(" ",strip=True).split()[0]
                    if re.fullmatch(r"[A-Z.\-]{1,6}",t):tickers.append(t)
            if len(set(tickers))==30:
                return sorted(set(tickers)),{"status":"SECONDARY_SOURCE_VERIFY_OFFICIAL","url":ROSTER_URL,"retrieved_at":stamp()}
        raise ValueError("roster table missing")
    except Exception as e:
        return BASELINE,{"status":"FALLBACK_UNVERIFIED","baseline_date":"2026-12-11","error":type(e).__name__}
class DB:
    def __init__(self):
        self.url=os.environ["SUPABASE_URL"].rstrip("/")+"/rest/v1"
        key=os.environ["SUPABASE_SECRET_KEY"]
        self.s=requests.Session()
        self.s.headers.update({"apikey":key,"Content-Type":"application/json"})
        if not key.startswith("sb_secret_"): self.s.headers["Authorization"]="Bearer "+key
    def call(self,method,path,**kw):
        r=self.s.request(method,self.url+"/"+path,timeout=35,**kw)
        if not r.ok: raise RuntimeError("Data API "+path.split("?")[0]+" HTTP "+str(r.status_code))
        return r.json() if r.content else None
    def upsert(self,table,rows,ignore=False):
        if not rows:return
        self.call("POST",table,json=clean(rows),headers={"Prefer":"resolution="+("ignore-duplicates" if ignore else "merge-duplicates")+",return=minimal"})
    def get(self,table,params):return self.call("GET",table,params=params)
    def rpc(self,name):return self.call("POST","rpc/"+name,json={})
def technical(h):
    if h is None or len(h)<26:return {"status":"INSUFFICIENT_BARS"}
    h=h.dropna(subset=["Close"]); c=h.Close
    if len(c)<26:return {"status":"INSUFFICIENT_BARS"}
    d=c.diff(); up=d.clip(lower=0).ewm(alpha=1/14,adjust=False,min_periods=14).mean(); dn=(-d.clip(upper=0)).ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    rsi=100-100/(1+up/dn.replace(0,float("nan")))
    rsi=rsi.mask((dn==0)&(up>0),100).mask((dn==0)&(up==0),50)
    macd=c.ewm(span=12,adjust=False).mean()-c.ewm(span=26,adjust=False).mean()
    tr=pd.concat([h.High-h.Low,(h.High-c.shift()).abs(),(h.Low-c.shift()).abs()],axis=1).max(axis=1)
    atr=tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    out={"status":"OK","bar_at":str(c.index[-1]),"close":num(c.iloc[-1]),"rsi14":num(rsi.iloc[-1]),"macd":num(macd.iloc[-1]),"macd_signal":num(macd.ewm(span=9,adjust=False).mean().iloc[-1]),"atr14":num(atr.iloc[-1])}
    for n in (1,5,10,20):
        out["return_"+str(n)+"_pct"]=num((c.iloc[-1]/c.iloc[-n-1]-1)*100) if len(c)>n else None
    if "Volume" in h:out["volume_ratio20"]=num(h.Volume.iloc[-1]/h.Volume.iloc[-21:-1].mean())
    return out
