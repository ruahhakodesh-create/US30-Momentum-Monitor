"""Time-targeted polling of official releases. Never treat schedule as actual.
Separate capture from AI processing; no paid AI calls in capture.
"""
import argparse, concurrent.futures, csv, hashlib, io, json, os, re, time as clock
from datetime import datetime, date, time, timedelta, timezone
from urllib.parse import urlsplit
import requests
from bs4 import BeautifulSoup
from .common import DB, now, NY, stamp
from . import sources
from .market import read_feed

BLS_HOSTS=("www.bls.gov","blsmon1.bls.gov")
BLS_RELEASES={
 "CPI":("Consumer Price Index", "cpi"),
 "PPI":("Producer Price Index", "ppi"),
 "JOBS":("Employment Situation","empsit"),
 "JOLTS":("Job Openings and Labor Turnover","jolts"),
 "ECI":("Employment Cost Index","eci"),
 "PRODUCTIVITY":("Productivity and Costs","prod2"),
}
FEEDS={
 "BEA":"https://apps.bea.gov/rss/rss.xml",
 "CENSUS":"https://www.census.gov/economic-indicators/indicator.xml",
 "FED":"https://www.federalreserve.gov/feeds/press_all.xml",
}
HOSTS={"BEA":{"bea.gov","www.bea.gov","apps.bea.gov"},"CENSUS":{"census.gov","www.census.gov"},"FED":{"federalreserve.gov","www.federalreserve.gov"}}
EIA_GAS="https://ir.eia.gov/ngs/wngsr.txt"
EIA_OIL="https://ir.eia.gov/wpsr/summary.txt"
EIA_OIL_CSV="https://ir.eia.gov/wpsr/psw01.2.csv"
EIA_GAS_REPORT="https://ir.eia.gov/ngs/ngs.html"
EIA_OIL_REPORT="https://www.eia.gov/petroleum/supply/weekly/"
EIA_SCHEDULES={"EIA_GAS":"https://ir.eia.gov/ngs/schedule.html","EIA_OIL":"https://www.eia.gov/petroleum/supply/weekly/schedule.php"}
BEA_SCHEDULE="https://www.bea.gov/news/schedule"
FED_CAL="https://www.federalreserve.gov/newsevents/calendar.htm"
KEY="macro_release_watch"
CAL_KEY="macro_watch_calendar"
DATE_RE=r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4}"
TIME_RE=r"(\d{1,2}:\d{2})\s*([ap])\.?m\.?"
SLOTS=("08:30","10:00","10:30","12:00","14:00")
UA={"User-Agent":"US30 macro research monitor (official public release polling)","Accept":"*/*","Cache-Control":"no-cache"}
MAX_BYTES=3_000_000

def get(url,hosts=None):
    """Only public official endpoints; never log redirected signed URLs."""
    allowed=set(hosts or [urlsplit(url).hostname])
    try:
        # Validate each redirect before following it; EIA may redirect to its
        # own signed public release URL. No credentials sent.
        from urllib.parse import urljoin
        u=url
        for _ in range(4):
            if urlsplit(u).scheme!="https" or urlsplit(u).hostname not in allowed:return None,"UNVERIFIED_REDIRECT"
            with requests.get(u,headers=UA,timeout=(4,9),allow_redirects=False,stream=True) as r:
                if r.is_redirect:
                    u=urljoin(u,r.headers.get("Location",""));continue
                if r.status_code!=200:return None,"HTTP_"+str(r.status_code)
                raw=bytearray()
                for chunk in r.iter_content(65536):
                    raw.extend(chunk)
                    if len(raw)>MAX_BYTES:return None,"RESPONSE_TOO_LARGE"
                return bytes(raw).decode("utf-8-sig" if bytes(raw).startswith(b"\xef\xbb\xbf") else (r.encoding or "utf-8"),errors="replace"),"OK"
        return None,"REDIRECT_LIMIT"
    except Exception as e:return None,type(e).__name__

def plain(html):
    soup=BeautifulSoup(html,"html.parser")
    for x in soup.select("script,style,nav,footer,aside,form"):x.decompose()
    return soup

def dt_et(day,raw_time):
    m=re.search(TIME_RE,raw_time,re.I)
    if not m:return None
    try:
        t=datetime.strptime(m.group(1)+" "+m.group(2).upper()+"M","%I:%M %p").time()
        return datetime.combine(day,t,NY)
    except ValueError:return None

def parse_day(raw):
    m=re.search(DATE_RE,raw,re.I)
    if m:
        try:return datetime.strptime(m.group(),"%B %d, %Y").date()
        except ValueError:pass
    return None

def event_at(day,hhmm):
    return datetime.combine(day,time.fromisoformat(hhmm),NY)

def calendar_row(group,name,when,url):
    return {"group":group,"event":name,"scheduled_at":when.isoformat(),"source":url}

def bls_calendar(at):
    local=at.astimezone(NY)
    for host in BLS_HOSTS:
        url=f"https://{host}/schedule/{local.year}/{local.month:02d}_sched_list.htm"
        html,status=get(url)
        if not html:continue
        soup=plain(html);rows=[];valid=0
        for tr in soup.select("tr"):
            cells=[" ".join(x.stripped_strings) for x in tr.find_all("td")]
            if len(cells)<3:continue
            day=parse_day(cells[0]);when=dt_et(day,cells[1]) if day else None
            if not when or day.month!=local.month or day.year!=local.year:continue
            valid+=1
            for group,(label,_) in BLS_RELEASES.items():
                if cells[2].startswith(label):
                    rows.append(calendar_row("BLS_"+group,cells[2],when,url))
        # Never accept a blank/stale mirror as proof of no scheduled releases.
        if valid:
            if host!="www.bls.gov":
                modified=re.search(r"Last Modified Date:\s*("+DATE_RE+r")"," ".join(soup.stripped_strings),re.I)
                modified_day=parse_day(modified.group(1)) if modified else None
                if not modified_day or (local.date()-modified_day).days>60:return rows,"STALE_MIRROR"
            return rows,"OK"
    return [],"UNAVAILABLE"

def bea_calendar(at):
    html,status=get(BEA_SCHEDULE)
    if not html:return [],status
    rows=[];valid=0
    for tr in plain(html).select("tr"):
        cells=[" ".join(x.stripped_strings) for x in tr.find_all("td")]
        if len(cells)<2:continue
        m=re.search(r"([A-Za-z]+ \d{1,2})\s+(\d{1,2}:\d{2}\s*[AP]M)",cells[0],re.I)
        if not m:continue
        try:when=datetime.strptime(m.group(1)+" "+str(at.astimezone(NY).year)+" "+m.group(2),"%B %d %Y %I:%M %p").replace(tzinfo=NY)
        except ValueError:continue
        valid+=1
        title=cells[-1]
        if re.search(r"\bGDP\b|gross domestic product|personal income and outlays|international trade",title,re.I):
            rows.append(calendar_row("BEA",title,when,BEA_SCHEDULE))
    return rows,"OK" if valid else "UNPARSED"

def census_calendar(at):
    y=at.astimezone(NY).year
    url=f"https://www.census.gov/economic-indicators/calendar-listview-{y}.html"
    html,status=get(url)
    if not html:return [],status
    rows=[];valid=0
    for tr in plain(html).select("tr"):
        cells=[" ".join(x.stripped_strings) for x in tr.find_all("td")]
        if len(cells)<4:continue
        day=parse_day(cells[1]);when=dt_et(day,cells[2]) if day else None
        if not when or day.year!=y:continue
        valid+=1
        if re.search(r"retail|durable goods|manufacturers|residential construction|residential sales|international trade|advance economic indicators",cells[0],re.I):
            rows.append(calendar_row("CENSUS",cells[0]+" — "+cells[3],when,url))
    return rows,"OK" if valid else "UNPARSED"

def eia_calendar(at,group):
    # Derive holiday exceptions from the publisher's table, including shifts
    # crossing the week boundary. If the table is blocked, schedule is unknown,
    # and standard windows are merely probes, not asserted releases.
    url=EIA_SCHEDULES[group];html,status=get(url)
    if not html:return [],status
    local=at.astimezone(NY).date();normal=2 if group=="EIA_OIL" else 3
    soup=plain(html);exceptions={};valid=0
    for tr in soup.select("tr"):
        cells=[" ".join(x.stripped_strings) for x in tr.find_all("td")]
        if len(cells)<4:continue
        oil=group=="EIA_OIL"
        day=parse_day(cells[1] if oil else cells[0])
        when=dt_et(day,cells[3] if oil else cells[2]) if day else None
        if not when:continue
        valid+=1
        # Oil lists the observation week ending; gas lists only alternative date.
        ref=parse_day(cells[0]) if oil else day-timedelta(days=(day.weekday()-4)%7)
        if not ref:continue
        if not oil and day.weekday()==4:ref-=timedelta(days=7)
        exceptions[ref]=when
    if not valid:return [],"UNPARSED"
    # Require the table to cover this year before relying on normal dates.
    if not any(w.year==local.year for w in exceptions.values()):return [],"STALE_SCHEDULE"
    rows=[]
    for offset in range(-7,9):
        ref=local+timedelta(days=offset)
        if ref.weekday()!=4:continue
        normal_date=ref+timedelta(days=5 if normal==2 else 6)
        when=exceptions.get(ref,event_at(normal_date,"10:30"))
        if local-timedelta(days=1)<=when.date()<=local+timedelta(days=7):
            r=calendar_row(group,"Weekly petroleum stocks" if group=="EIA_OIL" else "Weekly natural gas storage",when,url)
            r["reference_week"]=ref.isoformat();rows.append(r)
    return rows,"OK"

def fed_calendar(at):
    local=at.astimezone(NY)
    url=f"https://www.federalreserve.gov/newsevents/{local.year}-{local.strftime('%B').lower()}.htm"
    html,status=get(url)
    if not html:return [],status
    # The current Fed calendar is a monthly list, not weekday headings.
    # Restrict parsing to the FOMC section; date cells are explicit day numbers.
    soup=plain(html)
    lines=list(soup.stripped_strings)
    if not any(f"{local.strftime('%B')} {local.year}"==x for x in lines):return [],"UNPARSED"
    try:start=lines.index("FOMC Meetings")+1
    except ValueError:return [],"OK"
    end=next((k for k in range(start,len(lines)) if lines[k] in ("Board Meetings","Statistical Releases","Other","Speeches","Testimony","Announcements")),len(lines))
    section=lines[start:end]
    rows=[]
    for n,line in enumerate(section):
        if not re.fullmatch(r"2:00\s*p\.?m\.?",line,re.I):continue
        stop=next((k for k in range(n+1,len(section)) if re.fullmatch(TIME_RE,section[k],re.I)),len(section))
        block=section[n+1:stop]
        if not any(re.fullmatch(r"FOMC (Meeting|Minutes)",v,re.I) for v in block):continue
        days=[int(v) for v in block if re.fullmatch(r"\d{1,2}",v)]
        if len(days)!=1:continue
        try:day=date(local.year,local.month,days[0])
        except ValueError:continue
        name="FOMC Minutes" if any(v=="FOMC Minutes" for v in block) else "FOMC monetary policy statement"
        rows.append(calendar_row("FED",name,event_at(day,"14:00"),url))
    return rows,"OK" if rows else "UNPARSED"

def calendar(db,at,refresh=False):
    prior=sources.state(db,CAL_KEY)
    try:
        age=(at-datetime.fromisoformat(prior["at"])).total_seconds()
        if not refresh and 0<=age<4*3600:return prior
    except (KeyError,ValueError,TypeError):pass
    funcs={"BLS":bls_calendar,"BEA":bea_calendar,"CENSUS":census_calendar,
           "EIA_OIL":lambda t:eia_calendar(t,"EIA_OIL"),"EIA_GAS":lambda t:eia_calendar(t,"EIA_GAS"),"FED":fed_calendar}
    rows=[];health={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures={k:pool.submit(f,at) for k,f in funcs.items()}
        for k,f in futures.items():
            try:items,status=f.result()
            except Exception as e:items,status=[],type(e).__name__
            rows.extend(items);health[k]=status
    result={"at":at.isoformat(),"entries":rows,"health":health}
    sources.put(db,CAL_KEY,result)
    return result

def window(at,cal):
    """Pick only the closest slot; a delayed start is explicitly bounded.
    Unknown calendar may permit a probe; it does not assert an event.
    """
    loc=at.astimezone(NY)
    choices=[event_at(loc.date(),s) for s in SLOTS]
    eligible=[t for t in choices if -timedelta(minutes=12)<=t-loc<=timedelta(minutes=17)]
    if not eligible:return None,[]
    target=min(eligible,key=lambda x:abs((x-loc).total_seconds()))
    slot=target.strftime("%H:%M")
    due=[r for r in cal.get("entries",[]) if abs((datetime.fromisoformat(r["scheduled_at"])-target).total_seconds())<60]
    health=cal.get("health",{})
    # The Fed feed is checked at 14:00 for monetary policy releases, not a
    # claim that every day is an FOMC day.
    fallback=[]
    if slot in ("08:30","10:00"):
        if health.get("BLS")!="OK":
            fallback.extend("BLS_"+k for k in (("CPI","PPI","JOBS","ECI","PRODUCTIVITY") if slot=="08:30" else ("JOLTS",)))
        if health.get("BEA")!="OK" and slot=="08:30":fallback.append("BEA")
        if health.get("CENSUS")!="OK":fallback.append("CENSUS")
    if slot=="14:00" and health.get("FED")!="OK":fallback.append("FED")
    if slot in ("10:30","12:00") and loc.weekday() in (0,1,2,3,4):
        # If publisher calendar inaccessible, allow the two holiday/normal
        # windows but only admit an actually current observation.
        for g in ("EIA_OIL","EIA_GAS"):
            if health.get(g)!="OK" and ((g=="EIA_OIL" and ((loc.weekday()==2 and slot=="10:30") or (loc.weekday()==3 and slot=="12:00"))) or (g=="EIA_GAS" and ((loc.weekday()==3 and slot=="10:30") or (loc.weekday() in (2,4) and slot=="12:00")))):fallback.append(g)
    groups={r["group"] for r in due}
    due.extend({"group":g,"event":g+" release probe","scheduled_at":target.isoformat(),"source":None,"probe_only":True} for g in fallback if g not in groups)
    return target,due

def extract_bls(html,group,target,at,url):
    text=" ".join(plain(html).stripped_strings)
    # Match the embargo sentence itself, never a later 'next release' date.
    m=re.search(r"embargoed\s+until.{0,220}?("+DATE_RE+r")",text,re.I)
    if not m:return None
    day=parse_day(m.group(1));when=dt_et(day,m.group()) if day else None
    if not when or when.date()!=target.astimezone(NY).date() or abs((when-target).total_seconds())>60 or when>at:return None
    label=BLS_RELEASES[group.removeprefix("BLS_")][0]
    if not re.search(re.escape(label),text,re.I) or not re.search(r"\d+(?:\.\d+)?\s*(?:percent|million|thousand|,000)",text,re.I):return None
    return {"title":label+" — "+when.date().isoformat(),"url":url,"excerpt":text[max(0,m.start()-80):m.start()+7000],
            "publication_time":when.isoformat(),"publication_precision":"TIMESTAMP","reference_period":None}

def get_bls(group,target,at):
    path=BLS_RELEASES[group.removeprefix("BLS_")][1]
    result={}
    for host in BLS_HOSTS:
        url=f"https://{host}/news.release/{path}.nr0.htm"
        html,status=get(url,hosts=BLS_HOSTS);result[host]=status
        if html:
            doc=extract_bls(html,group,target,at,url)
            if doc:return doc,"OK"
            result[host]="NOT_CURRENT_RELEASE"
    return None,";".join(result.values())

def feed_docs(group,target,at):
    rows,meta=read_feed("fast_"+group.lower(),FEEDS[group],at,wide=False,official=True)
    found=[]
    for row in rows:
        try:published=datetime.fromisoformat(row["published_at"].replace("Z","+00:00"))
        except (ValueError,TypeError):continue
        if published<target-timedelta(minutes=2) or published>at:continue
        p=row["payload"];title=p["title"];url=p["url"]
        if group=="FED" and not re.search(r"FOMC|Federal Open Market Committee|monetary policy statement",title,re.I):continue
        if group=="BEA" and not re.search(r"gross domestic product|\bGDP\b|personal income|outlays|international trade",title,re.I):continue
        if group=="CENSUS" and not re.search(r"retail|durable goods|manufacturers|residential|housing|trade|advance economic",title,re.I):continue
        if urlsplit(url).hostname not in HOSTS[group]:continue
        html,status=get(url,HOSTS[group])
        if not html:continue
        soup=plain(html);main=soup.find("article") or soup.find("main") or soup.select_one("[role=main]")
        if main is None:continue
        paragraphs=[" ".join(x.stripped_strings) for x in main.select("p,li,table")]
        body="\n".join(x for x in paragraphs if 35<len(x)<12000)
        if len(body)<250 or not re.search(r"\d",body):continue
        found.append({"title":title,"url":url,"excerpt":body[:8500],"publication_time":published.isoformat(),
                       "publication_precision":"TIMESTAMP","reference_period":None})
    return found,("OK" if found else meta.get("status","UNAVAILABLE") if meta.get("status") not in ("OK","NO_RECENT_ITEMS") else "NOT_CURRENT_RELEASE")

def week_ref(target,scheduled):
    if scheduled.get("reference_week"):
        return date.fromisoformat(scheduled["reference_week"])
    day=target.astimezone(NY).date()
    # Previous Friday (not today if an unusual Friday release).
    return day-timedelta(days=(day.weekday()-4)%7 or 7)

def parse_eia_gas(text,target,at,scheduled):
    # EIA public TXT has explicit totals for the two reference weeks.
    m=re.search(r"Total\s*\((\d{1,2}/\d{1,2}/\d{2,4})\):\s*[\d,.-]+\s*Bcf",text,re.I)
    if not m or not re.search(r"Net change:\s*[-+]?[\d,.]+\s*Bcf",text,re.I):return None
    try:ref=datetime.strptime(m.group(1),"%m/%d/%y" if len(m.group(1).split("/")[-1])==2 else "%m/%d/%Y").date()
    except ValueError:return None
    if ref!=week_ref(target,scheduled) or at<target:return None
    return {"title":"EIA natural gas storage — week ending "+ref.isoformat(),"url":EIA_GAS,"excerpt":text.strip()[:5000],
            "publication_time":None,"publication_precision":"API_OBSERVED_AT","reference_period":ref.isoformat()}

def csv_dates(text):
    result=[]
    for m in re.finditer(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b|"+DATE_RE,text,re.I):
        raw=m.group()
        for fmt in ("%m/%d/%Y","%m/%d/%y","%Y-%m-%d","%B %d, %Y"):
            try:result.append(datetime.strptime(raw,fmt).date());break
            except ValueError:pass
    return result

def parse_eia_oil_summary(text,target,at,scheduled):
    if at<target or "<html" in text[:500].lower():return None
    match=re.search(r"(?:for the )?week ending\s+("+DATE_RE+r")",text,re.I)
    ref=parse_day(match.group(1)) if match else None
    if ref!=week_ref(target,scheduled):return None
    if not re.search(r"commercial crude oil inventories.{0,200}?\d[\d,.]*\s+million barrels",text,re.I|re.S):return None
    return {"title":"EIA petroleum stocks — week ending "+ref.isoformat(),"url":EIA_OIL,"excerpt":text.strip()[:8500],
            "publication_time":None,"publication_precision":"API_OBSERVED_AT","reference_period":ref.isoformat()}

def parse_eia_oil_csv(text,target,at,scheduled):
    if at<target:return None
    ref=week_ref(target,scheduled)
    day=target.astimezone(NY).date().isoformat()
    rows=list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    selected=[]
    ids={"WCESTUS1","WGTSTUS1","WDISTUS1","WCRFPUS2","WCESCUS2","WCRRIUS2"}
    for row in rows:
        if row.get("Release_Date")!=day or row.get("Date")!=ref.isoformat() or row.get("Frequency")!="Weekly" or row.get("Sourcekey") not in ids:continue
        if sources.num(row.get("Value")) is None:continue
        selected.append({k:row.get(k) for k in ("Release_Date","Date","Description","Sourcekey","Frequency","Value","Units")})
    if not any(r["Sourcekey"]=="WCESTUS1" for r in selected):return None
    return {"title":"EIA petroleum stocks — week ending "+ref.isoformat(),"url":EIA_OIL_CSV,
            "excerpt":json.dumps(selected,ensure_ascii=False),"publication_time":day,"publication_precision":"DATE","reference_period":ref.isoformat()}

def parse_eia_oil(text,target,at,scheduled):
    if at<target or "<html" in text[:500].lower():return None
    lines=list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    if len(lines)<5:return None
    head="\n".join(",".join(r) for r in lines[:12])
    ref=week_ref(target,scheduled)
    dates=csv_dates(head)
    # The current week must appear in the table header, not a footer or note.
    if ref not in dates or any(d>ref for d in dates if d<=at.astimezone(NY).date()):return None
    selected=[r for r in lines if re.search(r"crude oil|gasoline|distillate|commercial|strategic petroleum|refinery",",".join(r),re.I)]
    if not selected or not any(re.search(r"\d",",".join(r)) for r in selected):return None
    excerpt=head+"\n"+"\n".join(",".join(r) for r in selected[:40])
    return {"title":"EIA petroleum balance — week ending "+ref.isoformat(),"url":EIA_OIL,"excerpt":excerpt[:9000],
            "publication_time":None,"publication_precision":"API_OBSERVED_AT","reference_period":ref.isoformat()}

def probe(group,target,scheduled,at):
    if group.startswith("BLS_"):
        d,status=get_bls(group,target,at);return ([d] if d else []),status
    if group in FEEDS:return feed_docs(group,target,at)
    if group in ("EIA_GAS","EIA_OIL"):
        u=EIA_GAS if group=="EIA_GAS" else EIA_OIL
        text,status=get(u,{"ir.eia.gov"})
        if not text:return [],status
        doc=(parse_eia_gas if group=="EIA_GAS" else parse_eia_oil_summary)(text,target,at,scheduled)
        # The oil CSV is a second official format, used only if the summary
        # returned successfully but its format/current period was unusable.
        if not doc and group=="EIA_OIL":
            csv_text,csv_status=get(EIA_OIL_CSV,{"ir.eia.gov"})
            if csv_text:doc=parse_eia_oil_csv(csv_text,target,at,scheduled)
            elif csv_status in ("HTTP_403","HTTP_429"):return [],csv_status
        return ([doc] if doc else []),"OK" if doc else "NOT_CURRENT_RELEASE"
    return [],"UNSUPPORTED"

def as_event(group,doc,target,at,scheduled):
    # Same reference period/source is idempotent across retries. Ordinary
    # BLS API revisions have their own distinct transition identifiers.
    identity=[group,doc.get("reference_period")] if group in ("EIA_OIL","EIA_GAS") and doc.get("reference_period") else [group,doc["url"],doc.get("reference_period"),doc.get("publication_time"),doc["title"]]
    uid=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
    published=doc.get("publication_time") or at.isoformat()
    evidence={**doc,"group":group,"scheduled_at":target.isoformat(),"schedule_source":scheduled.get("source"),
              "observed_at":at.isoformat(),"origin":"DIRECT_MACRO_RELEASE","schedule_confirmed":not scheduled.get("probe_only",False)}
    return {"id":uid,"first_seen":at.isoformat(),"published_at":published,
            "payload":{"title":doc["title"],"url":doc["url"],"publisher":group.split("_")[0],"theme":"macro_release_"+group.lower(),
                       "snippet":doc["excerpt"][:350],"source_type":"OFFICIAL","feed":"macro_release","publication_time":doc.get("publication_time"),
                       "publication_precision":doc["publication_precision"],"macro_release_evidence":evidence}}

def direct_evidence(row):
    p=row.get("payload") or {};e=p.get("macro_release_evidence")
    if p.get("feed")!="macro_release" or p.get("source_type")!="OFFICIAL" or not isinstance(e,dict):return []
    g=e.get("group");u=e.get("url");host=urlsplit(u or "").hostname
    valid=(g in HOSTS and host in HOSTS[g]) or (str(g).startswith("BLS_") and host in BLS_HOSTS) or (g=="EIA_GAS" and u==EIA_GAS) or (g=="EIA_OIL" and u in (EIA_OIL,EIA_OIL_CSV))
    if not valid or not e.get("excerpt") or e.get("origin")!="DIRECT_MACRO_RELEASE":return []
    try:
        observed=datetime.fromisoformat(e["observed_at"])
        if observed.tzinfo is None or observed>now()+timedelta(minutes=2):return []
    except (ValueError,TypeError,KeyError):return []
    return [{k:e.get(k) for k in ("url","excerpt","publication_time","publication_precision","observed_at","scheduled_at","reference_period","origin","schedule_confirmed","group")}]

def watch(db,at=None,wait=True):
    at=at or now()
    # The existing 15-minute external cron starts the preceding cycle.
    # Refresh the cached calendar even outside the window, for budget planning.
    cal=calendar(db,at)
    target,due=window(at,cal)
    result={"at":at.isoformat(),"target":target.isoformat() if target else None,"calendar_health":cal.get("health"),"status":"NO_SCHEDULED_WINDOW","events":0,"sources":{}}
    if not target or not due:return result
    # Do not pay runner minutes to wait for speculative releases. Oil standard
    # Wednesday window is an explicitly documented exception to this rule.
    if target>now() and all(r.get("probe_only") for r in due) and not any(r["group"]=="EIA_OIL" and target.astimezone(NY).weekday()==2 and target.strftime("%H:%M")=="10:30" for r in due):
        return {**result,"status":"UNCONFIRMED_SLOT_WAIT_FOR_CRON"}
    prior=sources.state(db,KEY)
    if prior.get("target")==target.isoformat() and prior.get("status")=="CAPTURED" and not any(v.get("status") not in ("OK","HTTP_403","HTTP_429") for v in prior.get("sources",{}).values()):
        return {**result,"status":"ALREADY_CAPTURED"}
    groups={r["group"]:r for r in due}
    # Never sleep beyond the bounded window. Poll only after the scheduled
    # time; independent parallel fetches each >=20 seconds apart.
    if wait and target>now():clock.sleep(min(1020,max(0,(target-now()).total_seconds())))
    if now()<target:return {**result,"status":"BEFORE_RELEASE"}
    until=target+timedelta(minutes=3)
    pending=set(groups);events={}
    while pending:
        t=now()
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            jobs={g:pool.submit(probe,g,target,groups[g],t) for g in pending}
            for g,f in jobs.items():
                try:docs,status=f.result()
                except Exception as e:docs,status=[],type(e).__name__
                result["sources"][g]={"status":status,"checked_at":stamp()}
                for doc in docs:
                    observed=now()
                    e=as_event(g,doc,target,observed,groups[g]);events[e["id"]]=e
                if docs or "HTTP_403" in status or "HTTP_429" in status:pending.discard(g)
        # Store immediately, before any paid analysis or remaining retries.
        if events:
            sources.upsert_events(db,list(events.values()))
            # Briefly accommodate simultaneous releases; never wait the full
            # window on unrelated sources after a first valid document.
            if len(events)==1:until=min(until,now()+timedelta(seconds=25))
        if not wait or now()>=until or not pending:break
        clock.sleep(min(20,max(0,(until-now()).total_seconds())))
    result.update(status="CAPTURED" if events else "NO_CURRENT_RELEASE",events=len(events),event_ids=list(events),completed_at=stamp())
    sources.put(db,KEY,result)
    return result


def reserved_budget(cal,at):
    """Preserve capacity for one important scheduled release, not extra spend.
    Confirmed releases get a reserve. Inaccessible calendars only use narrow
    conventional probe windows; they do not assert a publication.
    """
    loc=at.astimezone(NY)
    utc_day=at.astimezone(timezone.utc).date()
    # Reserve for the next release in the *same UTC budget day*.
    for row in cal.get("entries",[]):
        try:t=datetime.fromisoformat(row["scheduled_at"])
        except (ValueError,TypeError,KeyError):continue
        if at<t and t.astimezone(timezone.utc).date()==at.astimezone(timezone.utc).date():return .60
    # At Sunday evening UTC the Monday US session shares the UTC budget day
    # only when local time has already crossed UTC midnight. Avoid guessing
    # holidays: reserve conservatively for common windows on missing calendars.
    # A UTC day starts during the preceding US evening. Evaluate that UTC
    # day's actual NY release slots even before local midnight.
    health=cal.get("health",{})
    d=utc_day
    if d.weekday()<=4:
        fallback=[]
        if any(health.get(k)!="OK" for k in ("BLS","BEA","CENSUS")):fallback.append("10:00")
        if d.weekday() in (2,3) and any(health.get(k)!="OK" for k in ("EIA_OIL","EIA_GAS")):fallback.append("12:00")
        if health.get("FED")!="OK":fallback.append("14:00")
        if any(at<event_at(d,s) and event_at(d,s).astimezone(timezone.utc).date()==utc_day for s in fallback):return .60
    return 0.0

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--probe",action="store_true",help="inspect public source transport/calendar, without writing or signaling")
    a=parser.parse_args()
    if a.probe:
        at=now()
        for name,f in (("BLS",bls_calendar),("BEA",bea_calendar),("CENSUS",census_calendar),("FED",fed_calendar),("EIA_OIL",lambda t:eia_calendar(t,"EIA_OIL")),("EIA_GAS",lambda t:eia_calendar(t,"EIA_GAS"))):
            rows,status=f(at)
            upcoming=[r for r in rows if at<=datetime.fromisoformat(r["scheduled_at"])<=at+timedelta(days=7)]
            print("CALENDAR",name,status,json.dumps(upcoming,ensure_ascii=False),flush=True)
        for label,url in (("EIA_GAS",EIA_GAS),("EIA_OIL_SUMMARY",EIA_OIL),("EIA_OIL_CSV",EIA_OIL_CSV),("EIA_GAS_REPORT",EIA_GAS_REPORT)):
            text,status=get(url,{"ir.eia.gov"})
            print("TRANSPORT",label,status,"bytes",len(text or ""),"sample",repr((text or "")[:450]) if status=="OK" and label!="EIA_GAS_REPORT" else "",flush=True)
        return
    result=watch(DB())
    print("MACRO_WATCH",json.dumps(result,ensure_ascii=False),flush=True)
    output=os.getenv("GITHUB_OUTPUT")
    if output:
        with open(output,"a") as f:f.write("captured="+("true" if result.get("events") else "false")+"\n")
if __name__=="__main__":main()
