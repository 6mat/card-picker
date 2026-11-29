# card-picker — which credit card to use where

Type a store or category, tap a category chip, or tap **📍 Where am I?**: the best card shows in a big
"Use …" box (drawn like the card) with its % back and any saved offer there, the other cards below as bars. Chips and
searches swap the answer in place (no page reload; Back works). Offers disappear after their end date.

Three tabs, on a bar at the bottom of a phone (top on a wide screen): **Which card** and **Offers** for every day,
**Settings** for setting up (Cards and Stores open from there, with "← Settings" to go back). Long lists are one-level
folds that show what is inside ("Card offers 26 cards"); a fold stays as you left it on that phone (localStorage).
- `/` **Which card** — search, Where am I?, the answer (the best card, offers that apply, loyalty card, "Buying online?
  Shopping portal rates ↗"), then the next 3 cards with the rest folded, and the category chips folded under "Wrong
  category?"; with nothing typed, your best card for every category.
- `/stores` **Stores** (from Settings) — the shops you use: name and category; share one like a card (only the owner edits or deletes it).
  On Which card, part of a saved store's name finds it ("saf" → Safeway; the box prints the store it matched), and a
  store you haven't saved offers "＋ Save … as a store". **Loyalty cards**: on a store's page, ＋ Add loyalty card
  (📷 Scan it with the camera, 🖼 From a screenshot of the store's app or Wallet, or type the number and pick the barcode type; EAN-13/UPC-A/EAN-8 check digits are checked).
  The answer for that store shows **Show loyalty card: <whose>**: a white full-screen barcode with the number under it,
  the screen kept awake where the phone allows (Wake Lock), **Done** to close. Only the store's owner adds or deletes them.
- `/offers` **Offers** — Add an offer, what you saved that ends soon, your other saved offers (folded), and **Out there**:
  Card offers, Store deals and Shopping portal deals, each folded (see below). One form for every offer:
  a card at a store, a store's own deal (Card = "No card"; a store you don't have yet is made for you), or a card at any
  store (Store empty: listed and pushed before it ends, but never counted in an answer, since such deals usually need
  several purchases). **From a link** opens any public page under Read here. Saved offers are split into "Ending within a
  week" and the rest. The end date is optional; an offer
  with none says "no end date", and after 60 days "still on?". A store's page lists its offers. Optional numbers under
  Deal: **Spend at least $**, **You get back** ($ or %), **Up to $**, filled from deal text like "Spend $50, get $10 back"
  for you to check. Each card on Cards has **＋ Offer** (the form with that card picked).
  **About $ (optional)** next to the search box on Which card: with an amount the answer ranks by dollars back, and a card
  offer whose minimum you meet is added ("$1.80 at 3% + $10 Grubhub offer (spend $50+, …)"), so it can win; **Remove
  offer** deletes a used one and goes back to the answer. Below the minimum its line says "needs $50+; you said $40".
  Text-only offers (no numbers) and store's own deals never change the winner. Chips keep the amount.
  **Notes** (a store's answer): under a card on a special rate, **Didn’t get 4x here?** (one tap: that card counts at its
  base rate at this store, and says so) or **It did** (a ✓ line, changes nothing); **Remove note** undoes it (the card's
  owner or the note's writer). A note about a rate the card no longer has is shown but not applied. The store's page lists them.
- `/cards` **Cards** — "Needs a look", your cards with a ✓/⚠ badge, Check all rates, Add a card (find a card in the open card
  database, web page, JSON, type it in), reminders. Editing a card, or checking a filled form, opens that card on its own screen.

**Offline at the till** (branch `offline-b`): every page you open online also saves a copy of your own data on this phone
(your cards and the ones shared with you, their rates, offers, notes, stores and loyalty cards: `/data.json`). With no
connection (or the server down) Which card works the answer out on the phone from that copy, for any saved store, any
category and any amount, with a small "Offline: saved copy from 14 Nov, 10:42." line; Show loyalty card still draws the
barcode; offers that ended since are hidden; saving buttons are off ("Needs a connection"). A store that isn't saved and
wasn't matched before asks "What kind of store is …?" with the category chips (the map and Wikidata need a connection).
The other screens show the copy saved when you last opened them. **Log out** deletes both copies. Offline is reliable only
from the **installed** app (Add to Home Screen): on an iPhone, Safari deletes a website's saved data after 7 days without a
visit; the installed app keeps it.

Look: [Pico CSS](https://picocss.com) v2.1.1 classless (jade), MIT, saved as `app/pico.css` and served by the app
(no outside calls, no build step); follows the phone's light/dark setting. App-specific rules are the small
`CSS` in `app/app.py`; card colours per bank are `FACES` (the self-test checks white text reads on each).
Barcodes are drawn on the server by `zxing-cpp` 3.1.1 (branch `barcode-b`; pinned in the Dockerfile, so `docker compose build`
after switching to it) and put in the page as SVG, so a saved page carries them offline. Scanning (barcode-detector +
zxing-wasm) is saved in `app/` the same way as Pico; versions,
licences and checksums in [docs/integrations.md](docs/integrations.md#local-no-network).

% back = rate × point value × 100. Category match is exact (case-insensitive); otherwise the base rate.

## Login (Authentik via oauth2-proxy) and sharing
`auth` (oauth2-proxy) is the only way in: it holds port 8796 and the app has no port of its own, so
the login can't be skipped from the LAN and the user name it passes on can be trusted. Secrets are in
`auth.env` (mode 600). Open without login: `/manifest.json`, `/icon-*.png`, `/sw.js` (no data).
The app also refuses a form sent from another site (Origin not matching Host) and any form over 20,000 bytes.

Authentik: Applications → Create with provider → **OAuth2/OpenID**, slug `card-picker`, **Confidential**,
redirect URI `https://<CARDS_HOST>/oauth2/callback`, scopes openid/profile/email, signing key `authentik Self-signed Certificate`; bind it
to the people allowed in. Put the client ID/secret in `auth.env`, then `docker compose up -d`.

Each person has their own cards (names unique per person). On your card's edit page, **Share** it with another login name: they see
it (marked "shared by you"), its rates and offers, can add and remove its offers and get its reminders; only you can
edit, delete or share it. History records who did what.
When someone shares a card with you, Which card shows a **Count shared cards** tick box above the answer (ticked by
default). Untick it to rank only your own cards; this phone remembers it (cookie `mine=1`). When a shared card wins, the
answer adds "Not in your wallet? Your own best: <card>, <n>%".

## Categories
On the card form each category is a row: pick it from the dropdown (or **＋ New category…**), type the
rate, and open **dates** only for limited-time rates (a rotating quarter). **＋ Add category** adds a
row, ✕ removes one. Each row has a notes box for conditions (portal-only, caps, activation). Several rows for one category are fine; the best active one counts.

Names come from one list (`CATEGORIES` in `app/app.py`), shared by the map lookup, card import and
quarterly proposals. Common variants are fixed on save (`grocery`, `supermarkets` → `groceries`,
`restaurants` → `dining`; see `ALIASES`).

A store name on the home page gets its category from, in order:
1. **Your earlier pick**: tapping a category chip for a store remembers it (`store_cats`, shared by everyone);
   **Forget this pick** next to the answer removes it.
2. **OpenStreetMap**, when one place type clearly dominates that chain (Safeway → groceries).
3. **Wikidata**, for online-only names (Grubhub, DoorDash → dining; Netflix → streaming; Uber → transit), via the
   type/industry table `WIKIDATA_CATEGORY` in `app/app.py`. Instacart comes out as dining (Wikidata calls it food
   delivery): tap the right chip once. Wikimedia asks programs to name a contact, so requests say
   `card-picker/1.0 (https://<the address you opened the app at>)`, taken from the Host header Traefik routes on.

The answer says where its category came from. Typing in the box also narrows the chips (`rest` → dining).

## Quarterly categories (optional LLM)
Daily, and on **Check for a new quarter now**: finds the newest
"Q# YYYY 5% Quarterly Categories" roundup in DoC's `chase-freedom` tag feed, sends the post text and
the names of cards marked **Rotating categories** (a tick box on the card form) to an OpenAI-compatible chat API, checks the answer (known card, rate 0–100, dates
inside that quarter) and lists it under **New quarter: review**. Nothing changes until you tap Apply.
Each card is sent once per roundup, so a card added later is checked on the next run; a failed call is retried the next day.

Set in `.env` (then `docker compose up -d`). `CARDS_HOST` (the app's host name, e.g. `cards.example.com`) and
`AUTH_HOST` (Authentik's host name) are required; the login and push use them.

```
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_API_KEY=...
LLM_MODEL=openai/gpt-oss-120b
```

OpenRouter, free models only, strongest first (`openrouter/free` picks a random free model, so it's
the last resort). The next one is tried on a rate limit, a missing model, or a reply without usable JSON;
`docker compose logs app` shows which model answered:
```
LLM_BASE_URL=https://openrouter.ai/api/v1
LLM_API_KEY=sk-or-...
LLM_MODEL=nvidia/nemotron-3-ultra-550b-a55b:free,nvidia/nemotron-3.5-super-vl:free,google/gemma-4-31b-it:free,openrouter/free
```
Keep every entry `:free` (or `openrouter/free`): a paid model in the list is billed when it answers.

## Add a card from the open card database
Cards page → **Find a card (US cards)** → type part of the name and pick one of ~390 US cards (shown as
"Card name · Bank"; the box suggests as you type). Typed words without picking a suggestion also work: one match
goes straight on, several show a "Which card?" page to tap one on. The list is
[opencard-db](https://github.com/thedavidweng/opencard-db) (data CC BY 4.0), fetched from GitHub once a day and kept in
memory (`OPENCARDS` in `app/app.py`; discontinued cards are left out). Nothing is saved until you press Save.
- The database gives the name, the bank's page address, and the **annual fee and welcome offer** note (dated; shown on
  the card, editable on its form). Its entries were last verified July–October 2026, so read the note as a starting point.
- The rates are read from the bank's own page by the LLM, with ✓/⚠ quotes, exactly like an import.
- If that page can't be read (JavaScript page, LLM limit), the form is filled with the database's rates instead, marked
  unchecked. Their category names are matched by words ("U.S. supermarkets" → groceries), which can be wrong for a label
  naming several things: check each one.
- When the page was read, the note above the form lists where the database's rates differ from the page
  ("opencard-db differs, check these: …"). Only categories the app knows are compared. You decide; nothing is changed for you.
- Card not in the list (credit unions, store cards)? Use **From the card's web page** or paste its JSON.
- The hand-made list of 53 popular cards (`app/catalog.json`) was removed on 2026-11-13: opencard-db has all of them
  and is maintained. Copy: `app/catalog.json.bak-2026-11-13`.

## Check a card against its page
To clear a ⚠ you've checked yourself: **Edit** the card, set that line's ⚠ choice to **✓ I checked it myself**, **Save**.
The weekly check then leaves that line alone.
Every card keeps its page address and, per rate, the page's own words for it (the quote). **Check the rates against
its page** (card's edit screen), **Check all rates against their pages** (Cards) and a check once a week per card
fetch the page again and look for each quote: ✓ still there, ⚠ not found. No AI is used for this. A rate that was ✓ and
is now ⚠ is pushed once ("Not found on the card's page: …") and the card is listed under **Needs a look**, as is a card
with no page address, or whose rates nobody has checked (page check or **Still right**) for 90 days. **Still right** on
that line clears it for another 90 days; the daily push lists such cards in one message. **Read the page again with AI** fills the form with what the page says now;
nothing is saved until you press Save. A ⚠ can also mean the bank only reworded its page: read it before changing a rate.

## Offers and news found on the web
Nothing here is saved by itself. Each post has two links:
- **Read here** shows the post's text on a card-picker screen (only the article; any public https page: a link pasted under ＋ Add an offer → From a link opens here too). Select the lines
  about one offer and press **Fill offer from this**; with nothing selected the whole post is read. The LLM lists the offers
  still running today, one per store, the newest round only, in your card's bank version when it differs (store, deal, end date) with the words it used (✓ found in the text / ⚠ not); **Use this** opens the Add an
  offer form filled in, and you check it and press Add. From a store's post, only that store's offer is listed (all of them
  if none matches). An end date that is unreadable or already past is left empty.
  Saving an offer here doesn't add it to your bank card: Amex and Chase offers are still added in the bank's app.
- **Save as offer** fills the form with just the post's title (no AI).
- Offers screen → **Shopping portals (buying online)**: Doctor of Credit's `shopping-portals`, `rakuten` and `topcashback`
  tags (portal bonuses and promos). A store's answer on Which card links to **Shopping portal rates** on Cashback Monitor
  (~40 portals' rates for that store; a link only, nothing is fetched: the site has no feed and turns AI crawlers away).
- Offers screen → **Found on the web**, per card: Doctor of Credit's Amex, Chase or Capital One Offers list (for that bank's
  cards; the card is then picked for you on the offer form), and a search of
  five deal blogs for the card's name (or the card's "words to search" box): Doctor of Credit, Frequent Miler,
  US Credit Card Guide, Miles to Memories, Danny the Deal Guru (`SOURCES` in `app/app.py`; each is a WordPress search
  feed, `<blog>?s=<words>&feed=rss2`). The blogs' search matches whole posts, so only titles that name the card or store
  **and** read as a deal (`DEAL_POST`: a % or $ amount, Nx, offer/deal) are kept (`deal_posts()`); roundups, reviews,
  discussions and "[Expired]" (`NOT_DEAL`), deals whose title date has passed ("(11/1 – 11/7)", `title_ended()`) and
  posts over 4 months old are hidden and counted. In a card's search, sign-up bonus posts go too (`BONUS_POST`).
  Then **For your stores**: the same search for each saved store.
- Which card → **Deals at <store>**: the same search for the store.
- Panels load when opened; each feed is kept for an hour. Frequent Miler answers Cloudflare's check page instead of its
  feed (2026-11-15), so it is usually listed under "No answer from".

## Import a card from a web page
Cards page → paste the card's page address → the LLM in `.env` reads it and fills the card form;
nothing is saved until you press Save. Use the bank's own page: Doctor of Credit reviews can be
years old (the Sapphire Preferred one still shows 2017 rates). Only public https sites are fetched,
and the first ~20k characters of text are sent (rates are near the top on Chase/Amex/Discover).
Each imported rate comes with the page words the model quoted for it. The app checks those words are
really on the page and mention that rate: ✓ found, ⚠ not found (check that one by hand). A page with
no rates in its text (loaded by JavaScript) is refused before anything is sent. A failed save shows
the form again with what you entered.

## Card JSON: paste, export, any AI
One format for everything (`CARD_TEMPLATE` in `app/app.py`, with a made-up `CARD_EXAMPLE`): `name`,
`source_url`, `base_rate`, `base_quote`, `point_value`, `categories` (`category`, `rate`, optional
`starts`/`ends`, `notes`, `quote`), `doc_tag`, `notes`. Category `notes` hold conditions such as "only via
the bank's travel site" or a cap; they show next to the rate on the Which card page.
- **Paste card details (JSON)** on the Cards page fills the form for review. With a `source_url`, the page
  is fetched and every quote checked (✓/⚠) exactly like an import; without one, values show as unchecked.
  Broken JSON reports the line and column.
- **Prompt to give any AI**: copy it, add the card's URL, paste the AI's answer back.
- **JSON** next to each card exports it in the same format (round trip: export → ask an AI to update → paste).
  The annual fee and welcome offer note is not part of the JSON.

## History
Every save, delete and applied quarter is logged per card with time, how (form / import / paste /
quarterly), the source URL and what changed (`+ dining 4`, `− gas 5`, `point value 0.016 → 0.02`). A rate changed in
place reads `groceries 6x → 3x (old rate ended 2026-11-14)`, so the old rate stays visible.
Shown under the card's edit form; kept by card name, so it survives deleting the card.

## Notifications (browser push)
Cards page → **🔔 Turn on for this device** (needs the https address), then **Send a test**.
Once a day at your hour (Settings → Reminders, default 9:00; each kind can be turned off there): offers ending within 3 days (to the card's or the store's people), a dated category that started in
the last week ("did you activate it?"), new quarter proposals, a rate no longer found on its card's page (weekly check),
a blog post from the last two days whose title names one of your cards, and one message per person listing cards
whose rates weren't checked for 90 days. Each is sent once.
The push signing key is `data/vapid_private.pem`; if it's lost, every device has to turn
notifications on again. The sender contact given to push services is
`PUSH_CONTACT` in `app/app.py` (`https://` + `CARDS_HOST`). Messages travel through the browser's push service (Google's for Chrome,
Mozilla's for Firefox), encrypted end to end.

## Settings (⚙ tab, each login's own)
- **Your cards** (`/cards`: each card folds to its best 3 rates; ＋ Add a card at the top) and **Stores and loyalty cards**
  (`/stores`), then one fold per section below. Turning on notifications for a phone is under **Reminders**.
- **Blogs searched for deals**: turn the built-in ones on or off, add your own (WordPress blogs: the app tries the blog's
  search before saving it; public https sites only).
- **Bank offer lists**: Doctor of Credit's Amex / Chase / Capital One offer tags on or off, or add another tag for cards
  whose name has a word you give.
- **Other lookups**: the quarterly roundup check, OpenStreetMap (Where am I, store type), Wikidata, shopping portals, and the AI. Off means
  nothing is sent there; with AI off, "Fill offer" and card import say so and you type it yourself.
- **Reminders**: the hour and which kinds. **Which card**: which category tiles show. **Offers**: days that count as
  "ending soon", months of posts. **Card nicknames**: shown on Which card and Offers.
- **Backup**: download your own cards, stores, loyalty cards, offers and settings as one JSON file; restore adds what's
  missing (nothing is changed or deleted) and replaces the settings.

## Where am I?
Needs the https address (browsers only share location with https pages). The phone's location goes
to the app, which asks photon.komoot.io (OpenStreetMap) for named places within ~100 m. Only sent
when you tap the button.

## Behind a reverse proxy
Point your reverse proxy (TLS) at port 8796, the login (`auth`), not the app. `traefik-cards.yml` is an example
for Traefik's file provider with a router, an IP allow-list and the service; fill in your host name, ranges and
address → `https://<CARDS_HOST>`. The allow-list lives in the proxy only: anyone who can reach port 8796 directly
still gets the login, but skips the list.

## For developers and AI sessions
Start at `CLAUDE.md` (code skeleton); it links to `docs/` for the code map, data, integrations, working notes
and a technology review.

## Install
Needs Docker, an OpenID Connect login (Authentik steps above) and a reverse proxy with TLS.
```bash
git clone https://github.com/6mat/card-picker && cd card-picker
# .env: CARDS_HOST, AUTH_HOST, TZ (and the optional LLM_ settings); auth.env: the oauth2-proxy client ID/secret
docker compose up -d        # pulls ghcr.io/6mat/card-picker:latest; pin one with CARD_PICKER_VERSION=v0.2.0 in .env
```
Update: `docker compose pull && docker compose up -d`. Your data stays in `data/`.
To change the code, add a `compose.override.yml` that builds here and mounts `./app:/app:ro` (see `CLAUDE.md`).
Release a version: push a tag `vX.Y.Z`; GitHub Actions tests it and publishes the image. Pre-release: versions stay 0.x until it is ready.

## Commands (run in this folder)
```bash
docker compose up -d                             # start / apply .env; app.py edits: docker compose restart
docker compose logs -f app
docker compose exec app python /app/app.py test  # self-test, incl. who may change which card
```
Data: `data/cards.db` (SQLite: `cards`, `rules`, `offers`, `proposals`, `roundup_cards`, `shares`, `card_history`,
`push_subs`, `notified`, `store_cats`, `stores`, `store_shares`, `loyalty`, `notes`). Renaming a card on its edit page keeps its offers, shares and history.
A new table in `SCHEMA` is created on the next start; a new column is added in place by `upgrade()` (list it there,
with a default). Nothing is deleted. Copy the database aside before a change:
`docker compose exec app python -c "import sqlite3; sqlite3.connect('/data/cards.db').backup(sqlite3.connect('/data/cards.db.bak'))"`.

## Licence
MIT, see [LICENSE](LICENSE). Bundled Pico CSS, barcode-detector and zxing-cpp keep their own licences (listed there).
