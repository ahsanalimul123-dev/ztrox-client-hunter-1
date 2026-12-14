#!/usr/bin/env python3
"""
CLIENT HUNTER
Google Maps ka link do -> duplicate-free leads milte hain:
naam, address, phone, website hai ya nahi, social media links, email.

Official Google Places API use hota hai (scraping nahi), isliye ban/block
ka masla nahi aata.

Setup:
    pip install requests
    export GOOGLE_API_KEY="apni_key"      (Windows: set GOOGLE_API_KEY=apni_key)

Use:
    python client_hunter.py "https://www.google.com/maps/search/restaurants+in+lahore/@31.52,74.35,13z"
    python client_hunter.py "<link>" --grid 3 --only-no-website
    python client_hunter.py "<link>" --query "dentist" --out dentists.csv
"""
import argparse
import csv
import json
import math
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote, urlparse, parse_qs

import requests

API_KEY = os.getenv("GOOGLE_API_KEY", "")
SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
FIELDS = ",".join([
    "places.id", "places.displayName", "places.formattedAddress",
    "places.nationalPhoneNumber", "places.internationalPhoneNumber",
    "places.websiteUri", "places.googleMapsUri", "places.rating",
    "places.userRatingCount", "places.businessStatus", "places.primaryTypeDisplayName",
    "nextPageToken",
])
HISTORY_FILE = "seen_businesses.json"   # pichle runs ke duplicates yahan se filter hote hain
UA = {"User-Agent": "Mozilla/5.0 (compatible; ClientHunter/1.0)"}

SOCIAL_PATTERNS = {
    "facebook":  r"https?://(?:www\.|m\.)?(?:facebook|fb)\.com/(?!sharer|share|plugins|tr\?|dialog)[^\s\"'<>)]+",
    "instagram": r"https?://(?:www\.)?instagram\.com/(?!p/|reel/|explore)[^\s\"'<>)]+",
    "linkedin":  r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/(?:company|in)/[^\s\"'<>)]+",
    "twitter":   r"https?://(?:www\.)?(?:twitter|x)\.com/(?!intent|share|home)[^\s\"'<>)]+",
    "youtube":   r"https?://(?:www\.)?youtube\.com/(?:c/|channel/|user/|@)[^\s\"'<>)]+",
    "tiktok":    r"https?://(?:www\.)?tiktok\.com/@[^\s\"'<>)]+",
    "whatsapp":  r"https?://(?:wa\.me|api\.whatsapp\.com/send\?phone=)[^\s\"'<>)]+",
}
SOCIAL_DOMAINS = ("facebook.com", "fb.com", "instagram.com", "linkedin.com",
                  "twitter.com", "x.com", "youtube.com", "tiktok.com", "wa.me")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
BAD_EMAIL_EXT = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js")


# ---------------------------------------------------------------- link parsing
def parse_maps_link(link):
    """Google Maps link se (query, lat, lng, radius_m) nikalta hai."""
    if re.search(r"(goo\.gl|maps\.app)", link):
        link = requests.get(link, headers=UA, allow_redirects=True, timeout=20).url
    url = unquote(link)
    path = urlparse(url).path

    query = None
    m = re.search(r"/maps/(?:search|place)/([^/@]+)", path)
    if m:
        query = m.group(1).replace("+", " ").strip()
    else:
        q = parse_qs(urlparse(url).query).get("q")
        if q:
            query = q[0]

    lat = lng = None
    zoom = 14.0
    m = re.search(r"@(-?\d+\.\d+),(-?\d+\.\d+),(\d+(?:\.\d+)?)z", url)
    if m:
        lat, lng, zoom = float(m.group(1)), float(m.group(2)), float(m.group(3))
    else:
        m = re.search(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)", url)
        if m:
            lat, lng = float(m.group(1)), float(m.group(2))

    radius = None
    if lat is not None:
        mpp = 156543.03392 * math.cos(math.radians(lat)) / (2 ** zoom)
        radius = max(500.0, min(50000.0, mpp * 500))
    return query, lat, lng, radius


# ------------------------------------------------------------------ places API
def search_cell(query, lat, lng, radius):
    """Ek jagah ke liye saare pages (max ~60 results) le aata hai."""
    headers = {"Content-Type": "application/json",
               "X-Goog-Api-Key": API_KEY, "X-Goog-FieldMask": FIELDS}
    body = {"textQuery": query, "pageSize": 20}
    if lat is not None:
        body["locationBias"] = {"circle": {
            "center": {"latitude": lat, "longitude": lng},
            "radius": min(radius, 50000.0)}}
    places, token = [], None
    for _ in range(3):
        if token:
            body["pageToken"] = token
        r = requests.post(SEARCH_URL, headers=headers, json=body, timeout=30)
        if r.status_code != 200:
            sys.exit(f"Google API error {r.status_code}: {r.text[:300]}")
        data = r.json()
        places += data.get("places", [])
        token = data.get("nextPageToken")
        if not token:
            break
    return places


def grid_cells(lat, lng, radius, n):
    """Area ko n x n cells me baant deta hai taake 60 se zyada results milen."""
    if n <= 1 or lat is None:
        return [(lat, lng, radius)]
    spacing = 2 * radius / n
    cells = []
    for i in range(n):
        for j in range(n):
            dlat = (i - (n - 1) / 2) * spacing / 111320
            dlng = (j - (n - 1) / 2) * spacing / (111320 * math.cos(math.radians(lat)))
            cells.append((lat + dlat, lng + dlng, min(50000.0, spacing * 0.75)))
    return cells


# ------------------------------------------------------------- website enrich
def is_social(url):
    host = urlparse(url).netloc.lower().replace("www.", "")
    return any(host == d or host.endswith("." + d) for d in SOCIAL_DOMAINS)


def clean_social(url):
    return url.rstrip("/.,;\\").split("?")[0] if "whatsapp" not in url else url


def scan_site(url):
    """Website ke homepage (aur contact page) se social links + email nikalta hai."""
    found = {k: "" for k in SOCIAL_PATTERNS}
    emails = set()
    pages = [url]
    for attempt in range(2):
        if attempt >= len(pages):
            break
        try:
            r = requests.get(pages[attempt], headers=UA, timeout=12)
            html = r.text
        except Exception:
            continue
        for name, pat in SOCIAL_PATTERNS.items():
            if not found[name]:
                m = re.search(pat, html, re.I)
                if m:
                    found[name] = clean_social(m.group(0))
        for e in EMAIL_RE.findall(html):
            if not e.lower().endswith(BAD_EMAIL_EXT):
                emails.add(e.lower())
        if attempt == 0:
            m = re.search(r"href=[\"']([^\"']*contact[^\"']*)[\"']", html, re.I)
            if m:
                href = m.group(1)
                if href.startswith("//"):
                    href = "https:" + href
                elif href.startswith("/"):
                    p = urlparse(url)
                    href = f"{p.scheme}://{p.netloc}{href}"
                if href.startswith("http"):
                    pages.append(href)
    return found, sorted(emails)[:3]


def build_row(place):
    website = place.get("websiteUri", "")
    row = {
        "name": place.get("displayName", {}).get("text", ""),
        "category": place.get("primaryTypeDisplayName", {}).get("text", ""),
        "address": place.get("formattedAddress", ""),
        "phone": place.get("nationalPhoneNumber", ""),
        "phone_intl": place.get("internationalPhoneNumber", ""),
        "rating": place.get("rating", ""),
        "reviews": place.get("userRatingCount", ""),
        "has_website": "No",
        "website": "",
        "email": "",
        "maps_url": place.get("googleMapsUri", ""),
        "place_id": place.get("id", ""),
    }
    for k in SOCIAL_PATTERNS:
        row[k] = ""

    if website and is_social(website):
        # Business ne website ki jagah Facebook/Instagram page lagaya hua hai
        row["has_website"] = "No (sirf social page)"
        for k, pat in SOCIAL_PATTERNS.items():
            m = re.search(pat, website, re.I)
            if m:
                row[k] = clean_social(m.group(0))
    elif website:
        row["has_website"] = "Yes"
        row["website"] = website
        socials, emails = scan_site(website)
        row.update(socials)
        row["email"] = ", ".join(emails)
    return row


# ------------------------------------------------------------------------ main
def load_history():
    if os.path.exists(HISTORY_FILE):
        with open(HISTORY_FILE, encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def main():
    ap = argparse.ArgumentParser(description="Google Maps link se leads nikalo")
    ap.add_argument("link", help="Google Maps ka koi bhi link (kisi bhi country ka)")
    ap.add_argument("--query", help="Link ki search ko override karo, e.g. 'dentist'")
    ap.add_argument("--grid", type=int, default=1,
                    help="Area ko n x n hisson me baanto (zyada results). 1-5")
    ap.add_argument("--only-no-website", action="store_true",
                    help="Sirf wo businesses jin ki website nahi hai (web clients)")
    ap.add_argument("--include-seen", action="store_true",
                    help="Pichle runs ke businesses bhi dikhao")
    ap.add_argument("--out", default="leads.csv")
    args = ap.parse_args()

    if not API_KEY:
        sys.exit("GOOGLE_API_KEY set nahi hai. Google Cloud me Places API (New) enable karke key banao.")

    query, lat, lng, radius = parse_maps_link(args.link)
    query = args.query or query
    if not query:
        sys.exit("Link se search term nahi mila. --query 'restaurants' de kar chalao.")
    print(f"Search: '{query}' | center: {lat},{lng} | radius: {int(radius) if radius else '-'} m")

    seen_ids, seen_phones, raw = set(), set(), []
    for clat, clng, crad in grid_cells(lat, lng, radius, max(1, min(args.grid, 5))):
        for p in search_cell(query, clat, clng, crad):
            pid = p.get("id")
            phone = re.sub(r"\D", "", p.get("internationalPhoneNumber", ""))
            if pid in seen_ids or (phone and phone in seen_phones):
                continue                       # duplicate (id ya phone same)
            if p.get("businessStatus") == "CLOSED_PERMANENTLY":
                continue
            seen_ids.add(pid)
            if phone:
                seen_phones.add(phone)
            raw.append(p)
    print(f"{len(raw)} unique businesses mile. Website/social scan ho raha hai...")

    history = set() if args.include_seen else load_history()
    raw = [p for p in raw if p.get("id") not in history]

    with ThreadPoolExecutor(max_workers=10) as pool:
        rows = list(pool.map(build_row, raw))

    if args.only_no_website:
        rows = [r for r in rows if r["has_website"] != "Yes"]

    if not rows:
        print("Koi naya result nahi mila.")
        return
    with open(args.out, "w", newline="", encoding="utf-8-sig") as f:   # Excel-friendly
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(load_history() | {r["place_id"] for r in rows}), f)

    no_site = sum(1 for r in rows if r["has_website"] != "Yes")
    print(f"Done: {len(rows)} leads -> {args.out}  (bina website wale: {no_site})")


if __name__ == "__main__":
    main()
