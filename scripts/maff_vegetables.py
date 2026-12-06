"""MAFF weekly nationwide sampled retail prices (official XLSX)."""
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from io import BytesIO
from math import isfinite
import re
import unicodedata
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from openpyxl import load_workbook

JST = ZoneInfo("Asia/Tokyo")
ID = "maff-weekly-vegetables"
INDEX = "https://www.maff.go.jp/j/zyukyu/anpo/kouri/k_yasai/h22index.html"
ARCHIVE = urljoin(INDEX, "y_past.html")
LICENSE = "https://www.maff.go.jp/j/use/link.html"
ITEMS = {
    "キャベツ": ("cabbage", "キャベツ"),
    "ねぎ": ("negi", "長ねぎ"),
    "レタス": ("lettuce", "レタス"),
    "ばれいしょ": ("potato", "じゃがいも"),
    "たまねぎ": ("onion", "玉ねぎ"),
    "きゅうり": ("cucumber", "きゅうり"),
    "トマト": ("tomato", "トマト"),
    "にんじん": ("carrot", "にんじん"),
    "はくさい": ("chinese-cabbage", "白菜"),
    "だいこん": ("daikon", "大根"),
    "ほうれんそう": ("spinach", "ほうれん草"),
    "なす": ("eggplant", "なす"),
}
CURRENT = set(list(ITEMS)[:10])
JDATE = r"(令和|平成)(元|[0-9]+)年\s*([0-9]+)月\s*([0-9]+)日"
LIMIT = 3_000_000


def parse_date(text):
    match = re.search(JDATE, unicodedata.normalize("NFKC", str(text)))
    if not match:
        return None
    era, year, month, day = match.groups()
    return date((2018 if era == "令和" else 1988) + (1 if year == "元" else int(year)),
                int(month), int(day))


def get(url):
    host = urlsplit(url)
    if host.scheme != "https" or host.hostname != "www.maff.go.jp" or not host.path.startswith("/j/zyukyu/anpo/kouri/k_yasai/"):
        raise ValueError("unexpected MAFF link")
    with urlopen(Request(url, headers={"User-Agent": "TABEMONO-GRAPH/1.0 (public statistics)"}), timeout=45) as response:
        final = urlsplit(response.geturl())
        if final.hostname != host.hostname or final.scheme != "https":
            raise ValueError("unexpected MAFF redirect")
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("MAFF resource exceeds byte limit")
    return data


class Index(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.links, self.text, self.href, self.label = [], [], None, []
        self.feed(html.decode("utf-8"))

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href = dict(attrs).get("href")
            self.label = []

    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            self.links.append((self.href, " ".join(self.label)))
            self.href = None

    def handle_data(self, data):
        self.text.append(data)
        if self.href:
            self.label.append(data)


def workbook_link(index, base, keyword):
    found = [urljoin(base, href) for href, label in index.links
             if urlsplit(href).path.endswith(".xlsx") and keyword in label]
    if len(found) != 1:
        raise ValueError("official MAFF workbook link missing or ambiguous")
    return found[0]


def parse_tab(sheet, *, current, ratio):
    rows = iter(sheet.iter_rows(values_only=True))
    title = next(rows)[0]
    if not isinstance(title, str) or ("平年比" if ratio else "円/kg") not in title:
        raise ValueError("unexpected MAFF workbook title")
    cols = {value: col for col, value in enumerate(next(rows)) if value in ITEMS}
    if not (CURRENT if current else set(ITEMS)) <= cols.keys():
        raise ValueError("MAFF workbook missing required headings")
    observations, previous = {}, None
    for row in rows:
        raw_date = unicodedata.normalize("NFKC", str(row[0]))
        if not raw_date.startswith(("令和", "平成")):
            continue
        day = parse_date(raw_date)
        if day is None or (previous and day <= previous):
            raise ValueError(f"invalid or disordered MAFF week: {raw_date}")
        previous = day
        for item, col in cols.items():
            value = row[col]
            if value is None or str(value).strip() in {"", "-", "－", "―", "…"}:
                continue
            # A known corrupt archive cell is not a usable official comparison.
            if ratio and not current and day == date(2018, 12, 17) and item == "たまねぎ" and value == "\x82\x94":
                continue
            if type(value) not in (int, float) or not isfinite(value) or not 0 < value <= (20 if ratio else 100_000):
                raise ValueError(f"unexpected {item} value for {day}: {value!r}")
            observations[(item, day)] = value
    if len(observations) < 500:
        raise ValueError("incomplete MAFF workbook")
    return observations


def parse_workbook(data, *, current):
    book = load_workbook(BytesIO(data), read_only=True, data_only=True)
    try:
        prices = parse_tab(book["価格"], current=current, ratio=False)
        ratios = parse_tab(book["平年比"], current=current, ratio=True)
    finally:
        book.close()
    points = {}
    for (name, day), price in prices.items():
        ratio = ratios.get((name, day))
        # The publisher offers the ratio, not an unrounded reference price.
        # Keep enough precision to reproduce the published comparison.
        points[(name, day)] = [day.isoformat(), price, round(price / ratio, 8)] if ratio else [day.isoformat(), price]
    return points


def collect(existing, backfill=False):
    now = datetime.now(JST)
    index = Index(get(INDEX))
    latest_pdf_dates = [
        parse_date(label) for href, label in index.links
        if urlsplit(href).path.endswith(".pdf") and "日の週" in unicodedata.normalize("NFKC", label)
        and label.startswith(("令和", "平成"))
    ]
    latest_pdf = max((d for d in latest_pdf_dates if d), default=None)
    if latest_pdf is None:
        raise ValueError("MAFF latest release label missing")
    latest_file = workbook_link(index, INDEX, "価格推移データのバックアップ")
    current = parse_workbook(get(latest_file), current=True)
    latest = max(day for _, day in current)
    if latest < latest_pdf:
        raise ValueError(f"MAFF PDF advanced to {latest_pdf} but workbook is only through {latest}; retry later")
    if latest > latest_pdf or latest > now.date():
        raise ValueError("inconsistent or future MAFF publication date")

    points = {}
    have_archive = any(s.get("source") == ID and s.get("points") and
                       s["points"][0][0] < "2021-04-05" for s in existing.get("series", []))
    if backfill or not have_archive:
        archive_index = Index(get(ARCHIVE))
        archive_file = workbook_link(archive_index, ARCHIVE, "過去の調査結果")
        points.update(parse_workbook(get(archive_file), current=False))
    points.update(current)
    next_match = re.search(r"次回は[、,].{0,160}?結果を[、,]\s*(" + JDATE + ")",
                           unicodedata.normalize("NFKC", " ".join(index.text)))
    next_date = parse_date(next_match[1]) if next_match else None
    days_to_tuesday = (1 - now.weekday()) % 7
    next_check = next_date if next_date and next_date >= now.date() else now.date() + timedelta(days=days_to_tuesday or 7)
    result = []
    for origin, (key, name) in ITEMS.items():
        history = [point for (item, _), point in points.items() if item == origin]
        if not history:
            continue
        qualifier = ("全国470店舗を対象とする税込・特売除外の平均。"
                     "対象日は調査週の開始日。公式平年比の比較価格は公表比率から逆算した概算。")
        if origin not in CURRENT:
            qualifier += " 現行の調査対象外（過去データのみ）。"
        else:
            qualifier += " 旬によって調査されない週があります。"
        result.append({
            "id": f"{ID}-{key}", "name": name, "category": "野菜", "mode": "retail",
            "region": "全国", "unit": "円/kg", "source": ID, "frequency": "weekly",
            "qualifier": qualifier, "points": sorted(history),
            "officialNormalBasis": "農林水産省の公表平年比（過去5年度の平均価格。比較価格は公表比率から逆算した概算）",
        })
    return result, {
        "id": ID, "name": "農林水産省 食品価格動向調査（野菜）", "url": INDEX,
        "description": ("全国小売（全国470店舗を対象とする税込・特売除外の単純平均）。"
                        "原則火曜公表、時刻の指定なし。"
                        "公式平年比は過去5年度の平均価格との比較。"
                        "2017年11月以降の公式XLSXを収録し、それ以前のPDFは未収録。"
                        "感染症の影響で一部の調査期間・対象地域に欠落があります。"),
        "frequency": "weekly", "nextCheck": next_check.isoformat(),
        "checkedAt": now.isoformat(timespec="seconds"), "latest": latest.isoformat(),
        "archiveUrl": ARCHIVE, "licenseUrl": LICENSE,
        "nextRelease": next_date.isoformat() if next_date else None,
        "nextCheckBasis": "農林水産省の公表予定（時刻未定）" if next_date else "原則火曜、時刻未公表",
    }
