# Working notes

Back to [CLAUDE.md](../CLAUDE.md). How to change the app safely, and the traps already hit.

## Test
Run in a throwaway container with its own empty database (the live one is not touched, no network needed):
```bash
docker compose run --rm --no-deps -T -e DATA_DIR=/tmp/t app sh -c 'mkdir -p /tmp/t && python /app/app.py test'
```
Expect `self-test ok` as the last line. The two "dropped model rule" lines above it are part of the test.
`self_test()` covers ranking, input checks, quote checks, feeds, the LLM answer checks, `upgrade()` on an old
schema and opencard-db conversion. `access_test()` starts a real server on a temp database and checks who may
do what; `call(user, path, **form)` is a GET without form fields and a POST with them.
New logic gets one assert there.

The JS copies of the ranking (`RANK_JS`, branch `offline-b`) are checked against `rank()`, `store_match()` and
`results()` only where `node` exists; the image has none, so the test prints "JS checks skipped". To run them, lend the
container the host's node (checked with node v24):
```bash
docker run --rm -v /usr/bin/node:/usr/bin/node:ro -v /lib/x86_64-linux-gnu/libstdc++.so.6:/usr/lib/x86_64-linux-gnu/libstdc++.so.6:ro \
  -v "$PWD/app:/app:ro" -e DATA_DIR=/tmp/t card-picker:barcode-b sh -c 'mkdir -p /tmp/t && python -W error::SyntaxWarning /app/app.py test'
```
Run it after any change to `rank()`, `store_match()`, `results()`, `live_offers()` or `RANK_JS`.

## Back up, restart, check
`data/` is root-owned, so go through the container:
```bash
docker compose exec -T app python -c "import sqlite3; sqlite3.connect('/data/cards.db').backup(sqlite3.connect('/data/cards.db.bak-YYYY-MM-DD'))"
docker compose restart app
docker compose exec -T app python -c "import sqlite3; c = sqlite3.connect('/data/cards.db'); print(c.execute('pragma integrity_check').fetchone(), [c.execute(f'select count(*) from {t}').fetchone()[0] for t in ('cards','rules','card_history','push_subs','store_cats')])"
docker compose logs --since 2m app
```
Compare the counts with [data.md](data.md#live-state-on-2026-11-13). About 10 seconds after a start the daily
jobs run once (they may push a reminder).

To ask the live app for a page without a browser:
`docker compose exec -T app python -c "import urllib.request as u; print(u.urlopen(u.Request('http://127.0.0.1:8000/cards', headers={'X-Forwarded-User': 'Alex'})).status)"`

## Editing app.py
- The file is large. Read a function by line range, not the whole file.
- Small exact replacements are safest: a script that asserts each old string occurs once, then writes the file.

## Traps
- `PAGE` is filled with `.format`; `cards_page` builds f-strings. Literal `{` `}` in CSS or JS there must be doubled.
- A `<form>` inside a `<p>` is split by the browser. Use a `<div>`.
- Pico colours every `p`. Text on a card face needs the `.face` override in `CSS`.
- Pico's `input + small` overlaps the input. Use a `span`.
- Every button looks primary in classless Pico. Secondary ones get `class="quiet"`.
- Layout was checked at 320px wide; re-check there after a markup change.
- Groq rejects urllib's default User-Agent (Cloudflare error 1010); the LLM call sends `card-picker/1.0`.
- A GET on `/?q=<category>&at=<store>` writes `store_cats`. It is a remembered guess with a "Forget this pick" button.
- Saving a name you already have updates that card.

## Open items
- `facts` is not in the JSON export or the paste format.
- The opencard-db panel was checked by request, not looked at in a browser. The type-then-pick box (`<datalist>`,
  2026-11-13) is not yet tried on a phone.
- Not built on purpose: card images, points balances. (Offers from blog posts: built 2026-11-13 as Read here → select →
  Fill offer from this, one LLM call, the person picks and saves.) Read here not yet tried on a phone: on some phones
  tapping the button clears the selection, so the JS keeps the last selection made inside the post.
