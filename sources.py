# ---------------------------------------------------------------- iCam (Cloudflare -> ZenRows)
def _icam_category_id(slug):
    """Resolve a WooCommerce category slug -> numeric id via the Store API.
    Returns None if not found (caller then falls back to search-only)."""
    import sys
    try:
        cats = fetch_json("https://icamstore.net/wp-json/wc/store/v1/products/categories",
                          {"per_page": 100}, protected=True)
    except Exception as e:
        print(f"[icam] category lookup failed: {e}", file=sys.stderr)
        return None
    if not isinstance(cats, list):
        return None
    for c in cats:
        if isinstance(c, dict) and c.get("slug") == slug:
            return c.get("id")
    return None

def fetch_icam(zenrows_key=None):
    """iCam (Cloudflare). Cameras come via the API search (search='sony'); the search
    index misses most lenses, so we ALSO pull the parent 'lenses' category (id 130,
    all brands) and keep only the Sony-named ones."""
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

    # --- pass 2: parent 'lenses' category (all brands), keep Sony-named only ---
    cat_id = _icam_category_id("lenses")
    if cat_id:
        page = 1
        while True:
            try:
                items = fetch_json("https://icamstore.net/wp-json/wc/store/v1/products",
                                   {"per_page":100, "page":page, "category":cat_id}, protected=True)
            except Exception as e:
                print(f"[icam] lens-cat fetch failed p{page}: {e}", file=sys.stderr)
                break
            if not isinstance(items, list) or not items:
                break
            for p in items:
                _emit(p, sony_only=True)
            if len(items) < 100: break
            page += 1
            if page > 10: break
        print(f"[icam] sony lenses via category {cat_id}: {len(out)-after_search}", file=sys.stderr)
    else:
        print("[icam] 'lenses' category id not found; lenses may be missing", file=sys.stderr)

    print(f"[icam] total products: {len(out)}", file=sys.stderr)
    return out
