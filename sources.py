"""
Sony price/availability comparison across 6 Egyptian camera stores.
Each fetcher returns a list of dicts:
  {store, name, type, price (float|None), currency, in_stock (bool|None), url, raw_cat}
"""
import re, requests, html
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept": "application/json"}
TIMEOUT = 40

# Session with automatic retries: survives transient DNS/connection blips and 5xx
SESSION = requests.Session()
_retry = Retry(total=4, connect=4, read=3, backoff_factor=2,
               status_forcelist=(429, 500, 502, 503, 504),
               allowed_methods=frozenset(["GET"]))
SESSION.mount("https://", HTTPAdapter(max_retries=_retry))
SESSION.mount("http://", HTTPAdapter(max_retries=_retry))

def _get(url, **kw):
    return SESSION.get(url, headers=HEADERS, timeout=TIMEOUT, **kw)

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
        # kit body ("... with 16-50mm Lens") is a Camera; a bare lens stays Lens
        if "lens" in nm and not any(w in nm for w in ("kit","with","mirrorless","camera","body")):
            return "Lens"
        return "Camera"
    if "lens" in cl and "camera" not in cl: return "Lens"
    if "camera" in cl and "lens" not in cl: return "Camera"
    return "Other"

# ---------------------------------------------------------------- WooCommerce
def woo(store, base, *, category=None, brand=None):
    out, page = [], 1
    while True:
        params = {"per_page": 100, "page": page}
        if category: params["category"] = category
        if brand:    params["brand"] = brand
        r = _get(f"{base}/wp-json/wc/store/v1/products", params=params)
        if r.status_code != 200: break
        items = r.json()
        if not items: break
        for p in items:
            cats = ", ".join(c.get("name","") for c in p.get("categories",[]))
            price = p.get("prices",{}).get("price")
            try: price = float(price) if price not in (None,"") else None
            except: price = None
            if price == 0: price = None  # 0 = call-for-price / unlisted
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
    return (woo("shams", "https://www.shams-stores.com", category=116) +   # Sony cameras
            woo("shams", "https://www.shams-stores.com", category=167))     # Sony lens

def fetch_cameratk():
    return (woo("cameratk", "https://cameratk.com", category=43) +
            woo("cameratk", "https://cameratk.com", category=49))

def fetch_elfakharany():
    return woo("elfakharany", "https://elfakharanydigital.com", brand=241)

# ---------------------------------------------------------------- Shopify (DMT)
def shopify_collection(store, base, handle, forced_type):
    out, page = [], 1
    while True:
        r = _get(f"{base}/collections/{handle}/products.json", params={"limit":250,"page":page})
        if r.status_code != 200: break
        prods = r.json().get("products",[])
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
import json
STATE_RE = re.compile(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', re.S)

def fetch_kareem(brand_id=8697):
    out, page = [], 1
    while True:
        url = f"https://kareemstores.com/en/products?brand_id={brand_id}&page={page}"
        r = SESSION.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT)
        m = STATE_RE.search(r.text)
        if not m: break
        state = json.loads(m.group(1))
        key = next((k for k in state if k.startswith("products-list") and f"page={page}" in k), None)
        if not key:
            key = next((k for k in state if k.startswith("products-list")), None)
        if not key: break
        data = state[key].get("data") or {}
        prods = data.get("products") or []
        if not prods: break
        for p in prods:
            cat = p.get("category") or {}
            subs = ", ".join(s.get("name","") for s in cat.get("sub_categories",[]))
            catname = f"{cat.get('name','')} {subs}"
            name = _clean(p.get("name_en") or p.get("name"))
            try: price = float(p.get("price")) if p.get("price") is not None else None
            except: price = None
            url_p = p.get("share_link") or \
                    f"https://kareemstores.com/en/product/{p.get('slug')}"
            out.append(dict(
                store="kareem", name=name,
                type=classify(name, catname),
                price=price, currency="EGP",
                in_stock=bool(p.get("in_stock")),
                url=url_p, raw_cat=catname.strip()))
        # stop if fewer than a full page
        if len(prods) < 24: break
        page += 1
        if page > 30: break
    return out

# ---------------------------------------------------------------- iCam (ZenRows)
def fetch_icam(zenrows_key=None):
    """Cloudflare-protected WooCommerce. Uses ZenRows to proxy the Store API."""
    if not zenrows_key:
        return []  # skipped until key provided
    def zget(target, params):
        from urllib.parse import urlencode
        full = target + "?" + urlencode(params)
        z = {"url": full, "apikey": zenrows_key, "js_render": "true"}
        r = SESSION.get("https://api.zenrows.com/v1/", params=z, timeout=90)
        return r
    # 1) resolve Sony brand id
    rb = zget("https://icamstore.net/wp-json/wc/store/v1/products/brands", {"per_page":100})
    sony_id = None
    try:
        for b in rb.json():
            if "son" in b.get("name","").lower(): sony_id = b["id"]; break
    except Exception:
        pass
    out, page = [], 1
    while sony_id:
        r = zget("https://icamstore.net/wp-json/wc/store/v1/products",
                 {"per_page":100,"page":page,"brand":sony_id})
        try: items = r.json()
        except Exception: break
        if not isinstance(items, list) or not items: break
        for p in items:
            cats = ", ".join(c.get("name","") for c in p.get("categories",[]))
            price = p.get("prices",{}).get("price")
            try: price = float(price) if price not in (None,"") else None
            except: price = None
            out.append(dict(
                store="icam", name=_clean(p.get("name")),
                type=classify(_clean(p.get("name")), cats),
                price=price, currency="EGP",
                in_stock=p.get("is_in_stock"),
                url=p.get("permalink"), raw_cat=cats))
        if len(items) < 100: break
        page += 1
    return out

ALL_FETCHERS = {
    "dmt": fetch_dmt, "shams": fetch_shams, "cameratk": fetch_cameratk,
    "elfakharany": fetch_elfakharany, "kareem": fetch_kareem,
}
