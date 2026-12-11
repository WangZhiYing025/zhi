#!/usr/bin/env python3
"""Collect exhibition announcements from public Google News RSS searches."""
import datetime as dt
import email.utils
import html
import json
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "events.json"
FEEDS = [
    ("tw", "assistive", '"輔具" OR "輔助科技" OR "復健器材"'),
    ("tw", "care", '"長照" OR "長期照護" OR "銀髮照護"'),
    ("tw", "telehealth", '"遠距醫療" OR "遠距照護" OR "遠距健康"'),
    ("tw", "smart", '"智慧醫療" OR "數位健康"'),
    ("intl", "assistive", '"assistive technology" OR "rehabilitation equipment" OR "mobility aids"'),
    ("intl", "care", '"long-term care" OR eldercare OR "care technology"'),
    ("intl", "telehealth", 'telehealth OR telemedicine OR "remote healthcare"'),
    ("intl", "smart", '"smart healthcare" OR "digital health" OR medtech'),
]
EVENT_WORDS = ("展覽", "博覽會", "展會", "展出", "expo", "exhibition", "trade show", "fair")
TOPIC_WORDS = {
    "assistive": ("輔具", "輔助科技", "復健器材", "assistive", "rehabilitation", "mobility aids"),
    "care": ("長照", "長期照護", "銀髮照護", "long-term care", "eldercare", "care technology"),
    "telehealth": ("遠距醫療", "遠距照護", "遠距健康", "telehealth", "telemedicine", "remote healthcare"),
    "smart": ("智慧醫療", "數位健康", "smart healthcare", "digital health", "medtech"),
}

def plain(text):
    text = re.sub(r"<[^>]+>", " ", html.unescape(text or ""))
    return re.sub(r"\s+", " ", text).strip()

def child_text(node, name):
    child = node.find(name)
    return plain(child.text) if child is not None and child.text else ""

def normalise_date(value):
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError):
        return value

CN_DATE = re.compile(r"(?P<year>20\d{2})\s*(?:年|[-/.])\s*(?P<month>0?[1-9]|1[0-2])\s*(?:月|[-/.])\s*(?P<day>0?[1-9]|[12]\d|3[01])\s*日?")
EN_DATE = re.compile(
    r"(?P<month>January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\s+"
    r"(?P<day>\d{1,2})(?:\s*(?:-|–|—|to)\s*(?P<endday>\d{1,2}))?,?\s*(?P<year>20\d{2})",
    re.IGNORECASE,
)
MONTHS = {name.lower(): number for number, name in enumerate(
    ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"), 1
)}
MONTHS.update({name[:3].lower(): number for name, number in MONTHS.copy().items()})
MONTHS["sept"] = 9

def extract_event_date(title, summary):
    # Prefer a date range in the headline, then a date range in the summary.
    for text in (title, summary):
        chinese = list(CN_DATE.finditer(text))
        if chinese:
            first = chinese[0]
            year, month, day = int(first["year"]), int(first["month"]), int(first["day"])
            label = f"{year}/{month:02d}/{day:02d}"
            end = next((m for m in chinese[1:] if re.fullmatch(
                r"\s*(?:至|到|[-–—~～])\s*", text[first.end():m.start()]
            )), None)
            if end:
                ey, em, ed = int(end["year"]), int(end["month"]), int(end["day"])
                label += f"–{ey}/{em:02d}/{ed:02d}"
            elif first.end() < len(text):
                short = re.match(r"\s*(?:至|到|[-–—~～])\s*(?P<day>0?[1-9]|[12]\d|3[01])\s*日?", text[first.end():])
                if short:
                    label += f"–{year}/{month:02d}/{int(short['day']):02d}"
            try:
                start = dt.date(year, month, day).isoformat()
            except ValueError:
                continue
            return label, start

        english = EN_DATE.search(text)
        if english:
            month_name = english["month"].lower()
            month = MONTHS.get(month_name, MONTHS.get(month_name[:3]))
            year, day = int(english["year"]), int(english["day"])
            try:
                start = dt.date(year, month, day).isoformat()
            except ValueError:
                continue
            label = f"{english['month'].title()} {day}"
            if english["endday"]:
                label += f"–{english['endday']}"
            label += f", {year}"
            return label, start
    return "", ""

def fetch(region, topic, terms):
    language = "zh-TW" if region == "tw" else "en"
    country = "TW" if region == "tw" else "US"
    event_terms = '"展覽" OR "博覽會" OR "展會" OR expo OR exhibition OR "trade show"'
    query = f'({terms}) ({event_terms})'
    params = urllib.parse.urlencode({"q": query, "hl": language, "gl": country, "ceid": f"{country}:{language}"})
    feed_url = "https://news.google.com/rss/search?" + params
    request = urllib.request.Request(feed_url, headers={"User-Agent": "Mozilla/5.0 (compatible; ExhibitionRadar/1.0)"})
    with urllib.request.urlopen(request, timeout=30) as response:
        root = ET.fromstring(response.read())
    results = []
    for item in root.findall("./channel/item"):
        title = child_text(item, "title")
        summary = child_text(item, "description")
        text = (title + " " + summary).lower()
        if not any(word.lower() in text for word in EVENT_WORDS):
            continue
        categories = [key for key, words in TOPIC_WORDS.items() if any(word.lower() in text for word in words)]
        if topic not in categories:
            categories.append(topic)
        link = child_text(item, "link")
        source = child_text(item, "source") or urllib.parse.urlparse(link).hostname or ""
        event_date, event_start = extract_event_date(title, summary)
        results.append({
            "title": title, "summary": summary[:360], "url": link, "source": source,
            "eventDate": event_date, "eventStart": event_start,
            "published": normalise_date(child_text(item, "pubDate")), "region": region,
            "categories": sorted(set(categories)),
        })
    return results

def main():
    by_url = {}
    failures = []
    for region, topic, terms in FEEDS:
        try:
            for item in fetch(region, topic, terms):
                if not item["url"]:
                    continue
                if item["url"] in by_url:
                    by_url[item["url"]]["categories"] = sorted(
                        set(by_url[item["url"]]["categories"] + item["categories"])
                    )
                else:
                    by_url[item["url"]] = item
            time.sleep(1)
        except Exception as exc:
            failures.append(f"{region}/{topic}: {exc}")
    items = sorted(by_url.values(), key=lambda entry: entry.get("published", ""), reverse=True)
    if failures:
        print("Some feeds failed: " + "; ".join(failures))
    if not items:
        if OUTPUT.exists():
            print("No results returned; preserving the last successful data file.")
            return
        print("No matching announcements found; writing an empty initial data file.")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    payload = {"generatedAt": dt.datetime.now(dt.timezone.utc).isoformat(), "items": items[:300]}
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(payload['items'])} announcements.")

if __name__ == "__main__":
    main()
