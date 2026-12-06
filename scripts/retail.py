"""Monthly tax-inclusive observed retail prices from the Statistics Bureau / e-Stat."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from html import unescape
from io import BytesIO
import math
import re
from urllib.request import Request, urlopen
from unicodedata import normalize
from zoneinfo import ZoneInfo

from openpyxl import load_workbook

SOURCE = 'estat-retail'
HOME = 'https://www.stat.go.jp/data/kouri/doukou/3.html'
BASE = 'https://www.e-stat.go.jp/stat-search/'
LIST = BASE + 'files?cycle=1&layout=datalist&page=1&tclass1val=0&toukei=00200571&tstat=000000680001'
JST = ZoneInfo('Asia/Tokyo')
MONTH = re.compile(r'(\d{4})年\s*(\d{1,2})月')
MONTH_CODES = ('110103','120406','230709','241012')
TOKYO = '東京都区部'
CITIES = {'01100', '04100', '12100', '14100', '23100', '27100', '34100', '40130'}
ARCHIVE = [
    ('000032144254', '000032144255'), # Nov 2021
    ('000040226506', '000040226507'), # Nov 2024
    ('000040372866', '000040372867'), # Nov 2025
]
OVERRIDES = {1402:"ほうれん草",1403:"白菜",1405:"長ねぎ",1414:"大根",1415:"にんじん",
             1417:"玉ねぎ",1420:"長芋",1341:"鶏卵"}

def fetch(url: str, limit=8_000_000) -> bytes:
    request = Request(url, headers={'User-Agent': 'TabemonoGraph/1.0 (public food-price statistics)'})
    with urlopen(request, timeout=40) as response:
        if not response.url.startswith('https://www.e-stat.go.jp/'):
            raise ValueError('unexpected e-Stat download redirect')
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError('e-Stat payload exceeds expected size')
    return data

def month_before(day: date, offset=1) -> date:
    n = day.year * 12 + day.month - 1 - offset
    return date(n // 12, n % 12 + 1, 1)

def discover(day: date) -> dict:
    month_param = MONTH_CODES[(day.month - 1) // 3] + f'{day.month:02}'
    raw = fetch(f'{LIST}&year={day.year}0&month={month_param}').decode()
    out = {}
    role = ''
    for mat in re.finditer(r'主要品目の(東京都区部|都市別)小売価格【[^<]*|data-value="(\d{12})"[^>]*>([^<]+)', raw):
        if mat[1]:
            role = mat[1]
        elif role:
            label = normalize('NFKC', unescape(mat[3])).strip()
            if label.startswith(('「1101', '「1001')):
                kind = ('tokyo-fresh' if label.startswith('「1101') else 'tokyo-food') if role == TOKYO else 'city'
                if role == TOKYO or label.startswith('「1001'):
                    following = raw[mat.end():mat.end()+700]
                    published = re.search(r'公開（更新）日.*?(\d{4}-\d\d-\d\d)', following, re.S)
                    if published:
                        out[kind] = (mat[2], published[1])
    return out

def month_day(value):
    match = MONTH.fullmatch(normalize('NFKC', str(value)).strip())
    if match:
        y, m = map(int, match.groups())
        return date(y, m, 1).isoformat()  # observation month, not the publication day
    return None

def revised(value):
    match = re.search(r'(\d{4})[.年/-](\d{1,2})', normalize('NFKC', str(value)))
    if match:
        return f'{int(match[1]):04}-{int(match[2]):02}'

def category(code):
    if 1100 <= code <= 1139:
        return '魚介類'
    if code in {1141, 1144, 1167, 1168}:
        return '魚介類'
    if code in {1201, 1203, 1211, 1214, 1221, 1341}:
        return '肉類・卵'
    if 1400 <= code <= 1444:
        return '野菜'
    if 1500 <= code <= 1584:
        return '果物'
    return None

def price(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        value = normalize('NFKC', value).strip()
        if not re.fullmatch(r'\d+(?:,\d{3})*(?:\.\d+)?', value):
            return None
        value = float(value.replace(',', ''))
    if isinstance(value,(float,int)) and math.isfinite(value) and 0 < value <= 100_000:
        return int(value) if value == int(value) else value

def parse(file_id, area):
    data = fetch(BASE + 'file-download?fileKind=0&statInfId=' + file_id)
    if data.startswith(b'PK\x03\x04'):
        wb = load_workbook(BytesIO(data), read_only=True, data_only=True)
        try:
            sheet = wb.active
            title = sheet.title
            sheet.reset_dimensions()
            rows = list(sheet.values)
        finally:
            wb.close()
    else:
        raise ValueError(f'e-Stat file {file_id} is not an Excel workbook')
    result = []
    if area == 'tokyo':
        if '002' not in title:
            raise ValueError('e-Stat document does not identify as Tokyo table 2')
        idx, codes = next((i,r) for i,r in enumerate(rows) if '銘柄符号' in r and '品目' not in r)
        start = codes.index('銘柄符号') + 1
        name_row = next(r for r in rows[idx+1:idx+5] if len(r)>=start and r[start-1]=='品目')
        unit_row = next(r for r in rows[idx+1:idx+5] if len(r)>=start and r[start-1]=='単位')
        change_row = next((r for r in rows[idx+1:idx+6] if len(r)>=start and r[start-1]=='銘柄改正年月'), ())
        dates_row = next(r for r in rows[idx+1:idx+10] if '時間軸（月）' in r)
        date_col = dates_row.index('時間軸（月）')
        subperiod_col = dates_row.index('旬別') if '旬別' in dates_row else None
        for col, code in enumerate(codes[start:], start):
            if not isinstance(code,int) or not category(code) or col >= len(unit_row) or col >= len(name_row):
                continue
            revision = revised(change_row[col]) if len(change_row)>col else None
            points = [(day,p) for row in rows[idx+1:] if len(row)>col and (subperiod_col is None or not row[subperiod_col])
                      and (day:=month_day(row[date_col])) and (p:=price(row[col])) is not None]
            result.append(('13100',TOKYO,code,name_row[col],unit_row[col],revision,points))
    else:
        if '001' not in title:
            raise ValueError('e-Stat document does not identify as city table 1')
        idx, header = next((i,r) for i,r in enumerate(rows) if '銘柄符号' in r and '品目' in r)
        city_header = rows[idx-1]
        date_col, code_col, name_col, unit_col = (header.index(x) for x in ('時間軸（月）','銘柄符号','品目','単位'))
        change_col = header.index('銘柄改正年月') if '銘柄改正年月' in header else None
        city_cols = [(i, str(code).zfill(5), header[i]) for i,code in enumerate(city_header)
                     if str(code).zfill(5) in CITIES and i<len(header)]
        if len(city_cols) != len(CITIES):
            raise ValueError('e-Stat table 1 missing city identifiers')
        for row in rows[idx+1:]:
            if len(row)<=unit_col: continue
            code = row[code_col]
            day = month_day(row[date_col])
            if not isinstance(code,int) or not category(code) or not day: continue
            revision = revised(row[change_col]) if change_col is not None else None
            for i, area_code, name in city_cols:
                p = price(row[i]) if i<len(row) else None
                if p is not None:
                    result.append((area_code,name,code,row[name_col],row[unit_col],revision,[(day,p)]))
    if len(result)<8:
        raise ValueError(f'e-Stat file {file_id} contains too few recognized series')
    return result

def next_check(now):
    for offset in range(3):
        month = month_before(now.date(), -offset)
        for day in (19,26):
            target = month.replace(day=day)
            friday = target + timedelta(days=4-target.weekday())
            candidate = datetime.combine(friday, time(8,30), JST)
            if candidate > now: return candidate.isoformat()
    raise AssertionError('no next release found')

def collect(existing:dict, backfill:bool=False) -> tuple[list[dict],dict]:
    now = datetime.now(JST)
    today = now.date()
    clock = now.replace(microsecond=0).isoformat()
    existing_sources = existing.get('sources',[])
    if isinstance(existing_sources,dict):
        old = existing_sources.get(SOURCE,{})
    else:
        old = next((s for s in existing_sources if s.get('id') == SOURCE),{})
    days = [month_before(today,i) for i in range(3)]
    with ThreadPoolExecutor(max_workers=3) as pool:
        current = list(pool.map(discover, days))
    current_tokyo = next((x for x in current if {'tokyo-fresh','tokyo-food'} <= x.keys()),None)
    current_city = next((x['city'] for x in current if 'city' in x),None)
    if not current_tokyo:
        raise ValueError('e-Stat index missing the latest complete Tokyo release')
    latest_files = {k: current_tokyo[k] for k in ('tokyo-fresh','tokyo-food')}
    if current_city:
        latest_files['city'] = current_city
    source = {'id':SOURCE,'name':'総務省統計局 小売物価統計調査（動向編）／e-Stat',
      'url':HOME,'frequency':'monthly',
      'licenseUrl':'https://www.e-stat.go.jp/terms-of-use',
      'archiveUrl':'https://www.stat.go.jp/data/kouri/doukou/3.html',
      'description':'都市別・東京都区部の税込実売価格。東京都区部は原則当月26日を含む週の金曜、その他の都市は翌月19日を含む週の金曜、8:30 JST公表。生鮮品の旬別速報は除外し、月次値のみ掲載。平年比などは本サイトで計算。',
      'nextCheck':next_check(now),'checkedAt':clock,
      'publishedAt':max(v[1] for v in latest_files.values()), 'resources':sorted(v[0] for v in latest_files.values())}
    if not backfill and old.get('resources') == source['resources'] and old.get('latest'):
        retained = [s for s in existing.get('series',[]) if s.get('source') == SOURCE]
        if retained:
            source['latest'] = old['latest']
            return retained, source
    selected = []
    if backfill or not old.get('latest'):
        selected = [(f,'tokyo') for batch in ARCHIVE for f in batch]
        missing = {2022,2023}
        with ThreadPoolExecutor(max_workers=2) as pool:
            for result in pool.map(discover, [date(y,11,1) for y in sorted(missing)]):
                selected.extend((result[k][0],'tokyo') for k in ('tokyo-fresh','tokyo-food') if k in result)
        if len(selected) != 10:
            raise ValueError('e-Stat archive does not contain every November reference')
        # City series use 13 monthly publications; each one contains a single observational month.
        with ThreadPoolExecutor(max_workers=3) as pool:
            for result in pool.map(discover, [month_before(today,i) for i in range(13,2,-1)]):
                if 'city' in result:
                    selected.append((result['city'][0], 'city'))
    selected.extend((r['city'][0], 'city') for r in reversed(current) if 'city' in r)
    selected.extend((v[0],'tokyo') for k,v in latest_files.items() if k.startswith('tokyo'))
    selected = list(dict.fromkeys(selected))
    with ThreadPoolExecutor(max_workers=3) as pool:
        batches = list(pool.map(lambda record: parse(*record), selected))
    series = {}
    # ISO revision boundaries differ from units; keep the earlier period separate even if the unit did not change.
    revisions = {}
    for item in existing.get('series',[]):
        match = re.fullmatch(r'estat-(\d{5})-(\d+)-(\d{4}-\d{2})', item.get('id',''))
        if match:
            revisions.setdefault((match[1],int(match[2])), set()).add(match[3])
    for batch in batches:
        for code_area, _, code, _, _, rev, _ in batch:
            if rev:
                revisions.setdefault((code_area,code), set()).add(rev)
    for batch in batches:
        for code_area, area, code, name, unit, header_revision, points in batch:
            if not name or not unit: continue
            label = OVERRIDES.get(code, normalize('NFKC', str(name)).strip())
            unit = '円/' + normalize('NFKC', str(unit)).strip().strip('()')
            ordered = sorted(revisions.get((code_area,code), ()))
            for day,p in points:
                if header_revision and day[:7] < header_revision:
                    # A revised workbook may report pre-revision values under the new unit label.
                    continue
                revision = next((r for r in reversed(ordered) if day[:7]>=r),None)
                ident = f'estat-{code_area}-{code}' + ('-'+revision if revision else '')
                rec = series.setdefault(ident,{'id':ident,'mode':'retail','frequency':'monthly',
                    'category':category(code),'region':area,'unit':unit,'source':SOURCE,'points':{}})
                if rec['unit'] != unit:
                    # Previous versions of the workbook can report an old unit without a revision cell.
                    # Do not append mismatched observations to this canonical series.
                    continue
                rec['name'] = label
                rec['qualifier'] = '小売・月次' + (f' / {revision}以降の銘柄' if revision else '')
                rec['points'][day] = p
    data = list(series.values())
    if not data:
        raise ValueError('e-Stat source returned no observations')
    for rec in data:
        rec['points'] = [[day,p] for day,p in sorted(rec['points'].items())]
    source['latest'] = max(r['points'][-1][0] for r in data)
    return data,source

