"""Canonical key extraction so the same Sony product matches across stores."""
import re

ROMAN = {"I":"1","II":"2","III":"3","IV":"4","V":"5","VI":"6","VII":"7"}
def _roman_fix(t): return ROMAN.get(t.upper(), t)

def _norm(name):
    n = (name or "").upper()
    n = n.replace("\u0391","A").replace("\u03b1","A")          # greek alpha (both cases) -> A
    n = n.replace("\u2013","-").replace("\u2014","-").replace("\u2212","-")  # en/em/minus dash -> hyphen
    n = re.sub(r"\bALPHA\s+(\d)", r"A\1", n)        # ALPHA 7R -> A7R
    n = re.sub(r"\bA7\s*C\s*R\b", "A7CR", n)        # a7C R / a7 C R -> A7CR (distinct body)
    n = re.sub(r"\bMARK\s+", "", n)                  # MARK II -> II
    n = re.sub(r"\bM2\b", "II", n)
    n = re.sub(r"\bLL\b", "II", n)                   # lowercase 'll' (Mark ll / oss ll) -> II
    n = re.sub(r"(\d{1,3})\s+(\d{1,3})\s?MM", r"\1-\2MM", n)   # 16 35MM -> 16-35MM
    n = re.sub(r"\bF\s*[-/]?\s*(\d)", r"F\1", n)     # f / 2.8 | f-2.8 | f/1.8 -> F2.8
    n = re.sub(r"(\d)\s*(GM|OSS|ZA)\b", r"\1 \2", n) # split line glued to aperture: 2.8GM -> 2.8 GM
    n = re.sub(r"\bG\s+M\b", "GM", n)                # G M -> GM
    return n

# Colour token for splitting variants into their own rows. Read from the product
# NAME first, then fall back to the link SLUG (a store may omit colour from the name
# but keep it in the URL, e.g. .../sony-a7c-ii-mirrorless-camera-black). Used by
# main.split_by_color, which only acts when a model appears in 2+ colours.
COLOR = re.compile(r"\b(BLACK|SILVER|WHITE|GRAPHITE|GRAY|GREY)\b")
COLOR_SLUG = re.compile(r"(BLACK|SILVER|WHITE|GRAPHITE|GRAY|GREY)")   # slugs have no word boundaries
def _color(name, url=""):
    m = COLOR.search((name or "").upper())
    if not m and url:
        m = COLOR_SLUG.search((url or "").upper())
    if not m:
        return ""
    c = m.group(1)
    return "GRAY" if c in ("GRAY", "GREY") else c   # normalise grey/gray spelling

def camera_key(name):
    n = _norm(name)
    # ZV series (allow space/hyphen; capture version II / F)
    m = re.search(r"ZV[-\s]?E?(\d+)", n)
    if m:
        prefix = "ZVE" if re.search(r"ZV[-\s]?E", n) else "ZV"
        tail = n[m.end():m.end()+10]
        if re.search(r"\b(II|2)\b", tail) or tail.strip().startswith("II"): ver = "II"
        elif re.match(r"\s*F\b", tail): ver = "F"
        else: ver = ""
        return prefix + m.group(1) + ver
    # FX cinema (FX3 / FX3A / "FX3 A" -> FX3)
    m = re.search(r"\bFX(\d+)\s?A?\b", n)
    if m: return "FX" + m.group(1)
    # a6x00
    m = re.search(r"\bA6(\d00)\b", n)
    if m: return "A6" + m.group(1)
    # a9 / a1
    m = re.search(r"\bA9\s?(VII|VI|IV|III|II|V|I)?\b", n)
    if m: return "A9" + (_roman_fix(m.group(1)) if m.group(1) else "")
    if re.search(r"\bA1\b", n): return "A1"
    # a7 family + suffix (CR first so a7CR != a7C) + version (longest roman first; tolerate trailing A as in IVA)
    m = re.search(r"\bA7\s?(CR|R|S|C)?\s?(VII|VI|IV|III|II|V|I)?A?\b", n)
    if m and (m.group(1) or m.group(2)):
        base = "A7" + (m.group(1) or "") + (_roman_fix(m.group(2)) if m.group(2) else "")
        kit = "KIT" if re.search(r"\bKIT\b|28-70|16-50|18-135|18-50", n) and "BODY" not in n else ""
        return base + (("-"+kit) if kit else "")
    return None

def lens_key(name):
    n = _norm(name)
    fm = re.search(r"(\d{1,3}(?:-\d{1,3})?)\s?MM?\b", n)   # tolerate single 'm' typo
    if not fm:
        fm = re.search(r"(\d{1,3}-\d{1,3})\s*F\d", n)      # '50-150 F2' (mm omitted)
    if not fm: return None
    focal = fm.group(1)
    am = re.search(r"F(\d{1,2}(?:\.\d)?(?:-\d{1,2}(?:\.\d)?)?)", n)
    ap = ("F"+am.group(1)) if am else ""
    line = ""
    if re.search(r"\bGM\b", n): line += "GM"          # plain 'G' intentionally NOT keyed:
                                                       # stores list it inconsistently (G OSS vs OSS).
    if re.search(r"\bOSS\b", n): line += "OSS"         # OSS kept: it's the only thing separating
                                                       # APS-C 'E 35 1.8 OSS' from FF 'FE 35 1.8'.
    if re.search(r"\bZA\b", n) or "ZEISS" in n: line += "ZA"
    if re.search(r"\bMACRO\b", n): line += "MACRO"
    vm = re.search(r"\b(II|III|IV|V)\b", n)
    ver = vm.group(1) if vm else ""
    return f"{focal}{ap}{line}{ver}".replace(" ","")

# Source-side mislabels: a store's product name and its link disagree (the name is
# wrong/ambiguous, the slug is right). Map (store, url-substring) -> corrected name
# used purely for keying, so the row lands in the right group. Extend as needed.
OVERRIDES = [
    ("shams", "sony-fe-20mm-f-1-8-g", "Sony FE 20mm f/1.8 G Lens"),     # was grouped under Viltrox S-20mm
    ("shams", "zv-1-ii",              "Sony ZV-1 II Digital Camera"),   # was grouped under ZV-1
]
def _override_name(row):
    u = (row.get("url") or "").lower(); s = row.get("store","")
    for store, sub, name in OVERRIDES:
        if s == store and sub in u:
            return name
    return None

def canonical(row):
    nm = _override_name(row) or row["name"]
    if row["type"] == "Camera": return camera_key(nm)
    if row["type"] == "Lens":   return lens_key(nm)
    return None
