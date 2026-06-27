# Sony Price & Availability Comparison

Scrapes Sony cameras + lenses from 6 Egyptian stores, matches the same model
across stores, and writes a comparison to Google Sheets daily at 10:00 Cairo.

## Sources
| Store | Method | Key? |
|-------|--------|------|
| DMT (dmt-stores) | Shopify products.json | no |
| Shams | WooCommerce Store API (cat 116/167) | no |
| CameraTK | WooCommerce Store API (cat 43/49) | no |
| Elfakharany | WooCommerce Store API (brand 241) | no |
| Kareem | Eldokan SSR embedded JSON (brand 8697) | no |
| iCam | WooCommerce via ZenRows (Cloudflare) | ZENROWS_KEY |

## Output tabs (Google Sheet: Sony Egypt Comparison)
- **Cameras** / **Lenses** — one row per model; each store's price, stock, link;
  then **Lowest Price**, **Lowest Price Store**, **Lowest Price Link**, # Stores.
  Every Sony camera/lens from every store is included (unmatched models appear as
  their own row). Accessories are excluded.

## Secrets (GitHub → Settings → Secrets → Actions)
- `SHEET_ID` — target Google Sheet id
- `GOOGLE_CREDS_JSON` — service-account JSON (share the sheet with its email)
- `ZENROWS_KEY` — for iCam only

## Run locally
    pip install -r requirements.txt
    export SHEET_ID=... GOOGLE_CREDS=service_account.json ZENROWS_KEY=...
    python main.py          # no SHEET_ID -> writes preview_*.csv instead
