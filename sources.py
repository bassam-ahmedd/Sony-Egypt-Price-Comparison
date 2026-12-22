"""
Sony price/availability comparison across 6 Egyptian camera stores.
Each fetcher returns a list of dicts:
  {store, name, type, price (float|None), currency, in_stock (bool|None), url, raw_cat}
Networking: every request tries a direct connection first, then falls back to the
ZenRows proxy (if ZENROWS_KEY is set) so a flaky CI runner network can't drop a store.
"""
import re, os, sys, json, html, requests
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

def _log_fail(where, url, r=None, err=None):
    # Only logged for stores listed in LOG_FAIL_HOSTS, to keep logs short.
    if not any(h in url for h in LOG_FAIL_HOSTS): return
    if r is not None:
        body = (r.text or "")[:160].replace("\n", " ")
        print(f"[fetch] {where} -> HTTP {r.status_code} {r.headers.get('content-type','')} | {body}", file=sys.stderr)
    else:
        print(f"[fetch] {where} -> {type(err).__name__}: {str(err)[:160]}", file=sys.stderr)

LOG_FAIL_HOSTS = ("shams-stores.com",)

def _zen_json(full_url, js, premium):
    z = {"url": full_url, "apikey": ZENROWS_KEY}
    if js: z["js_render"] = "true"
    if premium: z["premium_proxy"] = "true"
    try:
        r = SESSION.get("https://api.zenrows.com/v1/", params=z, timeout=120)
        if r.status_code == 200:
            try:
                d = r.json()
                if isinstance(d, (list, dict)):
                    return d
            except ValueError:
                pass
        _log_fail(f"zenrows js={js} premium={premium}", full_url, r=r)
    except Exception as e:
        _log_fail(f"zenrows js={js} premium={premium}", full_url, err=e)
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
                try:
                    data = r.json()
                    if isinstance(data, (list, dict)):
                        return data
                except ValueError:
                    pass
            _log_fail("direct", full, r=r)
        except Exception as e:
            _log_fail("direct", full, err=e)
    if ZENROWS_KEY:
        attempts = [(False, True), (True, True)] if protected else [(False, False), (True, True)]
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
ACC_HINT  = re.compile(r"\b(microphone|memory card|sd card|card reader|flash\b|speedlite|"
    r"grip|battery|charger|cage|filter|tripod|monopod|bag|backpack|pouch|strap|adapter|"
    r"remote|headphone|speaker|monitor|gimbal|stabilizer|cleaning|lens cap|"
    r"cover|case|\brig\b|bracket|\bfan\b|cooling|\bhood\b|clamp|\bdock\b|skin|protector|"
    r"holder|baseplate|l-bracket|follow focus|matte box|teleconverter|extension tube|"
    r"shooting grip|gp-vpt|gp-|vct-|ecm-|"
    r"godox|smallrig|ulanzi|nisi|easycover|generic|tilta|neewer|joby|manfrotto|hahnel|"
    r"peak design|saramonic|boya|sandisk|lexar|benro|aputure|nanlite|zhiyun|hollyland|"
    r"\brode\b|insta360|jjc|sennheiser)\b", re.I)
ACC_CAT = ("accessor","bag","flash","tripod","support","stabil","audio",
           "microphone","memory","storage","cleaning","battery","charger","gimbal")

# Lenses/bodies for a non-Sony-E mount that occasionally show up in a store's Sony
# collection (e.g. a Canon-EF Samyang filed under DMT's sony-e-mount-lenses).
FOREIGN_MOUNT = re.compile(
    r"\b(for canon|canon ef|canon rf|ef-mount|rf-mount|nikon|nikon z|nikon f|"
    r"fuji|fujifilm|x-mount|x mount|micro four thirds|mft|m4/3|m43|"
    r"l-mount|leica|pentax|olympus|four thirds)\b", re.I)

# This is a SONY price comparison. Third-party E-mount lenses (Sigma/Tamron/Viltrox/
# Samyang/Laowa/Thypoch...) carry "(Sony E)" in their names, so they slip past the
# Sony search and -- because lens_key has no brand component -- a Viltrox 23/1.4 and a
# Sigma 23/1.4 both key to "23F1.4" and cross-match into one wrong row. Excluding the
# brands here keeps the sheet Sony-only and removes that whole class of false match.
# NB: Sony-branded Zeiss optics (Distagon / Planar / Vario-Tessar / "Ziess") start with
# "Sony" and contain none of these tokens, so they are kept.
THIRD_PARTY_BRAND = re.compile(
    r"\b(sigma|tamron|viltrox|samyang|rokinon|laowa|venus optics|thypoch|tokina|"
    r"meike|7artisans|ttartisan|yongnuo|astrhori|pergear|zhongyi|mitakon|"
    r"batis|loxia|touit)\b", re.I)

def classify(name, cat=""):
    name = (name or "").replace("\u03b1","a").replace("\u0391","A")  # greek alpha -> a, so a6400 is caught
    if FOREIGN_MOUNT.search(name):
        return "Other"
    if THIRD_PARTY_BRAND.search(name):     # Sony-only: drop Sigma/Tamron/Viltrox/Samyang/Laowa/etc.
        return "Other"
    nm = name.lower(); cl = (cat or "").lower()
    if ACC_HINT.search(name):              # accessory words in the NAME -> Other (runs first)
        return "Other"
    cam_name = bool(CAM_HINT.search(name)) or any(w in nm for w in
                ("mirrorless","cinema camera","camcorder","xdcam","nxcam"))
    lens_name = ("lens" in nm) or bool(re.search(r"\d{1,3}(?:-\d{1,3})?\s?mm", nm))
    # A clear product NAME beats a noisy category. iCam files its Sony lenses under a
    # category whose name contains "accessories" (lenses-accessories); resolving the
    # name first stops the category-accessor guard below from mislabelling them Other.
    if lens_name and not cam_name: return "Lens"
    if cam_name and not lens_name: return "Camera"
    if cam_name and lens_name:
        if "lens" in nm and not any(w in nm for w in ("kit","with","mirrorless","camera","body")):
            return "Lens"
        return "Camera"
    # name ambiguous -> fall back to category signals
    if any(w in cl for w in ACC_CAT):          # iCam labels accessories 'Camera Accessories' etc.
        return "Other"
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
            print(f"[{store}] category={category} brand={brand} page={page}: "
                  f"{type(items).__name__} {str(items)[:150] if not isinstance(items, list) else 'empty'}",
                  file=sys.stderr)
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
        if len(items) < 100 or page >= 30: break
        page += 1
    return out

# shams and cameratk returned no data from Dec 3 2026 with category IDs 116/167 and 43/49.
# Try the stores' current category slugs (from their menus), log what each returns,
# and try shams directly before ZenRows (its Store API answered a plain request).
def _woo_any(store, base, cats, protected=False):
    rows, seen = [], set()
    for c in cats:
        try:
            got = woo(store, base, category=c, protected=protected)
        except Exception as e:
            print(f"[{store}] category {c} failed: {e}", file=sys.stderr); continue
        print(f"[{store}] category {c}: {len(got)} products", file=sys.stderr)
        for r in got:
            if r.get("url") not in seen:
                seen.add(r.get("url")); rows.append(r)
    return rows

# shams answers 403 to GitHub runners and shows a bot-check page through plain ZenRows.
# One ZenRows call per page: JS render + premium proxy + a wait so the check page clears.
# The rendered page wraps the JSON in HTML, so pull the JSON array out of it.
SHAMS_ZEN_COST = 0.0

def _shams_json(full_url):
    global SHAMS_ZEN_COST
    if not ZENROWS_KEY: return None
    z = {"url": full_url, "apikey": ZENROWS_KEY, "js_render": "true",
         "premium_proxy": "true", "wait": "8000"}
    try:
        r = requests.get("https://api.zenrows.com/v1/", params=z, timeout=180)
    except Exception as e:
        _log_fail("zenrows wait", full_url, err=e); return None
    try: SHAMS_ZEN_COST += float(r.headers.get("X-Request-Cost") or 0)
    except ValueError: pass
    if r.status_code == 200:
        t = r.text or ""
        try:
            d = json.loads(t)
            if isinstance(d, list): return d
        except ValueError:
            pass
        i, j = t.find("["), t.rfind("]")
        if i != -1 and j > i:
            try:
                d = json.loads(html.unescape(re.sub(r"<[^>]+>", "", t[i:j+1])))
                if isinstance(d, list): return d
            except ValueError:
                pass
    _log_fail("zenrows wait", full_url, r=r)
    return None

def fetch_shams():
    base = "https://www.shams-stores.com/wp-json/wc/store/v1/products"
    out, seen = [], set()
    for cat in ["mirrorless-cameras", "sony-e-mount"]:
        page, n = 1, 0
        while page <= 10:
            items = _shams_json(base + "?" + urlencode({"per_page": 100, "page": page, "category": cat}))
            if not items: break
            for p in items:
                if not isinstance(p, dict) or p.get("permalink") in seen: continue
                seen.add(p.get("permalink")); n += 1
                cats = ", ".join(c.get("name","") for c in p.get("categories",[]))
                price = p.get("prices",{}).get("price")
                try: price = float(price) if price not in (None,"") else None
                except: price = None
                if price == 0: price = None
                out.append(dict(store="shams", name=_clean(p.get("name")),
                    type=classify(_clean(p.get("name")), cats), price=price, currency="EGP",
                    in_stock=p.get("is_in_stock"), url=p.get("permalink"), raw_cat=cats))
            if len(items) < 100: break
            page += 1
        print(f"[shams] category {cat}: {n} products", file=sys.stderr)
    print(f"[shams] ZenRows cost this run: {SHAMS_ZEN_COST:g}", file=sys.stderr)
    return out

def fetch_cameratk():
    return _woo_any("cameratk", "https://cameratk.com",
                    ["mirrorless-cameras", "cameras", "sony-e", "lenses"])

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
            ptype = forced_type or classify(name, p.get("product_type",""))
            # Even in a forced-type collection, keep foreign-mount and third-party brands out.
            if FOREIGN_MOUNT.search(name) or THIRD_PARTY_BRAND.search(name):
                ptype = "Other"
            out.append(dict(
                store=store, name=name,
                type=ptype,
                price=price, currency="EGP",
                in_stock=any(vv.get("available") for vv in p.get("variants",[])),
                url=f"{base}/products/{p.get('handle')}",
                raw_cat=p.get("product_type","")))
        if len(prods) < 250: break
        page += 1
    return out

# DMT files a few products under a wrong product slug, so their link points at a
# different lens. Map bad handle -> correct handle (keying/price stay correct; this only
# fixes the displayed URL). VERIFY each 'good' handle resolves on dmt-stores.com before
# trusting it -- a wrong handle here just swaps one broken link for another.
_DMT_SLUG_FIX = {
    "sony-fe-35mm-f-1-8-lens": "sony-fe-35mm-f-1-4-gm-lens-sony-e",   # 35/1.4 GM was mislinked to 35/1.8
}

def fetch_dmt():
    rows = (shopify_collection("dmt","https://www.dmt-stores.com","sony-cameras-1","Camera") +
            shopify_collection("dmt","https://www.dmt-stores.com","sony-e-mount-lenses","Lens"))
    base = "https://www.dmt-stores.com/products/"
    for r in rows:
        url = r.get("url") or ""
        for bad, good in _DMT_SLUG_FIX.items():
            if url.endswith("/" + bad):
                r["url"] = base + good
                break
    return rows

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
# Pass 2 parses the Sony-Lens category HTML (Woodmart theme). ZenRows returns this page
# in an inconsistent escaping state (raw / single-escaped / double-escaped) that varies
# run to run, so instead of guessing we generate all three decodings and parse whichever
# yields the most product titles. Parse is driven off the title anchors (reliable),
# price/stock taken from the slice between one title and the next.
# NOTE: the cameras-via-search pass already returns the Sony lenses too (they were just
# mis-typed Other before the classify fix), so this HTML pass is now a fallback/insurance
# layer rather than the sole source. It can be disabled to save ZenRows credits.
ICAM_LENS_URL = ("https://icamstore.net/product-category/"
                 "lenses-accessories/lenses/sony-lens/")
_ICAM_TITLE = re.compile(r'wd-entities-title.*?<a[^>]*?href="(https://icamstore\.net/product/[^"]+)"[^>]*>(.*?)</a>', re.S | re.I)
_ICAM_AMOUNT = re.compile(r'woocommerce-Price-amount[^>]*>\s*<bdi>(.*?)</bdi>', re.S | re.I)
_ICAM_INS    = re.compile(r'<ins\b[^>]*>(.*?)</ins>', re.S | re.I)
_TAG = re.compile(r'<[^>]+>')

def _icam_decodings(txt):
    """Yield the raw text plus up to two successive html.unescape passes, so a
    raw / single-escaped / double-escaped page all get a chance to parse."""
    seen = []
    cur = txt
    for _ in range(3):
        if cur in seen:
            break
        seen.append(cur)
        nxt = html.unescape(cur)
        if nxt == cur:
            break
        cur = nxt
    return seen

def _icam_price_from_card(card):
    """Return float price or None. Prefer the sale <ins> amount, else the first amount."""
    ins = _ICAM_INS.search(card)
    blob = ins.group(1) if ins else card
    amounts = _ICAM_AMOUNT.findall(blob) or _ICAM_AMOUNT.findall(card)
    if not amounts:
        return None
    raw = html.unescape(_TAG.sub("", amounts[0]))
    digits = re.sub(r"[^\d.]", "", raw.replace(",", ""))
    try:
        v = float(digits)
        return v if v > 0 else None
    except Exception:
        return None

def _icam_parse_page(txt):
    """Parse one category page's HTML -> list of lens dicts. Tries every escaping
    decoding and uses whichever yields the most product titles."""
    best = []
    for cand in _icam_decodings(txt):
        hits = list(_ICAM_TITLE.finditer(cand))
        if len(hits) <= len(best):
            continue
        rows = []
        for i, m in enumerate(hits):
            link = m.group(1)
            name = _clean(_TAG.sub("", m.group(2)))
            if not name or "sony" not in name.lower():
                continue
            start = m.end()
            end = hits[i+1].start() if i+1 < len(hits) else min(len(cand), start + 4000)
            block = cand[start:end]
            price = _icam_price_from_card(block)
            in_stock = "out of stock" not in block.lower() and "outofstock" not in block.lower()
            rows.append(dict(store="icam", name=name,
                type=classify(name, "Sony Lens"), price=price, currency="EGP",
                in_stock=in_stock, url=link, raw_cat="Sony Lens"))
        best = rows
    return best

def fetch_icam_lenses_html():
    """Scrape the Sony-Lens category pages via ZenRows (js_render off = raw server
    HTML). Robust to ZenRows' inconsistent escaping; paginates and dedupes by URL."""
    import sys
    out, seen = [], set()
    page = 1
    while page <= 10:
        url = ICAM_LENS_URL if page == 1 else f"{ICAM_LENS_URL}page/{page}/"
        txt = None
        try:
            txt = _zen_text(url, js=False, premium=True)
            if not txt or "wd-entities-title" not in txt:
                alt = _zen_text(url, js=True, premium=True)
                if alt and "wd-entities-title" in alt:
                    txt = alt
        except Exception as e:
            print(f"[icam] lens HTML fetch failed p{page}: {e}", file=sys.stderr)
            break
        if not txt:
            break
        rows = _icam_parse_page(txt)
        new_on_page = 0
        for r in rows:
            if r["url"] in seen:
                continue
            seen.add(r["url"])
            new_on_page += 1
            out.append(r)
        if new_on_page == 0:
            if page == 1:
                print(f"[icam] lens HTML p1: parsed 0 new "
                      f"(len={len(txt)}, has_title={'wd-entities-title' in txt})",
                      file=sys.stderr)
            break
        page += 1
    print(f"[icam] sony lenses via HTML: {len(out)}", file=sys.stderr)
    return out

def fetch_icam(zenrows_key=None):
    """iCam (Cloudflare). Cameras+lenses via the API search (search='sony'); the rendered
    Woodmart Sony-Lens category HTML is a fallback that confirms/backfills Sony lenses."""
    global ZENROWS_KEY
    if zenrows_key: ZENROWS_KEY = zenrows_key
    if not ZENROWS_KEY: return []
    import sys
    out, seen = [], set()
    def _emit(p, sony_only=False):
        if not isinstance(p, dict): return
        name = _clean(p.get("name"))
        if sony_only and "sony" not in name.lower():
            return
        pid = p.get("id")
        if pid in seen: return
        seen.add(pid)
        cats = ", ".join(c.get("name","") for c in p.get("categories",[]))
        price = p.get("prices",{}).get("price")
        try: price = float(price) if price not in (None,"") else None
        except: price = None
        if price == 0: price = None
        out.append(dict(store="icam", name=name,
            type=classify(name, cats), price=price, currency="EGP",
            in_stock=p.get("is_in_stock"), url=p.get("permalink"), raw_cat=cats))
    # --- pass 1: Sony cameras + lenses via search ---
    page = 1
    while True:
        try:
            items = fetch_json("https://icamstore.net/wp-json/wc/store/v1/products",
                               {"per_page":100, "page":page, "search":"sony"}, protected=True)
        except Exception as e:
            print(f"[icam] search fetch failed p{page}: {e}", file=sys.stderr)
            break
        if not isinstance(items, list) or not items:
            break
        for p in items:
            _emit(p, sony_only=True)
        if len(items) < 100: break
        page += 1
        if page > 15: break
    after_search = len(out)
    print(f"[icam] sony products via search: {after_search}", file=sys.stderr)
    # --- pass 2: Sony lenses via rendered Woodmart category HTML (fallback/backfill) ---
    try:
        lens_rows = fetch_icam_lenses_html()
    except Exception as e:
        print(f"[icam] lens HTML pass failed: {e}", file=sys.stderr)
        lens_rows = []
    by_url = {r["url"]: r for r in out}
    added = promoted = 0
    for lr in lens_rows:
        if lr.get("type") != "Lens":        # skip anything the brand/foreign filters rejected
            continue
        ex = by_url.get(lr["url"])
        if ex is None:
            out.append(lr)
            by_url[lr["url"]] = lr
            added += 1
        else:
            if ex.get("type") != "Lens":
                ex["type"] = "Lens"
                promoted += 1
            if ex.get("price") is None and lr.get("price") is not None:
                ex["price"] = lr["price"]
    print(f"[icam] total products: {len(out)} "
          f"(+{added} new lenses, {promoted} promoted to Lens)", file=sys.stderr)
    return out

ALL_FETCHERS = {
    "dmt": fetch_dmt, "shams": fetch_shams, "cameratk": fetch_cameratk,
    "elfakharany": fetch_elfakharany, "kareem": fetch_kareem,
}
