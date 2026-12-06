"""MAFF Produce Wholesale Market Daily Survey (separate from Tokyo market quotes)."""
from __future__ import annotations

from collections import defaultdict
import csv
from datetime import date, datetime, time, timedelta
from http.cookiejar import CookieJar
import io
import re
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor, Request
import zipfile
from zoneinfo import ZoneInfo

JST = ZoneInfo('Asia/Tokyo')
SOURCE = 'maff-produce-wholesale'
ORIGIN = 'https://www.seisen.maff.go.jp/seisen/bs04b040md001/'
LIST = 'BS04B040UC020SC998-Evt001.do'
BULK = 'BS04B040UC020SC001-Evt007.do'
ZIP_FORM = 'BS04B040UC020SC002-Evt001.do'
INFO = 'https://www.maff.go.jp/j/tokei/kouhyou/seika_orosi/gaiyou/index.html'
AREA = {'': ('major','主要卸売市場計'), '_1301_tokyo':('tokyo','東京都'),
        '_2701_oosaka':('osaka','大阪市')}
ITEM = {
    '30100':'大根', '30300':'にんじん', '31100':'白菜', '31500':'小松菜',
    '31700':'キャベツ', '31800':'ほうれん草', '31900':'長ねぎ',
    '33400':'レタス', '33300':'ブロッコリー', '34100':'きゅうり',
    '34300':'なす', '34400':'トマト', '34500':'ピーマン', '36100':'さつまいも',
    '36200':'じゃがいも', '36500':'やまのいも（品目計）', '36610':'玉ねぎ',
    '42000':'りんご（品目計）', '43000':'日本なし（品目計）',
    '43500':'柿（品目計）', '44100':'桃', '45000':'ぶどう（国産・品目計）',
    '45228':'ぶどう（シャインマスカット）', '46100':'いちご',
    '47000':'メロン（国産・品目計）', '49300':'キウイ（国産）',
    '50100':'バナナ（輸入）', '50800':'キウイ（輸入）', '50700':'さくらんぼ（輸入）',
    '50750':'ぶどう（輸入）', '50850':'メロン（輸入）',
}
HEADER = {'年','月','日','品目名','品目コード','産地名','産地コード','数量','価格'}
MEMBER = re.compile(r'^(\d{8})(k[yk]|t[yk])(_1301_tokyo|_2701_oosaka)?\.csv$')
NO_PRICE = {'','-','－','…','***','x','X','秘匿'}


class Client:
    """Follow the public download form; the server issues an ephemeral cookie on entry."""
    def __init__(self):
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))
        self.token = None
        self._request(LIST)
        page = self._request(BULK, {}).decode('utf-8')
        match = re.search(r'name="s027\.sessionId"\s+value="([A-Za-z0-9._-]+)"', page)
        if not match:
            raise ValueError('MAFF CSV download form has changed')
        self.token = match[1]

    def _request(self, path, form=None):
        headers = {'User-Agent':'TabemonoGraph/1.0 (public statistics)',
                   'Referer':ORIGIN + (LIST if path==BULK else BULK)}
        request = Request(ORIGIN+path,data=None if form is None else urlencode(form).encode(),headers=headers)
        for attempt in range(2):
            try:
                with self.opener.open(request,timeout=25) as response:
                    raw = response.read(4_000_001)
                if not raw or len(raw) > 4_000_000:
                    raise ValueError(f'Invalid MAFF response size: {path}')
                return raw
            except HTTPError as error:
                if attempt or error.code not in (408,429,500,502,503,504):
                    raise
            except (URLError,TimeoutError):
                if attempt:
                    raise
            sleep(2)
        raise RuntimeError('unreachable')

    def recent(self, period):
        year, month, part = period
        return self._request(ZIP_FORM,{'s027.sessionId':self.token, 's027.year':year,
            's027.month':f'{month:02}', 's027.tendays':part, 's027.chohyoFileType':'CSV'})


def _periods(today, amount):
    cursor = today
    for _ in range(amount):
        part = 1 if cursor.day<=10 else 2 if cursor.day<=20 else 3
        yield cursor.year, cursor.month, part
        cursor = cursor.replace(day=1+10*(part-1))-timedelta(days=1)


def _parse(raw, period, today):
    if not zipfile.is_zipfile(io.BytesIO(raw)):
        # On the first day of a旬 the current ZIP may not have been assembled yet.
        s=raw.decode('utf-8',errors='replace')
        if any(msg in s for msg in ('該当するデータがありません','対象のデータが存在しません','データがありません')):
            return {}, False
        raise ValueError(f'MAFF download is not a CSV archive: {period}')
    rows=defaultdict(dict)
    present=False
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if sum(f.file_size for f in z.infolist())>20_000_000:
            raise ValueError('MAFF CSV archive too large after expansion')
        for member in z.infolist():
            m=MEMBER.fullmatch(member.filename)
            if not m:
                continue
            compact, typ, area = m.groups()
            if (typ.startswith('k')) != (area is None):
                raise ValueError('MAFF file has mismatched report and city codes')
            day=date(int(compact[:4]),int(compact[4:6]),int(compact[6:]))
            if day>today or next(_periods(day,1))!=period:
                raise ValueError(f'MAFF CSV archive has unexpected day: {day}')
            present=True
            region=AREA[area or '']
            category={'y':'野菜','k':'果物'}[typ[1]]
            reader=csv.DictReader(io.StringIO(z.read(member).decode('cp932')))
            if not HEADER.issubset(reader.fieldnames or []):
                raise ValueError(f'MAFF CSV header changed: {member.filename}')
            if area and '都市コード' not in reader.fieldnames:
                raise ValueError('City-specific CSV unexpectedly missing city field')
            for r in reader:
                if not r['品目コード'] or r['産地コード'].strip() or r['産地名'].strip():
                    continue
                code=r['品目コード']
                if not re.fullmatch(r'[345][0-9]{4}',code) or code in {'30000','40000','40001','50000','39100'}:
                    continue
                published=r['品目名'].strip()
                if not published or any(w in published for w in ('その他','うち','他の')):
                    continue
                s=r['価格'].strip()
                if s in NO_PRICE or s=='0':
                    continue
                if not re.fullmatch(r'[0-9]{1,6}(?:\.[0-9]{1,3})?',s):
                    raise ValueError(f'MAFF CSV unexpected price: {code}')
                if date(int(r['年']),int(r['月']),int(r['日']))!=day:
                    raise ValueError('MAFF filename/row date mismatch')
                if area and r['都市コード']!=area.split('_')[1]:
                    raise ValueError('MAFF filename/row city mismatch')
                # Imported products with identical display names remain separate.
                name = ITEM.get(code,published + ('（輸入）' if code.startswith('5') else ''))
                ident=(f'maff-w-{region[0]}-{code}',name,category,region[1])
                when=day.isoformat()
                if when in rows[ident] and rows[ident][when] != float(s):
                    raise ValueError(f'MAFF CSV contains conflicting series values: {ident[0]} {when}')
                rows[ident][when]=float(s)
    if not rows and present:
        raise ValueError(f'MAFF CSV has no expected series: {period}')
    return rows,present


def collect(existing: dict, backfill: bool=False) -> tuple[list[dict],dict]:
    now=datetime.now(JST)
    today=now.date()
    prior={s['id']:s for s in existing.get('series',[]) if s.get('source')==SOURCE}
    prior_names={i:s['name'] for i,s in prior.items()}
    rows=defaultdict(dict)
    client=Client()
    # 36 ten-day windows: one year only on explicit request. Keep request rate
    # modest; regular polling requests exactly two small dated archives per run.
    for n,p in enumerate(_periods(today,36 if backfill else 2)):
        if n and backfill:
            sleep(0.5)
        chunk,present=_parse(client.recent(p),p,today)
        if not present and n:
            raise ValueError(f'MAFF did not publish an expected completed ZIP: {p}')
        for (sid,name,category,region), values in chunk.items():
            rows[(sid,prior_names.setdefault(sid,name),category,region)].update(values)
    if not rows:
        raise ValueError('No MAFF wholesale data returned; preserve the previous snapshot.')
    series=[dict(id=sid,name=name,category=category,mode='wholesale',region=region,unit='円/kg',
                 frequency='daily',source=SOURCE,qualifier='農水省・取引額÷取引重量（税込・日別速報）',
                 points=[[d,n] for d,n in sorted(data.items())])
            for (sid,name,category,region),data in sorted(rows.items())]
    next_check=datetime.combine(today,time(17,27),JST)
    if next_check<=now:
        next_check+=timedelta(days=1)
    return series,dict(id=SOURCE,name='農林水産省 青果物卸売市場調査（日別）',url=INFO,
        description='主要卸売市場計・東京都・大阪市の青果。日別の取引総価額を取引総重量で除した卸売価格で、東京都の市場日報（掲載中値）とは異なる統計です。翌開市日の原則15時（JST）公表。出典：農林水産省「青果物卸売市場調査」。',
        archiveUrl=ORIGIN+LIST,licenseUrl='https://www.maff.go.jp/j/use/link.html',
        frequency='daily',checkedAt=now.isoformat(),nextCheck=next_check.isoformat(),
        latest=max(s['points'][-1][0] for s in series))
