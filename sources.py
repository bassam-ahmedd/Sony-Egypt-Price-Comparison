# ---------------------------------------------------------------- iCam (Cloudflare -> ZenRows)
# Pass 2 parses the rendered storefront HTML for the Sony-Lens category. iCam runs
# the Woodmart theme, so product cards are <div class="wd-product ...">, titles are
# <h3 class="wd-entities-title">, and the wrapper class carries instock/outofstock.
ICAM_LENS_URL = ("https://icamstore.net/product-category/"
                 "lenses-accessories/lenses/sony-lens/")
# split the page into per-product blocks on the Woodmart wrapper
_ICAM_CARD  = re.compile(r'<div class="wd-product\b[^"]*"[^>]*data-id="(\d+)"(.*?)'
                         r'(?=<div class="wd-product\b|<nav class="woocommerce-pagination|</main)', re.S | re.I)
_ICAM_TITLE = re.compile(r'<h3 class="wd-entities-title"[^>]*>\s*<a[^>]*href="(https://icamstore\.net/product/[^"]+)"[^>]*>(.*?)</a>', re.S | re.I)
_ICAM_AMOUNT = re.compile(r'<span class="woocommerce-Price-amount[^"]*"[^>]*>\s*<bdi>(.*?)</bdi>', re.S | re.I)
_ICAM_INS    = re.compile(r'<ins\b[^>]*>(.*?)</ins>', re.S | re.I)
_TAG = re.compile(r'<[^>]+>')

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

def fetch_icam_lenses_html():
    """Scrape the Sony-Lens category pages (Woodmart-rendered HTML) via ZenRows."""
    import sys
    out, seen = [], set()
    page = 1
    while page <= 8:
        url = ICAM_LENS_URL if page == 1 else f"{ICAM_LENS_URL}page/{page}/"
        url += "?per_page=24"
        try:
            txt = fetch_text(url, protected=True)
        except Exception as e:
            print(f"[icam] lens HTML fetch failed p{page}: {e}", file=sys.stderr)
            break
        cards = _ICAM_CARD.findall(txt or "")
        if not cards:
            break
        new_on_page = 0
        for data_id, card in cards:
            mtitle = _ICAM_TITLE.search(card)
            if not mtitle:
                continue
            link = mtitle.group(1)
            name = _clean(_TAG.sub("", mtitle.group(2)))
            if not name or "sony" not in name.lower() or link in seen:
                continue
            seen.add(link)
            new_on_page += 1
            price = _icam_price_from_card(card)
            # Woodmart marks stock on the wrapper class AND a stock <p>; trust outofstock token
            in_stock = ("outofstock" not in card[:400].lower()) and \
                       ("out of stock" not in card.lower())
            out.append(dict(store="icam", name=name,
                type=classify(name, "Sony Lens"), price=price, currency="EGP",
                in_stock=in_stock, url=link, raw_cat="Sony Lens"))
        if new_on_page == 0:
            break
        page += 1
    print(f"[icam] sony lenses via HTML: {len(out)}", file=sys.stderr)
    return out

def fetch_icam(zenrows_key=None):
    """iCam (Cloudflare). Cameras via the API search (search='sony'); lenses via the
    rendered Woodmart Sony-Lens category HTML (the Store API returns 0 for those)."""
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

    # --- pass 1: Sony cameras via search ---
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

    # --- pass 2: Sony lenses via rendered Woodmart category HTML ---
    try:
        lens_rows = fetch_icam_lenses_html()
    except Exception as e:
        print(f"[icam] lens HTML pass failed: {e}", file=sys.stderr)
        lens_rows = []
    have_urls = {r["url"] for r in out}
    for lr in lens_rows:
        if lr["url"] not in have_urls:
            out.append(lr)

    print(f"[icam] total products: {len(out)}", file=sys.stderr)
    return out
