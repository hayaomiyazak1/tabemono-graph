"""Obtain official source snapshots and merge only valid series by source and period."""
import argparse
import importlib
import json
import math
import os
from pathlib import Path
from datetime import date, datetime, timedelta
from statistics import mean
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")
TARGET = Path(__file__).resolve().parents[1] / "site" / "data.json"
ADAPTERS = {"retail": "retail", "vegetables": "maff_vegetables", "wholesale": "wholesale", "maff-wholesale": "maff_wholesale", "maff-dekad": "maff_dekad"}

def number(value):
    return type(value) in (int, float) and math.isfinite(value) and 0 < value <= 10_000_000

def validate(series, source):
    if not isinstance(source, dict) or not series or not str(source.get("url", "")).startswith("https://"):
        raise ValueError("no source or series")
    ids = set()
    for item in series:
        fields = ("id", "name", "category", "region", "unit", "source", "mode", "frequency")
        if any(not isinstance(item.get(k), str) or not item[k].strip() for k in fields):
            raise ValueError("invalid series metadata")
        if item["id"] in ids or item["source"] != source["id"] or item["mode"] not in {"retail", "wholesale"}:
            raise ValueError("duplicate series or wrong source/type")
        if item["frequency"] not in {"daily", "monthly", "weekly", "dekad"} or not item["points"]:
            raise ValueError("invalid frequency or empty series")
        ids.add(item["id"])
        seen = set()
        for point in item["points"]:
            if not 2 <= len(point) <= 4 or not number(point[1]):
                raise ValueError(f"invalid observation: {item['id']}: {point}")
            d = date.fromisoformat(point[0])
            if d.isoformat() != point[0] or d in seen or d > datetime.now(JST).date() or d.year < 1900:
                raise ValueError(f"duplicate or invalid period in {item['id']}: {d}")
            seen.add(d)
            if any(value is not None and not number(value) for value in point[2:]):
                raise ValueError(f"invalid comparison price: {item['id']}")
    return ids

def year_average(points, target, year, frequency):
    comparable = [(d, p[1]) for d, p in points if d.year == year]
    if frequency == "monthly":
        selected = [(d, p) for d, p in comparable if d.month == target.month]
    elif frequency == "dekad":
        part = lambda d: min((d.day-1)//10,2)
        selected = [(d, p) for d,p in comparable if d.month==target.month and part(d)==part(target)]
    else:
        ref = target.replace(year=year, day=28 if target.month == 2 and target.day == 29 else target.day)
        radius = 7 if frequency == "daily" else 3
        selected = [(d, p) for d, p in comparable if abs((d-ref).days) <= radius]
        if frequency == "weekly":
            selected = sorted(selected, key=lambda entry: abs((entry[0]-ref).days))[:1]
        elif len(selected) < 3:
            return None
    return mean(p for _, p in selected) if selected else None

def metrics(series):
    points = [(date.fromisoformat(p[0]), p) for p in series["points"]]
    d, latest = points[-1]
    price = latest[1]
    previous = points[-2][1] if len(points) > 1 else None
    frequency = series["frequency"]
    period_basis = {"monthly":"同月", "dekad":"同旬", "weekly":"同日の前後3日以内の最も近い調査週", "daily":"同日の前後7日間（取引日3日以上）の平均"}[frequency]
    history = [year_average(points, d, d.year-i, frequency) for i in range(1,6)]
    prior = latest[3] if len(latest) > 3 and latest[3] is not None else history[0]
    normal = latest[2] if len(latest) > 2 and latest[2] is not None else None
    normal_basis = series.get("officialNormalBasis", "出典の公表平年価格") if normal else ""
    if normal is None and all(p is not None for p in history):
        normal = mean(history)
        normal_basis = f"{d.year-5}〜{d.year-1}年の各年同時期の単純平均"
    low = min(series["points"], key=lambda p:p[1])
    high = max(series["points"], key=lambda p:p[1])
    def pct(p): return round(100*(price/p-1), 2) if p is not None else None
    return dict(latest=price, latestDate=d.isoformat(), previous=pct(previous[1]) if previous else None,
                previousDate=previous[0] if previous else None, yoy=pct(prior), normal=pct(normal),
                normalBasis=normal_basis, priorBasis=series.get("officialPriorBasis","出典の公表前年同期価格") if len(latest)>3 and latest[3] is not None else "前年の" + period_basis,
                normalPrice=round(normal, 2) if normal is not None else None, priorPrice=round(prior, 2) if prior is not None else None,
                min=low[1], minDate=low[0], max=high[1], maxDate=high[0])

def merge(existing, fresh):
    if existing:
        same = ("source", "mode", "region", "unit", "frequency", "qualifier")
        if any(existing.get(k) != fresh.get(k) for k in same):
            raise ValueError(f"series definition changed: {fresh['id']}; assign a new series ID")
    points = {p[0]:p for p in (existing or {}).get("points", [])}
    points.update({p[0]:p for p in fresh["points"]})
    result = {**fresh, "points":[points[key] for key in sorted(points)]}
    result["metrics"] = metrics(result)
    return result

def update(args):
    existing = json.loads(TARGET.read_text()) if TARGET.exists() else {"schemaVersion":1,"sources":[],"series":[]}
    series = {item["id"]:item for item in existing["series"]}
    sources = {item["id"]:item for item in existing["sources"]}
    failures = []
    for key in args.source:
        try:
            fresh, source = importlib.import_module(ADAPTERS[key]).collect(existing, args.backfill)
            validate(fresh, source)
            baseline = [i for i in series.values() if i["source"] == source["id"]]
            fresh_latest = max(p[0] for item in fresh for p in item["points"])
            for region in {item["region"] for item in baseline}:
                old_region = [i for i in baseline if i["region"] == region]
                fresh_region = [i for i in fresh if i["region"] == region]
                if not fresh_region:
                    raise ValueError(f"upstream region disappeared: {region}")
                old_date = max(i["points"][-1][0] for i in old_region)
                new_date = max(p[0] for i in fresh_region for p in i["points"])
                if new_date < old_date:
                    raise ValueError(f"upstream latest period regressed in {region}: {new_date} < {old_date}")
                old_count = sum(i["points"][-1][0] == old_date for i in old_region)
                new_count = sum(any(p[0] == new_date for p in i["points"]) for i in fresh_region)
                # Counts can shift between early and final monthly releases (and seasonal daily wholesale).
                if new_date == old_date and old_count >= 12 and new_count * 4 < old_count:
                    raise ValueError(f"unexpectedly sparse revision in {region}: {new_count} vs {old_count}")
            candidate = {item["id"]:merge(series.get(item["id"]), item) for item in fresh}
            changed = sum(series.get(k) != v for k,v in candidate.items())
            series.update(candidate)
            if changed or source["id"] not in sources:
                sources[source["id"]] = source
            print(f"{key}: {len(fresh)} series; latest {fresh_latest}; {changed} changed")
        except Exception as ex:
            print(f"::warning title={key} データ取得または検証失敗::{type(ex).__name__}: {str(ex).replace(chr(10), ' ')}")
            failures.append(key)

    result = {"schemaVersion":1,"sources":sorted(sources.values(), key=lambda s:s["id"]),
              "series":sorted(series.values(),key=lambda i:i["id"])}
    old = {k:v for k,v in existing.items() if k != "generatedAt"}
    if old != result:
        result["generatedAt"] = datetime.now(JST).isoformat(timespec="seconds")
        tmp = TARGET.with_suffix(".part")
        tmp.write_text(json.dumps(result,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n")
        tmp.replace(TARGET)
    if failures:
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary,"a") as out: out.write("既存データを保持した出典: " + ", ".join(failures)+"\n")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"],"a") as out:
            out.write("failed_sources=" + ",".join(failures)+"\n")
    return 2 if failures else 0

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", nargs="+", choices=ADAPTERS, default=list(ADAPTERS))
    parser.add_argument("--backfill", action="store_true")
    args = parser.parse_args()
    raise SystemExit(update(args))
