"""MAFF 10-day produce wholesale aggregates from published CSV, separate from daily prices."""
from calendar import monthrange
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime
import io
import re
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from maff_wholesale import ITEM

JST=ZoneInfo("Asia/Tokyo")
ROOT="https://www.maff.go.jp/j/tokei/syohi/shunbetu/"
ID="maff-produce-dekad"

def fetch(url, size):
    with urlopen(Request(url, headers={"User-Agent":"TabemonoGraph/1.0 (public statistics)"}),timeout=25) as r:
        out=r.read(size+1)
        if not r.geturl().startswith(ROOT) or not out or len(out)>size:
            raise ValueError(f"Unexpected MAFF data: {url}")
    return out

def list_periods(year):
    html=fetch(f"{ROOT}{year}/hinmoku.html",1_000_000).decode("utf-8")
    refs = set(re.findall(r'\b(\d{2})(\d{2})([123])h_syuyo\.csv\b',html))
    if not refs: raise ValueError(f"MAFF source index contains no CSV references: {year}")
    return sorted(((year,int(month),int(part)) for yr,month,part in refs if int(yr)==year%100))

def read_period(period):
    year, month, part = period
    filename=f"{ROOT}{year}/csv/{year%100:02}{month:02}{part}h_syuyo.csv"
    rows=list(csv.reader(io.StringIO(fetch(filename,100_000).decode("cp932")),skipinitialspace=True))
    if not any(r and "主要卸売市場計" in r[0] for r in rows[:3]):
        raise ValueError(f"Unknown MAFF CSV: {period}")
    title=next((r[0] for r in rows[:5] if r and "令和" in r[0]),"")
    if not re.search(fr"令和0*{year-2018}年0*{month}月{'上中下'[part-1]}旬",title):
        raise ValueError(f"MAFF CSV period does not match filename: {period}")
    header=next((i for i,r in enumerate(rows[:8]) if len(r)>6 and r[0]=="品目名" and "主要卸売市場計価格" in r[4]),-1)
    if header<0: raise ValueError(f"Unexpected MAFF headings: {period}")
    iso=date(year,month,{1:10,2:20,3:monthrange(year,month)[1]}[part]).isoformat()
    output={}
    for r in rows[header+1:]:
        if len(r)<7 or not re.fullmatch(r"[345][0-9]{4}",r[1]) or r[1] in {"30000","40000","40001","50000","39100"}: continue
        name=ITEM.get(r[1],r[0]+("（輸入）" if r[1][0]=="5" and "輸入" not in r[0] else ""))
        if any(x in name for x in ("その他","うち","他の","総計")): continue
        if not r[4].isdecimal() or int(r[4])<=0: continue
        price=int(r[4])
        pct=int(r[6]) if r[6].isdecimal() else 0
        prior=round(price*100/pct,8) if pct else None
        output[r[1]]=(name,[iso,price,None,prior])
    if len(output)<20: raise ValueError(f"MAFF market observation unexpectedly sparse: {period}")
    return output

def collect(existing,backfill=False):
    clock=datetime.now(JST)
    periods=list_periods(clock.year)
    existing_rows=[r for r in existing.get("series",[]) if r["source"]==ID]
    if not existing_rows or backfill or len(periods)<3:
        periods=list_periods(clock.year-1)+periods
    selected=periods[-(36 if backfill else 8 if not existing_rows else 3):]
    found=defaultdict(list)
    names={r["id"].split("-")[-1]:r["name"] for r in existing_rows}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for result in pool.map(read_period,selected):
            for code,(name,point) in result.items():
                names.setdefault(code,name)
                found[code].append(point)
    series=[dict(id=f"maff-dekad-{code}",name=names[code],category="野菜" if code.startswith("3") else "果物",
      mode="wholesale",region="主要卸売市場計",unit="円/kg",frequency="dekad",source=ID,
      qualifier="農水省・旬別（税込、取引額÷取引重量）",points=points,
      officialPriorBasis="農林水産省の公表前年同旬比（比較価格は公表比率から逆算した概算）")
      for code,points in found.items()]
    return series,dict(id=ID,name="農林水産省 青果物卸売市場調査（旬別）",
      url=f"{ROOT}index.html",archiveUrl=f"{ROOT}{clock.year}/hinmoku.html",
      licenseUrl="https://www.maff.go.jp/j/use/link.html",frequency="dekad",
      description="主要卸売市場計の青果。上旬（1〜10日）、中旬（11〜20日）、下旬（21日〜月末）の税込取引総額÷取引総重量。収録日は各旬末日。公表時刻は取得先一覧に記載がないため毎日確認。日別調査や東京都の日報とは別系列です。",
      checkedAt=clock.isoformat(),latest=max(p[-1][0] for p in found.values()))
