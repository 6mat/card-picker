# Code map of app/app.py

Back to [CLAUDE.md](../CLAUDE.md). Every function has a docstring; this page says which one to open.

## Constants
| Name | Holds |
| --- | --- |
| `CATEGORIES`, `ALIASES` | The category list, and variants fixed on save (`supermarkets` → `groceries`) |
| `PLACE_CATEGORY`, `WIKIDATA_CATEGORY` | Map place type / Wikidata type → category |
| `SOURCES` | The five blogs searched |
| `BONUS_POST` | Post titles about getting a card (sign-up bonus, referral, card review), hidden in a card's news |
| `OFFER_TAGS` | Doctor of Credit's Amex Offers and Chase Offers tag feeds, and which banks they belong to |
| `PORTAL_TAGS`, `PORTAL_RATES` | Doctor of Credit's shopping-portal tags (Offers screen); Cashback Monitor search link (a store's answer); Settings switch `portals` |
| `FACES`, `CATEGORY_ICON`, `CATEGORY_HINTS` | Card colours per bank, emoji per category, extra words a chip is found by |
| `ISSUERS` | Bank names stripped from a card name before searching blogs |
| `CARD_TEMPLATE`, `CARD_EXAMPLE` | The one card JSON format (import, paste, export) |
| `OPENCARDS` | Address of opencard-db's export |
| `DEFAULTS`, `REMINDERS` | Settings keys and their defaults; reminder kinds |
| `PUSH_CONTACT` | Contact sent to push services (`https://` + `CARDS_HOST`) |
| `VISIBLE` | SQL fragment: cards I own or that are shared with me (needs `:me`, alias `c`) |
| `STORE_VISIBLE` | The same for stores (alias `s`) |

## Input and ranking
- `number`, `iso`, `canon`, `parse_rule_rows`, `kept_ok`: validate what a form sends. Errors are `ValueError` with words for the user.
- `all_categories(con, me)`: master list plus categories on cards `me` can see.
- `store_match(con, me, typed)`: saved stores I see for what was typed: same name, else one name inside the other
  (3+ letters typed); one per name ignoring case. `store_users(con, sid)`: owner + people it's shared with.
- `store_category` → saved pick, else `guess_category` (Photon/OpenStreetMap), else `wikidata_category`.
- `rank(cards, rules, category, today, amount=None, offers=(), noted=None)`: the answer, rows `(value, name, rate, matched, note,
  card_id, credit, offer, skipped)`. `noted` {card_id: rate} (F4): a card whose best rate equals its note's rate counts at base, `skipped` = that rate. % back = rate × point value × 100; best active rule for the exact category, else the base
  rate. With `amount` (F2): value = $ back = amount × rate × point value + the card's best offer `(card_id, spend, back,
  back_pct, cap, …)` with `back` set and `amount ≥ spend` ($ back, or % up to `cap`). `usd(v)` prints $60 / $59.99.

## Reading and checking pages
- `public_https` + `_CheckedRedirect` + `page_text`: fetch a public https page as text (first 20,000 characters).
  LAN and non-https addresses are refused, on every redirect too.
- `evidence(quote, rate, text)`: ✓ only when the quote is on the page word for word and names the rate. No AI.
- `llm_json(prompt)`: one chat call, JSON back; tries each model in `LLM_MODEL` in turn.
- `card_prefill(answer, url, text, source)`: validates any card JSON and builds the form prefill. Everything
  that fills the card form goes through it.
- `import_card(url, cats)`: page → LLM → `card_prefill`. `paste_card(raw, source)`: pasted JSON → same.
- `open_labels()`: "Card name · Bank" → entry, for the type-then-pick box. `open_matches(typed, hits)`: the "Which card?" page for typed words. `open_diffs(prefill, card, cats)`: where
  opencard-db's rates differ from the page's, as one line added to the form's note (known categories only).
- `opencards()` / `open_card(c, cats)`: opencard-db list (cached a day) and one entry turned into card JSON
  plus the fee and welcome-offer note. Categories are word-matched (marked `shortcut:`).

Prefill dict keys: `name, base, pv, rules, tag, base_check, rotating, source, source_url, checked,
checked_url, heading`, optional `id, news, facts, error`. A rule is `(cat, rate, starts, ends, notes, (quote, ok))`.

## History and checks
- `card_state`, `card_changes`, `log_change`: what changed, written to `card_history`. `card_changes` pairs an undated
  rule removed and added in the same category into one "groceries 6x → 3x (old rate ended <date>)" line.
- `card_json(con, cid)`: export (no `facts`).
- `verify_card(cid)`: re-fetch the page, re-check each saved quote. `check_cards`: several cards, four at a time.
- `reread(con, cid, prefill)`: makes a fresh AI read safe to save over an existing card (keeps name, point
  value, tag, rotating, news words, facts).
- `needs_look`, `card_status`: the "Needs a look" list and the ✓/⚠ badge. `stale(checked, looked, today)`: the
  "rates not checked …" line (prefix `STALE`) when both dates are empty or over 90 days old; `cards_page` adds **Still right** to it.

## Jobs and push
- `check_roundup` + `check_proposals` + `ask_llm`: newest quarterly post → proposals for cards marked rotating.
- `daily_loop` (thread): at start and every hour: `check_roundup` once a day, then for the logins `due_users` returns
  (their Settings hour has come, not yet run today) `daily_reminders`, `recheck_due` (weekly page check per card),
  `news_push`, `stale_push` (one push per owner listing stale cards, key = card ids + dates), `proposals_push`.
  `wanted()` drops kinds a login turned off. One failing job doesn't stop the others.

## Settings
- `prefs`/`set_pref`: a login's Settings (table `settings`, JSON values, `DEFAULTS` for unsaved keys).
- `blog_sources`, `offer_tags`: the blogs and Doctor of Credit tags a login uses; custom blogs go through `feed(checked=True)`
  (public https, redirects checked). `AI.on` (thread-local, set per POST) makes `llm_json` refuse when AI is off.
- `settings_page`, `save_settings` (one form section per POST), `backup` / `restore` (`/settings/backup.json`, `/settings/restore`).
- `push(title, body, url, users)`, `notify_once(key, …)`: Web Push; `notified` makes each message go once.
- `vapid`, `vapid_public`: the push signing key in `data/vapid_private.pem`.
- `nearby(lat, lon)`: named places within about 100 m.

## Pages
- `PAGE` (shell, `.format`-ed), `CSS`, `PAGE_JS` (lazy panels: `details.lazy[data-src]` load once when opened),
  `tabs` (3 tabs; `TAB_PATHS` puts Cards and Stores under Settings), `fold` (one-level section that keeps its open state), `cols` (two columns on a wide screen), `other_cards`, `chip_box`, `BACK`, `face`, `icon`, `SW_JS`, `PUSH_UI`, `MANIFEST`, `icon_png`.
- Which card: `home` → `results` (also sent alone with `?part=1`), `FIND_JS`, `near_list`. F5: `results(..., mine_only)`
  (from cookie `mine=1`, read in `Handler`) ranks only your cards; "Count shared cards" box `#shared` shows when a card is
  shared with you (`FIND_JS` sets the cookie and re-shows the answer); `mine_line(ranked, own_ids, fmt)` = "Your own best" under a shared winner.
- Offline (F3, T1-B on `offline-b`): `SW_JS` serves `/`, `/stores`, `/offers`, `/cards` and `/pico.css`, `/icon-192.png`,
  `/manifest.json` network first (3 s, or a 5xx) with the saved copy in cache `pages` as fallback, plus a
  `<p class="muted offline">` line; only `ok`, unredirected, same-origin answers are saved (the login redirect never is).
  Cache key = path + sorted params; Which card is saved only bare (`/`), and any `/?q=…` offline gets that copy.
  Answers (`?part=1`) pass the worker untouched. `offline_data(con, me)` → GET `/data.json` (`card_rows()` = the cards and
  rules `results()` ranks, `live_offers`, notes, stores, loyalty buttons as `loyalty_button()` HTML, categories with
  `chip_words`, `ALIASES`, `CATEGORY_ICON`, faces). `PAGE_JS` fetches it on every page opened online into
  `localStorage["card-data"]` (+ `at`). `RANK_JS` (in `FIND_JS`): `rank()`, `storeMatch()` and `offlineAnswer(url, d, mine)`,
  JS copies of `rank()`, `store_match()` and `results()` without its buttons; `FIND_JS.fromCopy(url)` uses them when the
  answer fetch fails or is a 5xx and the copy's `me` is `#results[data-me]`, and on load when the worker served a saved
  `/?q=…`. `PAGE_JS` `offline()` disables POST buttons and `#shared` offline (or on a saved copy) and hides `[data-ends]`
  past today (also after each `FIND_JS` swap); Log out first deletes `pages` and `card-data`.
  F2: `results(..., a)` / `home(..., a)`: the `#a` box "About $"; a bad amount says "Type an amount like 60 or 59.99." and
  shows %; with an amount, the hero's why line + **Remove offer** (`/offers/delete` with `next`), $ bars, chips keep `a`.
- Offers: `offers_page`, `live_offers` (the visible, not-ended offers, optionally for one store name: used by the answer,
  Offers and the store page), `offer_items` (list lines with ✕), `post_list`, `lazy_posts`, `card_options(..., first=)`. From a post: `blog_page(url)` (SOURCES hosts only;
  `page_text(..., lines=True)` keeps paragraphs and the `<article>` part), `read_page`, `read_offers(text)` (LLM →
  `[(merchant, deal, ends, (quote, ok))]`), `offer_choices`. `deal_numbers(deal)`: the form's `OFFER_NUMS` pre-filled from
  the deal text (one regex, `DEAL_NUMS`) when `pre` has none; `{}` when it doesn't fit.
- Stores: `stores_page(con, me, sid, pre)` (list + Add a store, or one store: offers, notes, loyalty cards, edit, share, Other actions → Delete).
  Loyalty cards: `BARCODES` (format → label, bwip-js bcid (unused here), zxing-cpp name), `loyalty_number(fmt, raw)` (cleans and checks;
  GS1 check digit for EAN-13/UPC-A/EAN-8), `barcode_svg(fmt, number)` (zxing-cpp SVG rebuilt from its size and bar paths only, with a viewBox; '' = number only for `none` or an error), `loyalty_button()` (button + full-screen
  `<dialog>`; barcode drawn in by the server; `PAGE_JS` opens it, Wake Lock while open), `SCAN_JS` (store page only: barcode-detector + wasm).
  `results()` uses a matched store's name and category, and shows its loyalty cards' buttons in the hero; several matches → "Which store?"; none → "＋ Save … as a store".
  F4 notes: `results()`'s `note_line()` under the winner and each Other-cards row (store answers only); the store page's Notes list.
- Cards: `cards_page` (list, or one card's form when editing or reviewing a prefill), `rule_row`, `check_line`,
  `open_picker`, `source_link`, `RULE_JS`.

## Routes
All in `Handler`. `user()` reads the login name; no name → 401. `do_POST` refuses a form from another site
(Origin ≠ Host) and bodies over 20,000 bytes. A `ValueError` in a POST shows the same form again with the message.

| GET | Does |
| --- | --- |
| `/sw.js`, `/manifest.json`, `/icon-192.png`, `/icon-512.png` | Open without login (also skipped by oauth2-proxy); `/sw.js` = push + offline |
| `/pico.css`, `/barcode-detector.js`, `/zxing_reader.wasm` | Vendored files, one `STATIC` line (path → bytes, type) |
| `/data.json` | offline-b: the login's visible data for answers offline (`offline_data`); `Cache-Control: no-store` |
| `/?q=&at=&a=&part=` | Which card. `q` category or store, `at` the store a chip was tapped for, `a` the amount (F2); cookie `mine=1` = own cards only |
| `/near?lat=&lon=` | Places near me (fragment) |
| `/cards?edit=&saved=` | Cards, or one card's edit screen |
| `/stores?id=&name=&category=` | Stores, one store (`id`), or the add form prefilled |
| `/offers?card=&merchant=&deal=&ends=&spend=&back=&back_pct=&cap=` | Offers, form prefilled (from a post, a store's page, or a card's ＋ Offer) |
| `/posts?q=&tag=&card=&merchant=&part=` | Blog posts for a card, a store or an offer tag |
| `/read?url=&card=&merchant=` | A blog post's text, to select an offer in |
| `/cards/open?part=` | opencard-db type-then-pick box |
| `/cards/json?id=` | Export one card |

| POST | Does |
| --- | --- |
| `/cards` | Save a card (new, or `id` to update) |
| `/cards/import` | Read a page with the LLM (`url`; with `id`, re-read a saved card) |
| `/offers/fill` (`url`, `text`, `card`, `merchant`) | Offers read by the LLM from the selection or the post; with `merchant`, only offers whose store matches it (either contains the other) when any do; each "Use this" opens the filled form |
| `/cards/open` (`card` = "Name · Bank"), `/cards/paste` | Fill the form from opencard-db, pasted JSON |
| `/cards/check` | Check one card (`id`) or all against their pages |
| `/cards/looked` | **Still right** (`id`, owner only): `looked` = today, back to `/cards` |
| `/cards/delete`, `/shares/add`, `/shares/remove` | Owner only; the shares routes take `store_id` instead of `card_id` for a store |
| `/stores` (`id` optional, `name`, `category`), `/stores/delete` (`id`) | Add or update a store (owner; blank category = guess it now); delete (owner) |
| `/offers` (`card_id` blank = store's own deal: your/shared store of that name, else a new store of yours; `ends`, `spend`, `back`, `back_pct`, `cap` optional), `/offers/delete` (`next` starting `/?` = back to that answer) | Add or remove an offer (anyone who sees its card or store) |
| `/notes` (`store`, `card_id`, `rate`, `earned`), `/notes/delete` (`store`, `card_id`); both take `next` (`/?…` or `/stores?id=…`) | Save a coding note (anyone who sees the card; replaces theirs or another's for that store + card) or remove it (card owner or the note's writer) |
| `/proposals` | Apply or dismiss a quarterly proposal |
| `/roundup` | Run the quarterly check now |
| `/stores/forget` | Forget a store's remembered category |
| `/loyalty` (`store_id`, `number`, `format`, `holder`), `/loyalty/delete` (`id`) | Add (checked by `loyalty_number`) or delete a store's loyalty card (store owner only) |
| `/push/subscribe`, `/push/test` | Register this browser; send a test |
