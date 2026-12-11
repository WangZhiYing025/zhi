#!/usr/bin/env python3
"""Collect exhibition announcements from public Google News RSS searches."""
import datetime as dt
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
    ("tw", "smart", '"智慧醫療" OR "智慧醫療展" OR "數位健康"'),
    ("intl", "assistive", '"assistive technology" OR "rehabilitation equipment" OR "mobility aids"'),
    ("intl", "care", '"long-term care" OR eldercare OR "care technology"'),
    ("intl", "telehealth", "telehealth OR telemedicine OR "remote healthcare"'),
    ("intl", "smart", '"smart healthcare" OR "digital health" OR medtech'),
]
EVENT_WORDS = ("展覽", "博覽會", "展會", "展出", "expo", "exhibition", "trade show", "fair")
TOPIC_WORDS = {
    "assistive": ("輔具", "輔助科技", "復健器材", "assistive", "rehabilitation", "mobility aids"),
    "care": ("長照", "長期照護", "銀髮照護", "long-term care", "eldercare", "care technology"),
    "telehealth": ("遠距醫療", "遠距照護", "遠距健康", "telehealth", "telemedicine", "remote healthcare"),
    "smart": ("智慧醫療", "數位健康", "smart healthcare", "digital health", "medtech"),
}
TAG = "{http://www.w3.org/2005/Atom}entry"

def plain(text):
    text = re.sub(r"<[^>]+>", " ", html.unescape(text or ""))
    return re.sub(r"\s+", " ", text).strip()

def get(entry, name):
    node = entry.find("{http://www.w3.org/2005/Atom}" + name)
    return node.text.strip() if node is not None and node.text else ""

def fetch(region, topic, terms):
    language = "zh-TW" if region == "tw" else "en"
    country = "TW" if region == "tw" else "US"
    query = f'({terms}) (展覽 OR 博覽會 OR 展會 OR expo OR exhibition OR "trade show")'
    params = urllib.parse.urlencode({"q": query, "hl": language, "gl": country, "ceid": f"{country}:{language}"})
    url = "https://news.google.com/rss/search?" + params
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; ExhibitionRadar/1.0)"})
    with urllib.request.urlopen(request, timeout=30) as response:
        root = ET.fromstring(response.read())
    entries = root.findall(TAG)
    results = []
    for entry in entries:
        title = plain(get(entry, "title"))
        summary = plain(get(entry, "content")) or plain(get(entry, "summary"))
        text = (title + " " + summary).lower()
        if not any(word.lower() in text for word in EVENT_WORDS):
            continue
        cats = [key for key, words in TOPIC_WORDS.items() if any(w.lower() in text for w in words)]
        if topic not in cats:
            cats.append(topic)
        link = entry.find("{http://www.w3.org/2005/Atom}link")
        url = link.attrib.get("href", "") if link is not None else ""
        source = entry.find("{http://www.w3.org/2005/Atom}source")
        source_name = source.text.strip() if source is not None and source.text else urllib.parse.urlparse(url).hostname or ""
        published = get(entry, "published") or get(entry, "updated")
        results.append({"title": title, "summary": summary[:360], "url": url, "source": source_name,
                        "published": published, "region": region, "categories": sorted(set(cats))})
    return results

def main():
    by_url = {}
    failures = []
    for region, topic, terms in FEEDS:
        try:
            for item in fetch(region, topic, terms):
                if item["url"]:
                    if item["url"] in by_url:
                        by_url[item["url"]]["categories"] = sorted(set(by_url[item["url"]]["categories"] + item["categories"]))
                    else:
                        by_url[item["url"]] = item
            time.sleep(1)
        except Exception as exc:
            failures.append(f"{region}/{topic}: {exc}")
    items = sorted(by_url.values(), key=lambda x: x.get("published", ""), reverse=True)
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
