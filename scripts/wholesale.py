"""Tokyo Metropolitan Central Wholesale Market CC BY historical and daily results."""
from __future__ import annotations

import csv
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
import io
import math
import re
from statistics import median
from time import sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

TZ = ZoneInfo('Asia/Tokyo')
SOURCE = 'tokyo-market'
ARCHIVE = 'https://www.opendata.metro.tokyo.lg.jp/shijyou'
DAILY = 'https://www.shijou-nippo.metro.tokyo.lg.jp/SN'
KINDS = {
    'fresh': ('大田', 'Sei/Sei_K2.csv', '販売結果（青果・大田）'),
    'fish': ('豊洲', 'Sui/Sui_K1.csv', '販売結果（水産・豊洲）')
}
VEG = [
    ('cabbage','キャベツ','キャベツ'), ('napa','はくさい','白菜'),
    ('daikon','だいこん','大根'), ('onion','たまねぎ','玉ねぎ'),
    ('potato','じゃがいも','じゃがいも'), ('carrot','にんじん','にんじん'),
    ('lettuce','レタス','レタス'), ('tomato','トマト','トマト'),
    ('cucumber','きゅうり','きゅうり'), ('eggplant','なす','なす'),
    ('spinach','ほうれんそう','ほうれん草'), ('leek','ねぎ','長ねぎ'),
    ('pepper','ピーマン','ピーマン'), ('broccoli','ブロッコリー','ブロッコリー'),
    ('yam','ながいも','長芋'), ('kabocha','かぼちゃ','かぼちゃ'),
    ('turnip','かぶ','かぶ'), ('komatsuna','こまつな','小松菜'),
    ('sweet-potato','さつまいも','さつまいも'), ('burdock','ごぼう','ごぼう'),
    ('asparagus','アスパラガス','アスパラガス'), ('okura','オクラ','オクラ'),
    ('green-bean','いんげん','いんげん'), ('corn','とうもろこし','とうもろこし')
]
# (stable id, published item, display, exact variety when applicable)
FRUIT = [
    ('apple','りんご','りんご','ふじ'), ('mandarin','みかん','みかん','温州みかん'),
    ('house-mandarin','みかん','みかん','ハウスみかん'),
    ('banana','バナナ','バナナ',''), ('strawberry','いちご','いちご','とちおとめ'),
    ('tochiaika','いちご','いちご','とちあいか'), ('grape','ぶどう','ぶどう','デラウェア'),
    ('muscat','ぶどう','ぶどう','シャインマスカット'),
    ('pear','なし','梨','幸水'), ('hosui','なし','梨','豊水'),
    ('la-france','西洋なし','洋梨','ラ・フランス'),
    ('peach','もも','桃',''), ('kiwi','キウイ','キウイ',''),
    ('watermelon','すいか','すいか',''), ('cherry','さくらんぼ','さくらんぼ','佐藤錦'),
    ('persimmon','かき','柿','富有'), ('mango','マンゴー','マンゴー','')
]
FISH = [
    ('tuna','まぐろ（生鮮）','まぐろ（生鮮・国内）','','せり・入札','domestic'),
    ('frozen-tuna','まぐろ（冷凍）','まぐろ（冷凍）','','せり・入札',''),
    ('salmon','さけます類','さけます類','シロサケ','相対',''),
    ('salt-salmon','塩さけ','塩さけ','ベニサケ','相対',''),
    ('mackerel','さば','さば','','相対',''),
    ('horse-mackerel','あじ','あじ','中','相対',''),
    ('sardine','いわし','いわし','','相対',''),
    ('saury','さんま','さんま','生','相対',''),
    ('yellowtail','ぶり・わらさ','ぶり','ブリ','相対',''),
    ('bonito','かつお','かつお','','相対',''),
    ('cod','たら類','たら類','生','相対',''),
    ('shrimp','しばえび','しばえび','','せり・入札',''),
    ('squid','するめいか','するめいか','','相対',''),
    ('octopus','冷たこ','たこ（冷凍）','煮','相対','')
]
RULES = {}
for key, item, name in VEG:
    RULES[('fresh','野菜',item,'','相対')] = (key, name, '野菜', '', '')
for key, item, name, variety in FRUIT:
    RULES[('fresh','果実',item,variety,'相対')] = (key, name, '果物', variety, '')
for key, item, name, variety, method, origin in FISH:
    RULES[('fish','',item,variety,method)] = (key, name, '魚介類', variety, origin)


def _read(url: str, *, allowed_missing: bool = False, ceiling: int = 56_000_000, retries: int = 2) -> bytes | None:
    for attempt in range(retries):
        try:
            with urlopen(Request(url, headers={'User-Agent':'TabemonoGraph/1.0 (public price data)'}), timeout=20) as res:
                content = res.read(ceiling+1)
                if not content or len(content) > ceiling:
                    raise ValueError(f'Unexpected file size: {url}')
                return content
        except HTTPError as error:
            if error.code == 404 and allowed_missing:
                return None
            if error.code not in (408, 429, 500, 502, 503, 504) or attempt == retries-1:
                raise
        except OSError as error:
            if attempt == retries-1:
                raise RuntimeError(f"Could not read {url}: {error}") from error
        sleep(attempt + 1)
    raise RuntimeError(f"Could not read {url}")


def _clean(s: str) -> str:
    s = s.strip()
    return '' if s in {'－','-','–','―','…','---'} else s


def _positive(text: str) -> float | None:
    text = _clean(text)
    if not text:
        return None
    if not re.fullmatch(r'(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?', text):
        raise ValueError(f'Unexpected numeric field: {text}')
    n = float(text.replace(',', ''))
    return n if n > 0 else None


def _record(bucket: dict, kind: str, day: str, category: str, item: str, variety: str,
            method: str, origin: str, qty: str, mid: str) -> None:
    rule = RULES.get((kind, category if kind=='fresh' else '', item, _clean(variety), method))
    if not rule:
        return
    key, name, cat, var, origin_rule = rule
    if origin_rule == 'domestic' and ('海外' in origin or not _clean(origin)):
        return
    price = _positive(mid)
    if price is None:
        return
    weight = _positive(qty) if kind=='fresh' else 1
    if weight is None:
        raise ValueError(f'Missing lot weight with quoted price: {day} {item}')
    per_kg = price / weight
    if not math.isfinite(per_kg) or not 0 < per_kg < 10_000_000:
        raise ValueError(f'Implausible unit price: {day} {item} {per_kg}')
    entry = bucket.setdefault(key, {'meta': (name,cat,var,method,kind), 'values': defaultdict(dict)})
    # A single matched quote per prefecture/lot, explicitly not a volume-weighted price.
    ident = (origin, weight)
    existing = entry['values'][day].get(ident)
    if existing is not None and existing != per_kg:
        # Original publications can list multiple rows for a source label; retain distinct values.
        ident = (origin, weight, per_kg)
    entry['values'][day][ident] = per_kg


def _archive(year: int, kind: str) -> dict:
    url = f'{ARCHIVE}/{year}/result_price_{kind}.csv'
    raw = _read(url)
    bucket = {}
    file = csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
    variants = '品種' if kind=='fresh' else '銘柄'
    required = {'分類','市場','日付','種別','品名','販売方法','産地','中値(円)',variants}
    if kind=='fresh':
        required.add('単位')
    if not required.issubset(file.fieldnames or []):
        raise ValueError(f'Unrecognized historical schema: {url}')
    count=0
    first, end = date(year,4,1), date(year+1,4,1)
    for r in file:
        if r['市場'] != KINDS[kind][0]:
            continue
        day = date.fromisoformat(r['日付'])
        if not first <= day < end or day > datetime.now(TZ).date():
            raise ValueError(f'Unexpected archive trading date: {url}: {day}')
        count+=1
        _record(bucket, kind, day.isoformat(), r['種別'], r['品名'], r[variants],
                r['販売方法'], r['産地'], r.get('単位',''), r['中値(円)'])
    if not count or not bucket:
        raise ValueError(f'Empty market after filtering: {url}')
    return bucket


def _live(day: date, kind: str) -> dict:
    mk, suffix, title = KINDS[kind]
    url = f'{DAILY}/{day:%Y%m}/{day:%Y%m%d}/{suffix}'
    raw = _read(url, allowed_missing=True, ceiling=1_000_000)
    if raw is None:
        return {}
    chars = raw.decode('cp932')
    if chars.lstrip().startswith('<'):
        if '404' in chars or 'お探し' in chars or '存在しません' in chars:
            return {}
        raise ValueError(f'Market returned HTML rather than CSV: {url}')
    file = csv.reader(io.StringIO(chars))
    first_rows = [next(file, []), next(file, [])]
    era_day = re.compile(r'(?:令和\s*(\d+)|平成\s*(\d+))年\s*(\d+)月\s*(\d+)日')
    match = era_day.search(' '.join(' '.join(r) for r in first_rows))
    if not first_rows[0] or first_rows[0][0].strip() != title or match is None:
        raise ValueError(f'Unrecognized daily export: {url}')
    reiwa, heisei, month, d = match.groups()
    if date(int(reiwa)+2018 if reiwa else int(heisei)+1988,int(month),int(d)) != day:
        raise ValueError(f'Market returned wrong date: {url}')
    bucket, product, method, category, columns = {}, '', '', '', None
    for r in file:
        if not r or len(r) == 1:
            product, method, category, columns = '', '', r[0].split('（',1)[0].strip() if r else '', None
            continue
        if r[0] == '品名':
            columns = {v:i for i,v in enumerate(r)}
            needed = {'品名','販売方法','産地','中値(円)'} | ({'品種','単位'} if kind=='fresh' else {'銘柄'})
            if not needed.issubset(columns):
                raise ValueError(f'Unrecognized daily quote schema: {url}')
            continue
        if columns is None or len(r) <= max(columns.values()):
            continue
        row = {col:r[i].strip() for col,i in columns.items()}
        if row['品名']:
            product, method = row['品名'], ''
        if row['販売方法']:
            method = row['販売方法']
        _record(bucket, kind, day.isoformat(), category, product, row.get('品種',row.get('銘柄','')),
                method, row['産地'], row.get('単位',''), row['中値(円)'])
    if not bucket and '休市' not in chars:
        raise ValueError(f'No expected quotes in trading day export: {url}')
    return bucket


def collect(existing: dict, backfill: bool=False) -> tuple[list[dict],dict]:
    now = datetime.now(TZ)
    today = now.date()
    fiscal = today.year if today.month >= 4 else today.year-1
    prior = [s for s in existing.get('series',[]) if s.get('source')==SOURCE]
    initial = backfill or not prior
    consolidated = {}

    def merge(bucket):
        for key, entry in bucket.items():
            agg = consolidated.setdefault(key, {'meta': entry['meta'], 'points':{}})
            for day, vals in entry['values'].items():
                agg['points'][day] = round(median(vals.values()), 2)

    # Annual files need only be read on initial seeding / explicit backfill. The daily
    # results site is used after that; only recheck a small overlap for corrections.
    if initial:
        for year in range(max(2021,fiscal-5),fiscal+1):
            for kind in KINDS:
                try:
                    merge(_archive(year,kind))
                except HTTPError as error:
                    if year != fiscal or error.code != 404:
                        raise
    previous_latest = max((s['points'][-1][0] for s in prior if s.get('points')), default='')
    recent_start = today - timedelta(days=12 if initial else 3)
    if previous_latest and not initial:
        recent_start = max(today-timedelta(days=14),
                           min(recent_start, date.fromisoformat(previous_latest)-timedelta(days=2)))
    recent = [recent_start + timedelta(days=d) for d in range((today-recent_start).days+1)]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for bucket in pool.map(lambda row: _live(*row), [(day, kind) for day in recent for kind in KINDS]):
            merge(bucket)
    if not consolidated:
        raise ValueError('No historical or recent wholesale observations returned')

    output=[]
    for key, entry in sorted(consolidated.items()):
        name, category, variety, method, kind = entry['meta']
        qualifier = '・'.join(s for s in (variety,method,'産地別中値の中央値（換算・速報値）') if s)
        output.append(dict(id='tokyo-wholesale-'+key,name=name,category=category,mode='wholesale',
                           region=KINDS[kind][0]+'市場',unit='円/kg',source=SOURCE,frequency='daily',
                           qualifier=qualifier,points=[[day,price] for day,price in sorted(entry['points'].items())]))
    next_check = datetime.combine(today, time(18,17), TZ)
    if next_check <= now:
        next_check += timedelta(days=1)
    return output, dict(id=SOURCE,name='東京都中央卸売市場日報',
        url='https://www.shijou-nippo.metro.tokyo.lg.jp/Information.html',
        description='大田（青果）・豊洲（水産）。取引日の販売結果は通常15:30〜17:30 JSTに公表。公表中値から固定の販売方法と品種を抽出し、青果の荷姿価格を円/kgに換算したうえで、掲載産地・荷姿別の中値の中央値を表示。数量加重平均ではありません。公表済み年度別オープンデータと直近の日報CSVを使用（掲載の空白期間あり、休市・非公表日は補間なし）。出典：東京都中央卸売市場。年度別データはCC BY、速報値。',
        archiveUrl='https://catalog.data.metro.tokyo.lg.jp/dataset/t000013d2000000034',
        licenseUrl='https://creativecommons.org/licenses/by/4.0/deed.ja',
        frequency='daily',nextCheck=next_check.isoformat(),checkedAt=now.isoformat(),
        latest=max(s['points'][-1][0] for s in output))
