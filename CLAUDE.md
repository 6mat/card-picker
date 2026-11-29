# card-picker: start here

Which credit card to use where. One Python file, SQLite, behind a login. Read this page, then only the linked
file you need. What each feature does for the person using it is in [README.md](README.md).

## Rules
- Never delete or reset `data/cards.db`. A new column goes in `SCHEMA` **and** `ADDED`; `upgrade()` adds it in place.
  Back up before any restart that changes the schema ([how](docs/working-notes.md#back-up-restart-check)).
- Don't print values from `.env` or `auth.env` (names only).
- `app/` is mounted read-only into the container by `compose.override.yml` (laptop only, git-ignored; it also builds
  the image here). An edit goes live on `docker compose restart app`. Others run the released image (below).
  Run the self-test first ([how](docs/working-notes.md#test)).
- Git repo since 2026-11-14. One commit per change; work in progress is in `plan.md` (local only, not in git). **Live runs branch `main`** (one-commit fresh start 2026-11-18, the only branch on GitHub; older branches old-main, barcode-b, offline-b, offline-b-barcode-b are local only and must never be pushed; needs `docker compose build app` after a Dockerfile change).
- The cards in the database are test cards, not a real wallet.

## Release
Push a tag `vX.Y.Z`: `.github/workflows/release.yml` runs the self-test in the image, then publishes
`ghcr.io/6mat/card-picker:vX.Y.Z` and `:latest` (amd64 + arm64). `.dockerignore` lets only `app/` in.

## Files
| Path | What |
| --- | --- |
| `app/app.py` | The whole app: 4,006 lines (pages, CSS, JS, SQL, jobs, self-test) |
| `app/pico.css` | Pico CSS v2.1.1, served locally |
| `app/barcode-detector.js`, `app/zxing_reader.wasm` | Barcode scanning (drawing: `zxing-cpp` on the server, branch `barcode-b`), served locally (`STATIC`); versions, licences, sha256 in [integrations](docs/integrations.md#local-no-network) |
| `compose.yml` | `app` (released image, no port) + `auth` (oauth2-proxy, port 8796) |
| `compose.override.yml` | Laptop only, not in git: build here, mount `app/` |
| `Dockerfile` | `python:3.12-slim` + `pywebpush==2.5.0` + `zxing-cpp==3.1.1` (barcode-b); copies `app/` in |
| `traefik-cards.yml` | Blocks to paste into the server's Traefik config |
| `.env`, `auth.env` | LLM settings; oauth2-proxy secrets |
| `data/` | `cards.db`, dated backups, `vapid_private.pem` (all root-owned) |

## Request path
phone → reverse proxy (TLS, IP allow-list) → `:8796` oauth2-proxy (Authentik login)
→ `app:8000`. The app trusts the login name in the proxy's headers because nothing else can reach it.

## app.py in order
Line numbers as of 2026-11-13; they drift. Find a function with `grep -n 'def name' app/app.py`.

| Lines | Section | Details |
| --- | --- | --- |
| 1–95 | Imports, settings, category and bank tables | [code-map](docs/code-map.md#constants) |
| 96–166 | Tables, `upgrade()`, `db()`, who sees which card | [data](docs/data.md) |
| 169–226 | Checking form input, category list | [code-map](docs/code-map.md#input-and-ranking) |
| 229–310 | Store → category (map, Wikidata), `rank()` | [code-map](docs/code-map.md#input-and-ranking) |
| 312–375 | Blog feeds and search | [integrations](docs/integrations.md) |
| 377–482 | LLM calls, safe page fetch, quote check | [code-map](docs/code-map.md#reading-and-checking-pages) |
| 483–660 | Card JSON format, import, paste, opencard-db | [code-map](docs/code-map.md#reading-and-checking-pages) |
| 661–786 | History, export, re-check a card, "Needs a look" | [code-map](docs/code-map.md#history-and-checks) |
| 787–989 | Quarterly proposals, nearby places, push, daily jobs | [code-map](docs/code-map.md#jobs-and-push) |
| 990–1176 | Page shell: manifest, icon, `CSS`, `PAGE_JS`, tabs, service worker | [code-map](docs/code-map.md#pages) |
| 1177–1602 | The three screens and their parts | [code-map](docs/code-map.md#pages) |
| 1603–1915 | `Handler`: every route | [code-map](docs/code-map.md#routes) |
| 1916–2165 | `self_test()`, `access_test()` | [working-notes](docs/working-notes.md#test) |
| 2168–2176 | Start: upgrade, icons, push key, daily thread, server | |

## More
- [docs/code-map.md](docs/code-map.md): functions by job, routes.
- [docs/data.md](docs/data.md): tables, columns, the rules the numbers follow.
- [docs/integrations.md](docs/integrations.md): every outside service, what is sent, what happens when it fails.
- [docs/working-notes.md](docs/working-notes.md): test, back up, restart, traps, open items.
