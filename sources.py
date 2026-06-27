"""
Sony price/availability comparison across 6 Egyptian camera stores.
Each fetcher returns a list of dicts:
  {store, name, type, price (float|None), currency, in_stock (bool|None), url, raw_cat}

Networking: every request tries a direct connection first, then falls back to the
ZenRows proxy (if ZENROWS_KEY is set) so a flaky CI runner network can't drop a store.
"""
import re, os, json, html, requests
from urllib.parse import urlencode
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept": "application/json"}
TIMEOUT = 35
ZENROWS_KEY = os.environ.get("ZENROWS_KEY")

SESSION = requests.Session()
_retry = Retry(total=2, connect=2, read=2, backoff_factor=1,
               status_forcelist=(429, 500, 502, 503, 504),
               allowed_methods=frozenset(["GET"]))
SESSION.mount("https://", HTTPAdapter(max_retries=_retry))
SESSION.mount("http://", HTTPAdapter(max_retries=_retry))

def _zen_json(full_url, js, premium):
    z = {"url": full_url, "apikey": ZENROWS_KEY}
    if js: z["js_render"] = "true"
    if premium: z["premium_proxy"] = "true"
    try:
        r = SESSION.get("https://api.zenrows.com/v1/", params=z, timeout=120)
        if r.status_code == 200:
            d = r.json()
            if isinstance(d, (list, dict)):
                return d
    except Exception:
        pass
    return None

def _zen_text(full_url, js, premium):
    z = {"url": full_url, "apikey": ZENROWS_KEY}
    if js: z["js_render"] = "true"
    if premium: z["premium_proxy"] = "true"
    try:
        r = SESSION.get("https://api.zenrows.com/v1/", params=z, timeout=120)
        if r.status_code == 200 and r.text:
            return r.text
    except Exception:
        pass
    return None

def fetch_json(base_url, params=None, protected=False):
    """Return parsed JSON list/dict. Direct first (clean sites); ZenRows escalation.
    protected=True sites (Cloudflare/WAF) skip direct and use JS render + residential proxy."""
    full = base_url + (("?" + urlencode(params)) if params else "")
    if not protected:
        try:
            r = SESSION.get(full, headers=HEADERS, timeout=TIMEOUT)
            if r.status_code == 200:
                data = r.json()
                if isinstance(data, (list, dict)):
                    return data
        except Exception:
            pass
    if ZENROWS_KEY:
        attempts = [(True, True)] if protected else [(False, False), (True, True)]
        for js, prem in attempts:
            d = _zen_json(full, js, prem)
            if d is not None:
                return d
    raise RuntimeError(f"all fetch strategies failed: {base_url}")

def fetch_text(url, protected=False):
    if not protected:
        try:
            r = SESSION.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT)
            if r.status_code == 200 and r.text:
                return r.text
        except Exception:
            pass
    if ZENROWS_KEY:
        attempts = [(True, True)] if protected else [(False, False), (True, True)]
        for js, prem in attempts:
            t = _zen_text(url, js, prem)
            if t is not None:
                return t
    raise RuntimeError(f"all fetch strategies failed: {url}")

def _clean(name):
    return html.unescape(name or "").strip()

# ---------------------------------------------------------------- classification
LENS_HINT = re.compile(r"\b(\d{1,3}(?:-\d{1,3})?\s?mm)\b|\blens\b|f/?\d", re.I)
CAM_HINT  = re.compile(r"\b(a7r?[civx]+|a7c|a9|a1\b|a6\d00|zv-?e?\d+|fx\d+|"
                       r"alpha|mirrorless|cinema camera|body only)\b", re.I)
ACC_HINT  = re.compile(r"\b(microphone|memory card|card reader|flash|grip|battery|"
                       r"charger|cage|filter|tripod|bag|strap|adapter|remote|"
                       r"headphone|speaker|monitor|gimbal|cleaning|cap|"
                       r"gp-vpt|gp-|vct-|ecm-)\b", re.I)

def classify(name, cat=""):
    nm = name.lower(); cl = cat.lower()
    if ACC_HINT.search(name):
        return "Other"
    cam_name = bool(CAM_HINT.search(name)) or any(w in nm for w in
                ("mirrorless","cinema camera","camcorder","xdcam","nxcam"))
    lens_name = ("lens" in nm) or bool(re.search(r"\d{1,3}(?:-\d{1,3})?\s?mm", nm))
    if cam_name and not lens_name: return "Camera"
    if lens_name and not cam_name: return "Lens"
    if cam_name and lens_name:
        if "lens" in nm and not any(w in nm for w in ("kit","with","mirrorless","camera","body")):
            return "Lens"
        return "Camera"
    if "lens" in cl and "camera" not in cl: return "Lens"
    if "camera" in cl and "lens" not in cl: return "Camera"
    return "Other"

# ---------------------------------------------------------------- WooCommerce
def woo(store, base, *, category=None, brand=None, protected=False):
    out, page = [], 1
    while True:
        params = {"per_page": 100, "page": page}
        if category: params["category"] = category
        if brand:    params["brand"] = brand
        items = fetch_json(f"{base}/wp-json/wc/store/v1/products", params, protected=protected)
        if not isinstance(items, list) or not items:
            break
        for p in items:
            if not isinstance(p, dict): continue
            cats = ", ".join(c.get("name","") for c in p.get("categories",[]))
            price = p.get("prices",{}).get("price")
            try: price = float(price) if price not in (None,"") else None
            except: price = None
            if price == 0: price = None
            out.append(dict(
                store=store, name=_clean(p.get("name")),
                type=classify(_clean(p.get("name")), cats),
                price=price, currency="EGP",
                in_stock=p.get("is_in_stock"),
                url=p.get("permalink"), raw_cat=cats))
        if len(items) < 100: break
        page += 1
    return out

def fetch_shams():
    return (woo("shams", "https://www.shams-stores.com", category=116, protected=True) +
            woo("shams", "https://www.shams-stores.com", category=167, protected=True))

def fetch_cameratk():
    return (woo("cameratk", "https://cameratk.com", category=43) +
            woo("cameratk", "https://cameratk.com", category=49))

def fetch_elfakharany():
    return woo("elfakharany", "https://elfakharanydigital.com", brand=241)

# ---------------------------------------------------------------- Shopify (DMT)
def shopify_collection(store, base, handle, forced_type):
    out, page = [], 1
    while True:
        data = fetch_json(f"{base}/collections/{handle}/products.json", {"limit":250,"page":page})
        prods = data.get("products",[]) if isinstance(data, dict) else []
        if not prods: break
        for p in prods:
            v = (p.get("variants") or [{}])[0]
            try: price = float(v.get("price")) if v.get("price") else None
            except: price = None
            name = _clean(p.get("title"))
            out.append(dict(
                store=store, name=name,
                type=forced_type or classify(name, p.get("product_type","")),
                price=price, currency="EGP",
                in_stock=any(vv.get("available") for vv in p.get("variants",[])),
                url=f"{base}/products/{p.get('handle')}",
                raw_cat=p.get("product_type","")))
        if len(prods) < 250: break
        page += 1
    return out

def fetch_dmt():
    return (shopify_collection("dmt","https://www.dmt-stores.com","sony-cameras-1","Camera") +
            shopify_collection("dmt","https://www.dmt-stores.com","sony-e-mount-lenses","Lens"))

# ---------------------------------------------------------------- Kareem (Eldokan SSR)
STATE_RE = re.compile(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', re.S)

def fetch_kareem(brand_id=8697):
    out, page = [], 1
    while True:
        url = f"https://kareemstores.com/en/products?brand_id={brand_id}&page={page}"
        text = fetch_text(url)
        m = STATE_RE.search(text or "")
        if not m: break
        try: state = json.loads(m.group(1))
        except Exception: break
        key = next((k for k in state if k.startswith("products-list") and f"page={page}" in k), None) \
              or next((k for k in state if k.startswith("products-list")), None)
        if not key: break
        data = (state[key].get("data") if isinstance(state[key], dict) else None) or {}
        prods = data.get("products") or []
        if not prods: break
        for p in prods:
            cat = p.get("category") or {}
            subs = ", ".join(s.get("name","") for s in cat.get("sub_categories",[]))
            catname = f"{cat.get('name','')} {subs}"
            name = _clean(p.get("name_en") or p.get("name"))
            try: price = float(p.get("price")) if p.get("price") is not None else None
            except: price = None
            if price == 0: price = None
            out.append(dict(
                store="kareem", name=name,
                type=classify(name, catname),
                price=price, currency="EGP",
                in_stock=bool(p.get("in_stock")),
                url=p.get("share_link") or f"https://kareemstores.com/en/product/{p.get('slug')}",
                raw_cat=catname.strip()))
        if len(prods) < 24: break
        page += 1
        if page > 30: break
    return out

# ---------------------------------------------------------------- iCam (Cloudflare -> ZenRows)
def fetch_icam(zenrows_key=None):
    global ZENROWS_KEY
    if zenrows_key: ZENROWS_KEY = zenrows_key
    if not ZENROWS_KEY: return []
    import sys

    # --- diagnostic probe: what does ZenRows actually return for iCam? ---
    probe_url = "https://icamstore.net/wp-json/wc/store/v1/products/brands?per_page=100"
    for js, prem in [(True, True)]:
        z = {"url": probe_url, "apikey": ZENROWS_KEY, "js_render":"true", "premium_proxy":"true"}
        try:
            r = SESSION.get("https://api.zenrows.com/v1/", params=z, timeout=120)
            print(f"[icam-probe] storeAPI status={r.status_code} "
                  f"body[:160]={r.text[:160]!r}", file=sys.stderr)
        except Exception as e:
            print(f"[icam-probe] storeAPI error: {e}", file=sys.stderr)

    # --- attempt 1: WooCommerce Store API via ZenRows ---
    sony_id = None
    try:
        for b in fetch_json("https://icamstore.net/wp-json/wc/store/v1/products/brands",
                            {"per_page":100}, protected=True):
            if isinstance(b, dict) and "son" in b.get("name","").lower():
                sony_id = b["id"]; break
    except Exception as e:
        print(f"[icam] brands lookup failed: {e}", file=sys.stderr)
    if sony_id:
        out, page = [], 1
        while True:
            try:
                items = fetch_json("https://icamstore.net/wp-json/wc/store/v1/products",
                                   {"per_page":100,"page":page,"brand":sony_id}, protected=True)
            except Exception:
                break
            if not isinstance(items, list) or not items: break
            for p in items:
                if not isinstance(p, dict): continue
                cats = ", ".join(c.get("name","") for c in p.get("categories",[]))
                price = p.get("prices",{}).get("price")
                try: price = float(price) if price not in (None,"") else None
                except: price = None
                if price == 0: price = None
                out.append(dict(store="icam", name=_clean(p.get("name")),
                    type=classify(_clean(p.get("name")), cats), price=price, currency="EGP",
                    in_stock=p.get("is_in_stock"), url=p.get("permalink"), raw_cat=cats))
            if len(items) < 100: break
            page += 1
        if out:
            print(f"[icam] store API ok: {len(out)} products", file=sys.stderr)
            return out

    # --- attempt 2: parse the HTML Sony brand page (the proven approach) ---
    print("[icam] store API empty -> trying HTML brand page", file=sys.stderr)
    out = _icam_html()
    print(f"[icam] HTML parse: {len(out)} products", file=sys.stderr)
    return out

def _icam_html():
    """Scrape icamstore Sony brand pages (WooCommerce markup) through ZenRows."""
    import sys
    out, page = [], 1
    while True:
        url = f"https://icamstore.net/brand/sony/page/{page}/" if page > 1 \
              else "https://icamstore.net/brand/sony/"
        try:
            t = fetch_text(url, protected=True)
        except Exception as e:
            print(f"[icam-html] fetch failed p{page}: {e}", file=sys.stderr); break
        # each product card
        cards = re.findall(r"<li[^>]*class=\"[^\"]*\bproduct\b[^\"]*\"[^>]*>(.*?)</li>", t, re.S)
        if not cards: break
        found = 0
        for c in cards:
            mname = re.search(r"woocommerce-loop-product__title[^>]*>(.*?)<", c, re.S) or \
                    re.search(r"<h2[^>]*>(.*?)<", c, re.S) or re.search(r"<h3[^>]*>(.*?)<", c, re.S)
            murl  = re.search(r"<a[^>]+href=\"([^\"]+)\"", c)
            if not mname or not murl: continue
            name = _clean(re.sub(r"<[^>]+>", "", mname.group(1)))
            if not name: continue
            mprice = re.findall(r"woocommerce-Price-amount[^>]*>.*?([\d.,]{2,})", c, re.S)
            price = None
            if mprice:
                try: price = float(mprice[-1].replace(",", "").replace(".", "") or 0) or None
                except: price = None
            in_stock = "outofstock" not in c.lower()
            out.append(dict(store="icam", name=name,
                type=classify(name, ""), price=price, currency="EGP",
                in_stock=in_stock, url=murl.group(1), raw_cat="brand/sony"))
            found += 1
        if found == 0 or page > 15: break
        page += 1
    return out

ALL_FETCHERS = {
    "dmt": fetch_dmt, "shams": fetch_shams, "cameratk": fetch_cameratk,
    "elfakharany": fetch_elfakharany, "kareem": fetch_kareem,
}
