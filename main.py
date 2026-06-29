"""
Build the wide 'same product across every store' comparison and (optionally)
write it to a Google Sheet. Runs all sources, matches, and produces:
  - Cameras  tab : matched cameras, one row per model, price+stock+link per store
  - Lenses   tab : matched lenses
  - All Products tab : raw per-store rows (audit/QA)
"""
import os, sys, datetime, collections
import sources, match

STORES = ["icam", "kareem", "elfakharany", "shams", "cameratk", "dmt"]
STORE_LABEL = {
    "icam":"iCam","kareem":"Kareem","elfakharany":"Elfakharany",
    "shams":"Shams","cameratk":"CameraTK","dmt":"DMT",
}

import re as _re
def _is_junk(name):
    n = (name or "").strip()
    return len(n) < 4 or not _re.search(r"[A-Za-z]", n)

def _fallback_key(r):
    # normalize the name so identical products still merge; guarantees inclusion
    base = _re.sub(r"[^a-z0-9]+", "", r["name"].lower())
    return "~" + r["type"][0].lower() + ":" + base

def collect():
    import time, collections as _c
    rows = []
    fetchers = dict(sources.ALL_FETCHERS)
    zk = os.environ.get("ZENROWS_KEY")
    if zk:
        fetchers["icam"] = lambda: sources.fetch_icam(zk)
    for name, fn in fetchers.items():
        got = None
        for attempt in range(1, 3):                 # 2 tries per store (ZenRows fallback is inside)
            try:
                got = fn()
                break
            except Exception as e:
                print(f"[warn] {name} attempt {attempt}/2 failed: {e}", file=sys.stderr)
                time.sleep(3)
        if got:
            rows += got
        else:
            print(f"[error] {name} returned no data after retries", file=sys.stderr)
    rows = [r for r in rows if not _is_junk(r["name"])]
    # drop used-gear listings (e.g. Elfakharany /shop/used/) — not comparable to new prices
    rows = [r for r in rows
            if "/used/" not in (r.get("url") or "").lower()
            and not _re.search(r"\bused\b", r["name"], _re.I)]
    for r in rows:
        r["key"] = match.canonical(r) or _fallback_key(r)
    stores_ok = {s for s in _c.Counter(r["store"] for r in rows)}
    print(f"stores with data: {sorted(stores_ok)} ({len(stores_ok)})")
    return rows, stores_ok

def split_by_color(rows):
    """Split a camera model into per-colour rows ONLY when 2+ real colours appear.
    Colour is read from the name, then the link slug (rule b: uncoloured folds to
    the model's dominant colour). Single-colour models are left untouched so
    inconsistent naming can't fragment them. Mutates rows in place; lenses untouched."""
    groups = {}
    for r in rows:
        if r["type"] == "Camera" and r.get("key"):
            groups.setdefault(r["key"], []).append(r)
    for base, grp in groups.items():
        explicit = [c for c in (match._color(r["name"], r.get("url","")) for r in grp) if c]
        if len(set(explicit)) >= 2:
            dom = collections.Counter(explicit).most_common(1)[0][0]
            for r in grp:
                r["key"] = base + "+" + (match._color(r["name"], r.get("url","")) or dom)
    return rows

def pick_best_per_store(group):
    """If a store lists the same model twice, keep the in-stock / cheapest one."""
    best = {}
    for r in group:
        s = r["store"]
        cur = best.get(s)
        if cur is None:
            best[s] = r; continue
        # prefer in_stock, then lower price
        cand_rank = (0 if r["in_stock"] else 1, r["price"] if r["price"] else 9e12)
        cur_rank  = (0 if cur["in_stock"] else 1, cur["price"] if cur["price"] else 9e12)
        if cand_rank < cur_rank: best[s] = r
    return best

def build_wide(rows, ptype):
    items = [r for r in rows if r["type"] == ptype and r["key"]]
    groups = collections.defaultdict(list)
    for r in items:
        groups[r["key"]].append(r)

    header = ["Model"]
    for s in STORES:
        header += [f"{STORE_LABEL[s]} Price", f"{STORE_LABEL[s]} Stock", f"{STORE_LABEL[s]} Link"]
    header += ["Lowest Price", "Lowest Price Store", "Lowest Price Link", "# Stores"]

    table = []
    for key, grp in groups.items():
        best = pick_best_per_store(grp)
        disp = sorted((r["name"] for r in grp), key=len)[len(grp)//2]
        row = [disp]
        # collect (store -> row) candidates for lowest-price calc
        priced = {s: r for s, r in best.items() if r["price"] is not None}
        for s in STORES:
            r = best.get(s)
            if r:
                row += [r["price"] if r["price"] is not None else "",
                        "In stock" if r["in_stock"] else "Out of stock",
                        r["url"]]
            else:
                row += ["", "", ""]
        # lowest price: prefer in-stock, else any priced
        instock = {s: r for s, r in priced.items() if r["in_stock"]}
        pool = instock or priced
        if pool:
            ls = min(pool, key=lambda s: pool[s]["price"])
            lr = pool[ls]
            row += [lr["price"], STORE_LABEL[ls], lr["url"], len(best)]
        else:
            row += ["", "", "", len(best)]
        table.append(row)

    # most-compared first, then by model name
    table.sort(key=lambda r: (-r[-1], str(r[0]).lower()))
    return header, table

def build_raw(rows):
    header = ["Store", "Type", "Name", "Price (EGP)", "Stock", "URL", "Source Category"]
    table = []
    keep = [r for r in rows if r["type"] in ("Camera", "Lens")]
    for r in sorted(keep, key=lambda x: (x["type"], x["store"], x["name"])):
        table.append([STORE_LABEL.get(r["store"], r["store"]), r["type"], r["name"],
                      r["price"] if r["price"] is not None else "",
                      "In stock" if r["in_stock"] else "Out of stock",
                      r["url"], r.get("raw_cat","")])
    return header, table

# ---------------------------------------------------------------- Google Sheets
def write_sheet(tabs, sheet_id, creds_path):
    import gspread
    from google.oauth2.service_account import Credentials
    scopes = ["https://www.googleapis.com/auth/spreadsheets"]
    creds = Credentials.from_service_account_file(creds_path, scopes=scopes)
    gc = gspread.authorize(creds)
    sh = gc.open_by_key(sheet_id)
    for title, (header, table) in tabs.items():
        try:
            ws = sh.worksheet(title)
            ws.clear()
        except gspread.WorksheetNotFound:
            ws = sh.add_worksheet(title=title, rows=max(len(table)+10, 50),
                                  cols=len(header)+2)
        ws.update(range_name="A1", values=[header] + table, value_input_option="RAW")
        ws.freeze(rows=1)
    print(f"Sheet updated: https://docs.google.com/spreadsheets/d/{sheet_id}")

def main():
    # DST-safe gate: GitHub cron is UTC and ignores DST. We trigger at 07:00 and
    # 08:00 UTC and only proceed when it is actually 10:00 in Cairo (unless forced).
    if os.environ.get("ENFORCE_CAIRO_10AM") == "1":
        try:
            from zoneinfo import ZoneInfo
            hr = datetime.datetime.now(ZoneInfo("Africa/Cairo")).hour
            if hr != 10:
                print(f"[skip] Cairo local hour is {hr}, not 10. Exiting."); return
        except Exception as e:
            print(f"[warn] tz check failed ({e}); proceeding.")
    rows, stores_ok = collect()
    MIN_STORES = 4   # iCam + the 5 open stores = 6; refuse to publish a gutted run
    if len(stores_ok) < MIN_STORES:
        print(f"[abort] only {len(stores_ok)} stores returned data (< {MIN_STORES}). "
              f"Keeping the existing sheet untouched.", file=sys.stderr)
        sys.exit(1)
    split_by_color(rows)   # per-colour camera rows (rule b: uncoloured folds to dominant colour)
    cams = build_wide(rows, "Camera")
    lens = build_wide(rows, "Lens")
    print(f"cameras matched models: {len(cams[1])} | lenses: {len(lens[1])}")
    tabs = {"Cameras": cams, "Lenses": lens, "All Products": build_raw(rows)}

    sheet_id = os.environ.get("SHEET_ID", "1rzxuHWnDcTKLMZ2FxpA6IIkcN97HiswVylNtJgD02dE")
    creds    = os.environ.get("GOOGLE_CREDS", "service_account.json")
    if sheet_id and os.path.exists(creds):
        write_sheet(tabs, sheet_id, creds)
    else:
        print("[info] SHEET_ID / creds not set — writing local preview CSVs instead.")
        import csv
        for title, (h, t) in tabs.items():
            with open(f"preview_{title.replace(' ','_')}.csv","w",newline="",encoding="utf-8-sig") as f:
                w=csv.writer(f); w.writerow(h); w.writerows(t)
    return tabs

if __name__ == "__main__":
    main()
