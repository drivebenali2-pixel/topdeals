#!/usr/bin/env python3
"""
TopDeals.me – collecteur de prix (sans affiliation, sans API).

Lit les pages publiques des magasins listées dans sources.json, extrait les
produits (données schema.org JSON-LD ou balises Open Graph), enregistre
l'historique des prix et écrit un fichier data/<PAYS>.json par pays.

Règles de politesse (non négociables) :
  - respecte robots.txt (si robots.txt est inaccessible, on ne lit pas le site) ;
  - attend au moins 5 secondes entre deux pages d'un même site ;
  - s'identifie honnêtement (TopDealsBot) ;
  - ne contourne aucun blocage : une page refusée (403, 429, captcha…) est ignorée.

Utilisation :
  python3 collector.py                 # mise à jour complète (130 magasins, découverte automatique)
  python3 collector.py --country FR    # un seul pays
  python3 collector.py --test URL      # teste une seule page et affiche ce qui est trouvé
  DEMO=1 python3 collector.py          # offres fictives partout
  DEMO=auto python3 collector.py       # offres fictives seulement là où il n'y a encore rien de réel

Uniquement la bibliothèque standard Python (3.8+) : rien à installer.
"""
import argparse
import datetime as dt
import gzip
import hashlib
import html
import json
import os
import random
import re
import statistics
import sys
import time
import urllib.error
import urllib.request
import zlib
from urllib import robotparser
from urllib.parse import urljoin, urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
HIST = os.path.join(DATA, "history")

COUNTRIES = {
    "US": ("USD", "United States"), "CA": ("CAD", "Canada"), "GB": ("GBP", "United Kingdom"),
    "FR": ("EUR", "France"), "DE": ("EUR", "Germany"), "IT": ("EUR", "Italy"),
    "ES": ("EUR", "Spain"), "KR": ("KRW", "South Korea"), "JP": ("JPY", "Japan"),
    "AU": ("AUD", "Australia"), "AE": ("AED", "United Arab Emirates"),
    "SA": ("SAR", "Saudi Arabia"), "QA": ("QAR", "Qatar"),
}

WINDOW_DAYS = 30          # prix habituel = médiane des 30 derniers jours
CONFIRM_DAYS = 3          # avant 3 jours : réduction « non confirmée »
MAX_DISCOUNT = 80         # au-delà : erreur probable, ignorée
MIN_DISCOUNT = 10         # en dessous : pas affichée
MAX_BYTES = 6 * 1024 * 1024
MAX_SITEMAP_BYTES = 40 * 1024 * 1024
DISCOVER_EVERY_DAYS = 7

# ---------------------------------------------------------------- catégories
EXCLUDE = re.compile(
    r"\b(case|cover|coque|housse|étui|etui|funda|custodia|hülle|huelle|protector|protection|"
    r"screen guard|tempered|verre trempé|charger|chargeur|cargador|caricatore|ladegerät|cable|câble|"
    r"adapter|adaptateur|strap|bracelet de rechange|replacement band|skin|sticker|sleeve|sacoche|"
    r"bag|backpack|sac à dos|stand|support|dock|mount|holder|stylus|keyboard cover|refurbished parts|"
    r"tablet|tablette|ipad|galaxy tab|kindle|ear tips|embouts)\b", re.I)

CATEGORY_RULES = [
    ("laptops", re.compile(r"(laptop|notebook|macbook|chromebook|ultrabook|galaxy book|thinkpad|zenbook|vivobook|"
                           r"ideapad|inspiron|xps \d|spectre|pavilion|omen|rog |tuf gaming|legion|predator|"
                           r"ordinateur portable|pc portable|portátil|portatile|노트북|ノートパソコン|ノートpc|"
                           r"لابتوب|حاسوب محمول)", re.I)),
    ("smartwatches", re.compile(r"(smartwatch|smart watch|apple watch|galaxy watch|pixel watch|fitbit|garmin|"
                                r"amazfit|huawei watch|montre connectée|reloj inteligente|orologio smart|"
                                r"smartuhr|스마트워치|スマートウォッチ|ساعة ذكية)", re.I)),
    ("airpods", re.compile(r"airpods", re.I)),
    ("smartphones", re.compile(r"(smartphone|iphone|galaxy [sazm]\d|galaxy z|pixel \d|oneplus|xiaomi|redmi|"
                               r"poco |motorola|moto g|nothing phone|oppo|vivo |honor |huawei p|huawei mate|"
                               r"téléphone portable|teléfono|telefono|handy|스마트폰|スマートフォン|هاتف)", re.I)),
]

BRANDS = ["Apple", "Samsung", "Google", "Lenovo", "HP", "Dell", "Asus", "Acer", "MSI", "Microsoft",
          "Razer", "LG", "Huawei", "Xiaomi", "Redmi", "OnePlus", "Motorola", "Sony", "Nothing", "Oppo",
          "Vivo", "Honor", "Garmin", "Fitbit", "Amazfit", "Gigabyte", "Alienware", "Toshiba", "Dynabook",
          "Fujitsu", "NEC", "Panasonic", "Sharp", "Realme", "Nokia", "Withings", "Polar", "Suunto"]


def categorize(title, forced=None):
    if EXCLUDE.search(title):
        return None
    if forced:
        return forced
    for cat, rx in CATEGORY_RULES:
        if rx.search(title):
            return cat
    return None


def detect_brand(title, brand=None):
    if brand:
        return str(brand).strip()[:40]
    low = title.lower()
    if re.search(r"\b(iphone|macbook|airpods|apple watch)\b", low):
        return "Apple"
    for b in BRANDS:
        if re.search(r"\b" + re.escape(b.lower()) + r"\b", low):
            return b
    return "Other"


# ---------------------------------------------------------------- réseau
class Fetcher:
    def __init__(self, user_agent, delay):
        self.ua = user_agent
        self.delay = max(5.0, float(delay))
        self.last = {}
        self.robots = {}
        self.pages = 0
        self.sitemaps = []
        self.why_blocked = "interdit par robots.txt"

    def _raw(self, url, limit=MAX_BYTES):
        req = urllib.request.Request(url, headers={
            "User-Agent": self.ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            "Accept-Language": "en,fr;q=0.8,*;q=0.5",
        })
        host = urlparse(url).netloc
        wait = self.last.get(host, 0) + self.delay - time.time()
        if wait > 0:
            time.sleep(wait)
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                body = r.read(limit + 1)
                status, enc = r.status, (r.headers.get("Content-Encoding") or "").lower()
                ctype = r.headers.get("Content-Type") or ""
        except urllib.error.HTTPError as e:
            self.last[host] = time.time()
            return e.code, "", ""
        except Exception as e:  # réseau, délai, certificat…
            self.last[host] = time.time()
            return 0, "", str(e)
        self.last[host] = time.time()
        if len(body) > limit:
            return status, "", "page trop grande"
        try:
            if enc == "gzip" or body[:2] == b"\x1f\x8b":
                body = gzip.decompress(body)
            elif enc == "deflate":
                body = zlib.decompress(body)
        except Exception:
            pass
        m = re.search(r"charset=([\w-]+)", ctype)
        text = body.decode(m.group(1) if m else "utf-8", errors="replace")
        return status, text, ctype

    def allowed(self, url):
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self.robots:
            status, text, _ = self._raw(base + "/robots.txt")
            rp = robotparser.RobotFileParser()
            if status == 200:
                rp.parse(text.splitlines())
                self.sitemaps = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", text)
            elif status == 404 or status == 410:
                rp.parse([])                      # pas de robots.txt : tout est permis
            else:
                rp.parse(["User-agent: *", "Disallow: /"])   # doute : on s'abstient
                self.why_blocked = ("site injoignable" if status == 0 else
                                    f"le site refuse les robots (HTTP {status} sur robots.txt)")
            self.robots[base] = rp
            cd = rp.crawl_delay("TopDealsBot") or rp.crawl_delay("*")
            if cd:
                self.delay = max(self.delay, float(cd))
        return self.robots[base].can_fetch("TopDealsBot", url)

    def get(self, url, limit=MAX_BYTES):
        if not self.allowed(url):
            return None, self.why_blocked
        status, text, info = self._raw(url, limit)
        self.pages += 1
        if status != 200:
            return None, f"HTTP {status} {info}".strip()
        if re.search(r"(captcha|are you a robot|access denied|unusual traffic)", text[:20000], re.I) \
                and "ld+json" not in text:
            return None, "page de blocage (on n'insiste pas)"
        return text, "ok"


# ---------------------------------------------------------------- extraction
LDJSON = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I)
META = re.compile(r'<meta\s+[^>]*>', re.I)
HREF = re.compile(r'<a\s[^>]*href=["\']([^"\'#]+)["\']', re.I)


def _num(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[^\d.,]", "", str(v))
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(",", "") if s.rfind(".") > s.rfind(",") else s.replace(".", "").replace(",", ".")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        s = s.replace(",", "") if len(tail) == 3 else head.replace(",", "") + "." + tail
    try:
        return float(s)
    except ValueError:
        return None


def _types(node):
    t = node.get("@type", "")
    return [x.lower() for x in (t if isinstance(t, list) else [t]) if isinstance(x, str)]


def _image(v):
    if isinstance(v, list):
        v = v[0] if v else None
    if isinstance(v, dict):
        v = v.get("url") or v.get("contentUrl")
    return v if isinstance(v, str) else None


def _walk(node, out):
    if isinstance(node, list):
        for n in node:
            _walk(n, out)
    elif isinstance(node, dict):
        types = _types(node)
        if "product" in types or "productgroup" in types:
            out.append(node)
            if "hasvariant" in node and "offers" not in node:
                _walk(node["hasVariant"], out)
            return
        for k in ("@graph", "itemListElement", "item", "mainEntity", "hasVariant"):
            if k in node:
                _walk(node[k], out)


def _from_product(p, page_url):
    name = html.unescape(str(p.get("name") or "")).strip()
    offers = p.get("offers")
    if isinstance(offers, dict) and "offers" in offers and isinstance(offers["offers"], list):
        offers = offers["offers"]
    if isinstance(offers, list):
        offers = offers[0] if offers else None
    if not name or not isinstance(offers, dict):
        return None
    price = _num(offers.get("price") or offers.get("lowPrice"))
    if price is None:
        ps = offers.get("priceSpecification")
        for spec in (ps if isinstance(ps, list) else [ps] if ps else []):
            if isinstance(spec, dict) and "strikethrough" not in str(spec.get("priceType", "")).lower():
                price = _num(spec.get("price"))
                break
    ref = None
    ps = offers.get("priceSpecification")
    for spec in (ps if isinstance(ps, list) else [ps] if ps else []):
        if isinstance(spec, dict) and re.search(r"(strikethrough|listprice|msrp)", str(spec.get("priceType", "")), re.I):
            ref = _num(spec.get("price"))
    avail = str(offers.get("availability", ""))
    if re.search(r"(outofstock|discontinued|soldout)", avail, re.I):
        return None
    url = p.get("url") or offers.get("url") or page_url
    brand = p.get("brand")
    if isinstance(brand, dict):
        brand = brand.get("name")
    if isinstance(brand, list):
        brand = brand[0] if brand and isinstance(brand[0], str) else None
    return {
        "title": name[:200],
        "price": price,
        "ref": ref,
        "currency": str(offers.get("priceCurrency") or "").upper() or None,
        "url": urljoin(page_url, str(url)),
        "image": _image(p.get("image")),
        "brand": brand if isinstance(brand, str) else None,
    }


def extract(text, page_url):
    found = []
    for block in LDJSON.findall(text):
        try:
            data = json.loads(html.unescape(block.strip()), strict=False)
        except Exception:
            continue
        nodes = []
        _walk(data, nodes)
        for n in nodes:
            item = _from_product(n, page_url)
            if item and item["price"]:
                found.append(item)
    if not found:  # repli : balises Open Graph d'une fiche produit
        meta = {}
        for tag in META.findall(text):
            k = re.search(r'(?:property|name)=["\']([^"\']+)["\']', tag)
            v = re.search(r'content=["\']([^"\']*)["\']', tag)
            if k and v:
                meta[k.group(1).lower()] = html.unescape(v.group(1))
        price = _num(meta.get("product:price:amount") or meta.get("og:price:amount"))
        if price and meta.get("og:title"):
            found.append({
                "title": meta["og:title"][:200], "price": price, "ref": None,
                "currency": (meta.get("product:price:currency") or meta.get("og:price:currency") or "").upper() or None,
                "url": urljoin(page_url, meta.get("og:url") or page_url),
                "image": meta.get("og:image"), "brand": meta.get("product:brand"),
            })
    seen, out = set(), []
    for f in found:
        if f["url"] not in seen and f["url"].startswith(("http://", "https://")):
            seen.add(f["url"])
            out.append(f)
    return out


def product_links(text, page_url, pattern, limit):
    rx = re.compile(pattern)
    host = urlparse(page_url).netloc
    links = []
    for h in HREF.findall(text):
        u = urljoin(page_url, html.unescape(h))
        if urlparse(u).netloc == host and rx.search(u) and u not in links:
            links.append(u)
        if len(links) >= limit:
            break
    return links


# ---------------------------------------------------------------- historique et calcul
def now_ts():
    return int(os.environ.get("TOPDEALS_NOW") or time.time())


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data, compact=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        if compact:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        else:
            json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def pid(url):
    p = urlparse(url)
    return hashlib.sha1((p.netloc + p.path).encode()).hexdigest()[:16]


def compute_deal(rec, now):
    pts = [(t, p) for t, p in rec["p"] if now - t <= WINDOW_DAYS * 86400]
    if not pts:
        return None
    price = pts[-1][1]
    age = (now - rec["first"]) / 86400
    if age >= CONFIRM_DAYS and len(pts) >= 3:
        ref = statistics.median(p for _, p in pts)
        confirmed = True
    else:
        ref = rec.get("ref")
        confirmed = False
    if not ref or ref <= price:
        return None
    disc = (ref - price) / ref * 100
    if disc < MIN_DISCOUNT or disc > MAX_DISCOUNT:
        return None
    earlier = [p for _, p in pts[:-1]]
    lowest = confirmed and bool(earlier) and price <= min(earlier) and max(earlier) > price
    tier = 40 if disc >= 40 else 30 if disc >= 30 else 20 if disc >= 20 else 10
    return {
        "id": rec["id"], "title": rec["t"], "url": rec["u"], "image": rec.get("i"),
        "store": rec["s"], "brand": rec["b"], "category": rec["c"],
        "price": round(price, 2), "was": round(ref, 2), "save": round(ref - price, 2),
        "discount": round(disc), "tier": tier, "confirmed": confirmed, "lowest": lowest,
        "seen": dt.datetime.fromtimestamp(pts[-1][0], dt.timezone.utc).isoformat(timespec="minutes"),
    }


# ---------------------------------------------------------------- démo
def demo_deals(cc, currency):
    rnd = random.Random(cc + dt.date.today().isoformat())
    scale = {"KRW": 1300, "JPY": 150, "AED": 3.67, "SAR": 3.75, "QAR": 3.64, "GBP": 0.8,
             "EUR": 0.92, "CAD": 1.36, "AUD": 1.5}.get(currency, 1)
    models = {
        "laptops": [("Nimbus", "Aero 14 Laptop"), ("Kestrel", "Pro 16 Laptop"), ("Orion", "Slim 13 Notebook"),
                    ("Nimbus", "Gamer 15 RTX Laptop"), ("Atlas", "Work 14 Laptop")],
        "smartphones": [("Kestrel", "K9 Smartphone 256GB"), ("Orion", "Nova 5G Phone"),
                        ("Atlas", "A7 Smartphone 128GB"), ("Nimbus", "Fold X Phone")],
        "smartwatches": [("Orion", "Pulse Smartwatch 44mm"), ("Kestrel", "Trail GPS Watch"),
                         ("Atlas", "Fit Smartwatch")],
        "airpods": [("Demo", "Wireless Earbuds Pro (demo for AirPods)"), ("Demo", "Wireless Earbuds Lite (demo)")],
    }
    base = {"laptops": 1100, "smartphones": 800, "smartwatches": 350, "airpods": 220}
    out = []
    for cat, items in models.items():
        for brand, name in items:
            for store in ("Demo Store A", "Demo Store B"):
                was = round(base[cat] * rnd.uniform(0.6, 1.6) * scale, 0 if scale > 50 else 2)
                disc = rnd.choice([12, 15, 18, 22, 25, 28, 31, 35, 38, 42, 47])
                price = round(was * (1 - disc / 100), 0 if scale > 50 else 2)
                i = pid(cc + brand + name + store)
                out.append({"id": i, "title": f"{brand} {name}", "url": "https://topdeals.me/",
                            "image": None, "store": store, "brand": brand, "category": cat,
                            "price": price, "was": was, "save": round(was - price, 2), "discount": disc,
                            "tier": 40 if disc >= 40 else 30 if disc >= 30 else 20 if disc >= 20 else 10,
                            "confirmed": rnd.random() > 0.3, "lowest": rnd.random() > 0.75,
                            "seen": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes")})
    return out


# ---------------------------------------------------------------- découverte automatique (sitemaps)
URL_WANTED = re.compile(
    r"(laptop|notebook|macbook|chromebook|ultrabook|ordinateur-portable|pc-portable|portatil|"
    r"thinkpad|zenbook|vivobook|ideapad|inspiron|xps-|spectre|pavilion|omen-|legion|rog-|tuf-|predator|"
    r"galaxy-book|surface-laptop|iphone|galaxy-s\d|galaxy-z|galaxy-a\d|pixel-\d|smartphone|telephone-portable|"
    r"telefono|handy|oneplus|xiaomi|redmi|motorola|smartwatch|smart-watch|apple-watch|galaxy-watch|pixel-watch|"
    r"montre-connectee|reloj-inteligente|garmin|fitbit|amazfit|airpods|노트북|스마트폰|스마트워치|"
    r"ノートパソコン|スマートフォン|スマートウォッチ|لابتوب|هاتف|ساعة)", re.I)
URL_SKIP = re.compile(r"(case|cover|coque|housse|funda|charger|chargeur|cable|protector|strap|sleeve|"
                      r"/blog|/news|/help|/support|/stores?/|/reviews?/|/compare|\.jpg|\.png|\.pdf)", re.I)
SM_PREFER = re.compile(r"(product|prod|pdp|item|goods|catalog|sku|detail|/p[_-])", re.I)
SM_SKIP = re.compile(r"(image|video|blog|news|article|store-?locator|brand|static|content|help|review|"
                     r"category|categories|cms|page[s]?[-_.]|faq)", re.I)
LOC = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*([^<\]\s]+)", re.I)


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60]


def discover(src, f, log):
    """Trouve des adresses de fiches produit via les sitemaps publiés par le site."""
    base = src["site"].rstrip("/")
    prefix = src.get("prefix", "")
    p = urlparse(base)
    root = f"{p.scheme}://{p.netloc}"
    f.allowed(root + "/")                          # lit robots.txt (et ses lignes Sitemap:)
    if not f.robots[root].can_fetch("TopDealsBot", base + "/"):
        return None, f.why_blocked
    queue = list(src.get("sitemaps") or f.sitemaps or [root + "/sitemap.xml", root + "/sitemap_index.xml"])
    done, found, budget = set(), [], int(src.get("max_sitemaps", 10))
    while queue and budget > 0 and len(found) < 3000:
        queue.sort(key=lambda u: (0 if SM_PREFER.search(u) else 1))
        sm = queue.pop(0)
        if sm in done:
            continue
        done.add(sm)
        budget -= 1
        text, why = f.get(sm, MAX_SITEMAP_BYTES)
        if not text:
            log(f"      sitemap {sm} -> {why}")
            continue
        locs = [html.unescape(x) for x in LOC.findall(text)]
        if "<sitemapindex" in text[:3000].lower():
            for u in locs:
                if u not in done and not SM_SKIP.search(u.rsplit("/", 1)[-1]):
                    queue.append(u)
            continue
        for u in locs:
            try:
                from urllib.parse import unquote
                low = unquote(u).lower()
            except Exception:
                low = u.lower()
            if urlparse(u).netloc.split(":")[0].endswith(p.netloc.split(":")[0].replace("www.", "")) \
                    and (not prefix or urlparse(u).path.startswith(prefix)) \
                    and URL_WANTED.search(low) and not URL_SKIP.search(low):
                found.append(u)
    found = list(dict.fromkeys(found))
    if not done:
        return [], "aucun sitemap"
    return found, f"{len(found)} fiches produit trouvées dans {len(done)} sitemap(s)"


def run_store(cc, src, settings, now):
    """Traite un magasin (dans son propre fil). Renvoie produits lus + état."""
    store = src["store"]
    logs = []
    log = logs.append
    f = Fetcher(settings.get("user_agent", "TopDealsBot/1.0 (+https://topdeals.me/disclosure.html)"),
                settings.get("delay_seconds", 5))
    per_store = int(src.get("pages_per_run", settings.get("pages_per_store", 20)))
    cache_path = os.path.join(HIST, "discover", f"{cc}-{slug(store)}.json")
    cache = load_json(cache_path, {})
    state = {"store": store, "site": src.get("site") or (src.get("urls") or [""])[0], "pages": 0,
             "products": 0, "status": "ok", "message": ""}
    items_out = []

    def read(url):
        text, why = f.get(url)
        log(f"  [{cc}] {store}: {url} -> {why}")
        if not text:
            state["last_error"] = why
            return None
        items = extract(text, url)
        if items:
            cache.setdefault("good", [])
            if url not in cache["good"]:
                cache["good"].append(url)
        for it in items:
            it["store"] = store
        items_out.extend(items)
        return text

    try:
        pages = list(src.get("urls", []))
        if pages:                                   # pages de promos données à la main
            for u in pages:
                text = read(u)
                if text and src.get("follow_links"):
                    for link in product_links(text, u, src["follow_links"], int(src.get("max_links", 30))):
                        if f.pages >= per_store:
                            break
                        read(link)
        elif src.get("site"):                       # découverte automatique
            if not cache.get("urls") or now - cache.get("ts", 0) > DISCOVER_EVERY_DAYS * 86400:
                urls, why = discover(src, f, log)
                log(f"  [{cc}] {store}: {why}")
                if urls is None:
                    state.update(status="unreachable" if "injoignable" in why else
                                 "refused" if "refuse" in why else "blocked", message=why)
                    return state, [], logs
                cache.update(ts=now, urls=urls, pos=0, note=why)
            urls = cache.get("urls", [])
            if not urls:
                state.update(status="no_products", message=cache.get("note") or "aucune fiche produit trouvée")
                return state, [], logs
            good = [u for u in cache.get("good", []) if u in set(urls)]
            revisit = good[: per_store // 2]
            pos = cache.get("pos", 0) % len(urls)
            fresh = [u for u in (urls[pos:] + urls[:pos]) if u not in revisit][: per_store - len(revisit)]
            cache["pos"] = (pos + len(fresh)) % len(urls)
            fails = 0
            for u in revisit + fresh:
                if read(u) is None:
                    fails += 1
                    if fails >= 4 and not items_out:      # le site refuse : on arrête, on n'insiste pas
                        break
        state["pages"] = f.pages
        state["products"] = len(items_out)
        if not items_out:
            err = state.get("last_error", "")
            if "robots" in err:
                state.update(status="blocked", message=err)
            elif re.search(r"(403|429|401|blocage)", err):
                state.update(status="refused", message="le site refuse les robots (" + err + ")")
            elif err.startswith("HTTP 0") or "Name or service" in err or "getaddrinfo" in err:
                state.update(status="unreachable", message=err)
            else:
                state.update(status="no_data", message="pages lues mais sans prix lisible (lecteur sur mesure nécessaire)")
        else:
            state["message"] = f"{len(items_out)} produits lus"
    except Exception as e:  # un magasin en panne ne doit jamais bloquer les autres
        state.update(status="error", message=str(e)[:200])
    finally:
        cache["good"] = cache.get("good", [])[-500:]
        save_json(cache_path, cache, compact=True)
    return state, items_out, logs


def merge_country(cc, results, now):
    currency = COUNTRIES[cc][0]
    hist_path = os.path.join(HIST, f"{cc}.json")
    hist = load_json(hist_path, {})
    seen_now = set()
    for src, items in results:
        for it in items:
            if it["currency"] and it["currency"] != currency:
                continue
            cat = categorize(it["title"], src.get("category"))
            if not cat or not it["price"] or it["price"] <= 0:
                continue
            k = pid(it["url"])
            rec = hist.setdefault(k, {"id": k, "first": now, "p": []})
            rec.update({"t": it["title"], "u": it["url"], "i": it["image"], "s": it["store"],
                        "b": detect_brand(it["title"], it["brand"]), "c": cat, "last": now})
            if it["ref"] and it["ref"] > it["price"]:
                rec["ref"] = it["ref"]
            if not rec["p"] or now - rec["p"][-1][0] > 600 or rec["p"][-1][1] != it["price"]:
                rec["p"].append([now, it["price"]])
            seen_now.add(k)
    cutoff = now - (WINDOW_DAYS + 1) * 86400
    for k in list(hist):
        hist[k]["p"] = [x for x in hist[k]["p"] if x[0] >= cutoff]
        if not hist[k]["p"] or hist[k].get("last", 0) < cutoff:
            del hist[k]
    save_json(hist_path, hist, compact=True)
    # une offre reste affichée jusqu'à 6 h après le dernier relevé (les magasins sont lus par rotation)
    recent = [k for k in hist if now - hist[k].get("last", 0) <= 6 * 3600]
    deals = [d for k in recent for d in [compute_deal(hist[k], now)] if d]
    deals.sort(key=lambda d: (-d["discount"], -d["save"]))
    return deals


# ---------------------------------------------------------------- programme principal
def main():
    from concurrent.futures import ThreadPoolExecutor
    ap = argparse.ArgumentParser(description="TopDeals.me collector")
    ap.add_argument("--test", metavar="URL", help="teste une page et affiche les produits trouvés")
    ap.add_argument("--country", help="mettre à jour un seul pays (ex. US)")
    ap.add_argument("--store", help="mettre à jour un seul magasin (nom exact)")
    args = ap.parse_args()

    conf = load_json(os.path.join(ROOT, "sources.json"), {})
    settings = conf.get("settings", {})

    if args.test:
        fetcher = Fetcher(settings.get("user_agent", "TopDealsBot/1.0"), settings.get("delay_seconds", 5))
        text, why = fetcher.get(args.test)
        print(f"Résultat : {why}")
        if not text:
            return 1
        items = extract(text, args.test)
        print(f"{len(items)} produits trouvés avec prix")
        for it in items[:40]:
            cat = categorize(it["title"]) or "-"
            print(f"  [{cat:12}] {it['price']} {it['currency'] or ''} "
                  f"(réf. {it['ref'] or '-'}) {it['title'][:70]}\n      {it['url']}")
        return 0

    mode = os.environ.get("DEMO", "").strip().lower()
    demo = mode == "1"            # 1 : tout en démo ; auto : démo seulement pour les pays sans vraie offre
    only = args.country.upper() if args.country else None
    now = now_ts()
    stamp = dt.datetime.fromtimestamp(now, dt.timezone.utc).isoformat(timespec="minutes")
    jobs = []
    if not demo:
        for cc in COUNTRIES:
            if only and cc != only:
                continue
            for src in conf.get("countries", {}).get(cc, {}).get("sources", []):
                if src.get("enabled", True) and (not args.store or src.get("store") == args.store):
                    jobs.append((cc, src))
    results = {cc: [] for cc in COUNTRIES}
    status = load_json(os.path.join(DATA, "status.json"), {}).get("stores", {}) if (only or args.store) else {}
    if jobs:
        with ThreadPoolExecutor(max_workers=int(settings.get("parallel_stores", 24))) as ex:
            futs = [(cc, src, ex.submit(run_store, cc, src, settings, now)) for cc, src in jobs]
            for cc, src, fu in futs:
                state, items, logs = fu.result()
                print("\n".join(logs) or f"  [{cc}] {src['store']}: rien")
                results[cc].append((src, items))
                state["checked"] = stamp
                status[f"{cc}|{state['store']}"] = dict(state, country=cc)
    summary = {}
    for cc, (currency, name) in COUNTRIES.items():
        if only and cc != only:
            continue
        deals = [] if demo else merge_country(cc, results[cc], now)
        is_demo = demo or (mode == "auto" and not deals)
        if is_demo:
            deals = demo_deals(cc, currency)
        save_json(os.path.join(DATA, f"{cc}.json"), {
            "country": cc, "name": name, "currency": currency, "updated": stamp,
            "demo": is_demo, "count": len(deals), "deals": deals}, compact=True)
        summary[cc] = len(deals)
    if not demo:
        save_json(os.path.join(DATA, "status.json"), {"updated": stamp, "stores": status})
    print("Offres par pays :", json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
