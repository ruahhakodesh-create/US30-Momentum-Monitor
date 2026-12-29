"""Daily 30-component data, primary SEC sources, analyst expectations."""
import os, re, time
from urllib.parse import urljoin, urlsplit
from datetime import timedelta
import requests
import yfinance as yf
from bs4 import BeautifulSoup
from .common import now,stamp,clean,num,get_json,roster,NY

def sec_get(url):
    host=urlsplit(url).hostname
    if host not in ("www.sec.gov","data.sec.gov"):raise ValueError("Unexpected SEC host")
    ua=os.getenv("SEC_USER_AGENT")
    if not ua:raise ValueError("Missing SEC_USER_AGENT")
    time.sleep(.25)
    r=requests.get(url,headers={"User-Agent":ua,"Accept-Encoding":"gzip, deflate"},timeout=25)
    r.raise_for_status()
    return r
def sec_tickers():
    data=sec_get("https://www.sec.gov/files/company_tickers.json").json()
    return {r["ticker"]:int(r["cik_str"]) for r in data.values()}
def extract_excerpt(html):
    soup=BeautifulSoup(html,"html.parser")
    for x in soup(["script","style","noscript","ix:hidden"]):x.decompose()
    text=" ".join(soup.stripped_strings)
    terms=r"guidance|outlook|expects|forecast|anticipates|net sales|revenue|operating margin|earnings per share|adjusted EPS|cash flow|backlog|CET1|capital ratio|medical cost ratio"
    hits=[]
    for m in re.finditer(terms,text,re.I):
        a=max(0,m.start()-100);b=min(len(text),m.end()+350)
        if hits and a<=hits[-1][1]:hits[-1]=(hits[-1][0],min(max(b,hits[-1][1]),hits[-1][0]+900))
        else:hits.append((a,b))
    # Preserve separate outlook and results excerpts, not a financial interpretation.
    ranked=sorted(hits,key=lambda ab:(bool(re.search(r"guidance|outlook|expects|forecast|CET1",text[ab[0]:ab[1]],re.I)),len(re.findall(r"\d",text[ab[0]:ab[1]]))),reverse=True)
    return [{"start":a,"end":b,"text":text[a:b]} for a,b in sorted(ranked[:10])]
def sec_company(cik):
    data=sec_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()["filings"]["recent"]
    filings=[]; earnings=[];periodic=[]; seen=set()
    cutoff=now().date()
    for i,form in enumerate(data.get("form",[])):
        row={k:v[i] for k,v in data.items() if isinstance(v,list) and len(v)>i}
        date=row.get("filingDate","");acc=row.get("accessionNumber","")
        if not re.fullmatch(r"\d{10}-\d{2}-\d{6}",acc):continue
        from datetime import date as dtdate
        try:age=(cutoff-dtdate.fromisoformat(date)).days
        except ValueError:continue
        if age<0 or age>400:continue
        base=f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-','')}/"
        item={"form":form,"date":date,"accepted_at":row.get("acceptanceDateTime"),"report_date":row.get("reportDate"),"items":row.get("items"),"url":base+row["primaryDocument"],"index_url":base+acc+"-index.html"}
        if age<=14 and form in ("8-K","8-K/A","10-K","10-Q"):filings.append(item)
        if form=="8-K" and "2.02" in str(row.get("items")) and len(earnings)<2:
            k=row.get("reportDate") or date
            if k not in seen:earnings.append(item);seen.add(k)
        if form in ("10-K","10-Q") and not periodic:periodic.append(item)
    reports=[]
    for item in earnings:
        try:
            index=BeautifulSoup(sec_get(item["index_url"]).text,"html.parser")
            urls=[]
            for tr in index.select("tr"):
                cols=tr.find_all("td")
                if len(cols)<4 or not cols[3].get_text(strip=True).upper().startswith("EX-99"):continue
                a=cols[2].find("a",href=True)
                if a:
                    url=urljoin(item["index_url"],a["href"])
                    if urlsplit(url).hostname=="www.sec.gov" and "/Archives/edgar/data/" in url and not urlsplit(url).query:urls.append(url)
            for url in list(dict.fromkeys(urls))[:2] or [item["url"]]:
                try:reports.append({**item,"document_url":url,"excerpts":extract_excerpt(sec_get(url).text),"status":"EXCERPTS_VERIFY_ORIGINAL"})
                except Exception as e:reports.append({**item,"document_url":url,"status":type(e).__name__})
        except Exception as e:reports.append({**item,"status":type(e).__name__})
    return {"recent_filings":filings,"latest_periodic":periodic,"earnings_reports":reports}
METHODS={"eps_trend":"get_eps_trend","eps_revisions":"get_eps_revisions","earnings_estimate":"get_earnings_estimate","revenue_estimate":"get_revenue_estimate","earnings_history":"get_earnings_history","calendar":"get_calendar","recommendations":"get_recommendations","price_targets":"get_analyst_price_targets"}
INFO_KEYS="shortName longName sector industry financialCurrency currency forwardPE trailingPE priceToSalesTrailing12Months recommendationKey recommendationMean numberOfAnalystOpinions targetMeanPrice targetMedianPrice targetHighPrice targetLowPrice regularMarketPrice regularMarketTime".split()
def company(ticker,ciks):
    t=yf.Ticker(ticker); out={"ticker":ticker,"source":"Yahoo Finance","retrieved_at":stamp(),"errors":{},"period_identity":"VERIFY fiscal dates and GAAP basis; no inference from labels alone"}
    for k,m in METHODS.items():
        try:
            data=getattr(t,m)();out[k]=clean(data)
            if data is None or (hasattr(data,"__len__") and len(data)==0):out["errors"][k]="EMPTY"
        except Exception as e:out["errors"][k]=type(e).__name__
    try:
        info=t.get_info();out["info"]={k:clean(info.get(k)) for k in INFO_KEYS}
    except Exception as e:out["errors"]["info"]=type(e).__name__
    try:
        h=t.history(period="5d",interval="1d",auto_adjust=False,raise_errors=True)
        if len(h):
            # Weight is based on quoted close, never adjusted total return.
            out["weight_price"]=num(h.Close.iloc[-1]);out["weight_price_at"]=str(h.index[-1])
        else:out["errors"]["history"]="EMPTY"
    except Exception as e:out["errors"]["history"]=type(e).__name__
    try:
        news=t.get_news(count=8) or [];out["news"]=[]
        for n in news:
            c=n.get("content",n)
            url=(c.get("canonicalUrl") or {}).get("url") or c.get("link")
            out["news"].append({"title":c.get("title"),"published_at":c.get("pubDate") or c.get("providerPublishTime"),"url":url,"publisher":(c.get("provider") or {}).get("displayName") if isinstance(c.get("provider"),dict) else c.get("publisher"),"snippet":str(c.get("summary") or "")[:350]})
    except Exception as e:out["errors"]["news"]=type(e).__name__
    try:out["sec_evidence"]=sec_company(ciks[ticker])
    except Exception as e:out["errors"]["sec"]=type(e).__name__
    return out
FRED="DFF DGS2 DGS10 T10Y2Y BAMLH0A0HYM2 VIXCLS DTWEXBGS DCOILWTICO DHHNGSP MORTGAGE30US ICSA UNRATE CPIAUCSL PCEPILFE RSAFS INDPRO PAYEMS PPIACO".split()
def macro_daily():
    key=os.getenv("FRED_API_KEY");out={}
    if not key:return {"status":"MISSING_FRED_KEY"}
    for sid in FRED:
        try:
            r=get_json("https://api.stlouisfed.org/fred/series/observations",params={"series_id":sid,"api_key":key,"file_type":"json","sort_order":"desc","limit":25})
            out[sid]={"url":"https://fred.stlouisfed.org/series/"+sid,"observations":[{"date":x["date"],"value":num(x["value"])} for x in r["observations"]]}
        except Exception as e:out[sid]={"error":type(e).__name__}
    return out
def run_daily(db):
    tickers,meta=roster();at=stamp();day=now().astimezone(NY).date().isoformat()
    try:ciks=sec_tickers()
    except Exception:ciks={}
    rows=[]
    for t in tickers:
        out=company(t,ciks);rows.append(out);print(t,"fields",len(out),"missing",",".join(out["errors"]),flush=True)
    from .sources import fmp_daily, FMP_FIELDS
    supplements=fmp_daily(db,tickers)
    for r in rows:r["fmp"]=supplements[r["ticker"]]
    # Do not publish a new date for a completely failed data acquisition.
    # Partial stock-level gaps remain explicit for the 30-stock assessment.
    if not any(any(r.get(k) for k in ("eps_trend","earnings_estimate","revenue_estimate","recommendations","earnings_history"))
               or any((r.get("fmp") or {}).get("data",{}).values()) for r in rows):
        raise RuntimeError("Daily collection returned no usable fundamental data")
    fmp_coverage={k:sum(r["fmp"]["status"].get(k)=="OK" for r in rows) for k in FMP_FIELDS}
    fmp_status={k:dict(__import__("collections").Counter(r["fmp"]["status"].get(k,"MISSING") for r in rows)) for k in FMP_FIELDS}
    prices=[r.get("weight_price") for r in rows]
    valid=all(p is not None and p>0 for p in prices) and len(set(r.get("weight_price_at") for r in rows))==1
    total=sum(prices) if valid else None
    for r in rows:r["approx_index_weight"]=r.get("weight_price")/total if total else None
    db.upsert("fundamental_daily",[{"day":day,"ticker":r["ticker"],"captured_at":at,"payload":r} for r in rows])
    from .market import collect_events
    events,event_status=collect_events(db,wide=True)
    ctx={"roster":tickers,"roster_meta":meta,"weights_complete":valid,"weight_method":"same-session quoted closing prices / sum; secondary membership must be verified","fred":macro_daily(),"fmp_coverage":fmp_coverage,"fmp_status":fmp_status,"event_sources":event_status,"events_saved":events}
    db.upsert("daily_context",[{"day":day,"captured_at":at,"payload":ctx}])
    counts={k:sum(k in r and k not in r["errors"] for r in rows) for k in list(METHODS)+["sec_evidence","info"]}
    return {"tickers":len(rows),"coverage":counts,"fmp_coverage":fmp_coverage,"fmp_status":fmp_status,"weights_complete":valid,"roster_status":meta["status"],"events":events,"event_sources":event_status}

# A daily input is a prerequisite, not a separately guaranteed external task.
# Market and daily dispatches share the collector concurrency group.
DAILY_KEY="hourly_daily"
DAILY_ATTEMPT="hourly_daily_attempt"

def current_snapshot(db,at):
    """Check actual persisted data; a dispatch marker alone proves nothing."""
    day=at.astimezone(NY).date().isoformat()
    ctx=next(iter(db.get("daily_context",{"select":"day,payload","order":"day.desc","limit":"1"})),{})
    roster=(ctx.get("payload") or {}).get("roster") or []
    if ctx.get("day")!=day or len(roster)!=30 or len(set(roster))!=30:
        return False
    rows=db.get("fundamental_daily",{"day":"eq."+day,"select":"ticker","limit":"31"})
    return len(rows)==30 and {r["ticker"] for r in rows}==set(roster)

def ensure_daily(db,at=None):
    """One free refresh per trading day; retry a failed refresh next hourly slot."""
    from . import analysis_window as aw,sources
    at=at or now()
    if not aw.is_open(at):return {"status":"NOT_DUE"}
    local=at.astimezone(aw.WARSAW)
    day=local.date().isoformat()
    slot=local.strftime("%Y-%m-%dT%H")
    if current_snapshot(db,at):
        return {"status":"ALREADY_REFRESHED","day":day}
    if sources.state(db,DAILY_ATTEMPT).get("slot")==slot:
        return {"status":"RETRY_NEXT_HOUR","day":day}
    sources.put(db,DAILY_ATTEMPT,{"slot":slot,"status":"STARTED","at":stamp()})
    try:
        summary=run_daily(db)
        if not current_snapshot(db,at):
            raise RuntimeError("Daily snapshot verification failed")
        sources.put(db,DAILY_KEY,{"day":day,"at":stamp()})
        sources.put(db,DAILY_ATTEMPT,{"slot":slot,"status":"REFRESHED","at":stamp()})
        result={**summary,"status":"REFRESHED","day":day}
        # Retention is housekeeping, not evidence that the refresh failed.
        try:db.rpc("monitor_retention")
        except Exception as exc:result["retention_error"]=type(exc).__name__
        return result
    except Exception as exc:
        error=str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__
        sources.put(db,DAILY_ATTEMPT,{"slot":slot,"status":"FAILED","error":error[:180],"at":stamp()})
        return {"status":"FAILED","day":day,"error":error[:180]}
