# Data

Back to [CLAUDE.md](../CLAUDE.md). One SQLite file, `data/cards.db`. Definitions: `SCHEMA` in `app/app.py`.

## Tables
| Table | Columns | Notes |
| --- | --- | --- |
| `cards` | `id, owner, name, base_rate, point_value, doc_tag, rotating, source_url, base_quote, base_ok, checked, news_term, facts, looked` | `owner` is a login name. `unique(owner, name)`. `checked` = date of the last page check. `news_term` = words to search blogs for. `facts` = fee and welcome-offer note. `looked` = the day the owner tapped **Still right** (rates not re-read; keeps `checked` honest) |
| `rules` | `card_id, category, rate, starts, ends, notes, quote, ok` | One category rate. No dates = always. `quote` = the page's words; `ok` 1 found, 0 not found, 2 you checked it yourself, null never checked (`base_ok` the same) |
| `stores` | `id, owner, name, category` | A saved store. `unique(owner, name)`; same name in another case refused by the form. `category` '' = guessed when asked (`store_category`) |
| `store_shares` | `store_id, username` | Store visible to another login (same shape as `shares`) |
| `loyalty` | `id, store_id, holder, number, format` | A store's loyalty card. `format` a `BARCODES` key or `none` (number only); `number` as `loyalty_number()` cleaned it; `holder` defaults to the login name |
| `notes` | `store, card_id, rate, earned, by, at` | F4 coding note: `store` = lower-case store name (not a saved store's id); `rate` = the special rate it is about; `earned` 0 = didn't earn it (answer uses base rate while the card's best rate there equals `rate`), 1 = did (shown only). One per store + card; seen by whoever sees the card, removed by the card's owner or `by` |
| `offers` | `id, card_id, store_id, merchant, deal, ends, spend, back, back_pct, cap, added` | A card offer has `card_id`, a store's own deal `store_id` (one of the two is set). `merchant` = the store name for both. `ends` NULL = no end date (no reminder); hidden after `ends`. `spend`/`back`/`back_pct`/`cap` = F2 numbers (back % up to `cap` when `back_pct` 1). `added` = day saved ('' for rows from before) |
| `proposals` | `id, card_id, category, rate, starts, ends, post_title, post_link` | Quarterly rates waiting for Apply or Dismiss |
| `roundup_cards` | `link, card_id` | Which card was already sent to the LLM for which quarterly post |
| `shares` | `card_id, username` | Card visible to another login |
| `card_history` | `id, card_id, card_name, at, action, source, url, changes` | Kept by name, no foreign key: survives deleting the card |
| `push_subs` | `endpoint, info, username` | One row per subscribed browser |
| `notified` | `key` | A push already sent (sent once) |
| `store_cats` | `store, category` | Remembered category for a store. Shared by all logins |
| `settings` | `username, key, value` | A login's Settings tab choices, `value` as JSON; a missing key = `DEFAULTS`. `nicks` keys are card ids |

Deleting a store removes its `store_shares` rows, its own offers and its loyalty cards. Deleting a card removes its rules, offers, notes, proposals, shares and roundup rows (`on delete cascade`;
`db()` turns foreign keys on).

## Rules the code follows
- Access: you see cards you own or that are shared with you (`VISIBLE`). Only the owner edits, deletes,
  shares, or applies proposals. People shared with can add and remove offers. Stores the same (`STORE_VISIBLE`):
  only the owner edits, renames, deletes or shares one. Offers (`OFFER_VISIBLE`): you see and delete one when you see its
  card or its store. Tested in `access_test()`.
- Saved `source` is one of `form`, `import`, `paste`, `catalog` (now: an opencard-db card whose page couldn't be read; older rows: the removed popular list); history also uses `quarterly`.
- Nothing from the web or the LLM is saved by itself. It fills a form; the person presses Save.
- A ✓ sent back by the form is kept only with its quote and only while the quote names the rate (`kept_ok`).
- Quote checks (`evidence`, `norm`) ignore case and punctuation and read "5X miles" as "5 miles". Saving a card keeps
  its ✓/⚠; only a check against the page (button, weekly job) changes them. On a ⚠ the form offers "✓ I checked it
  myself" (`ok_field`), saved as 2; page checks skip those and they don't count in "Needs a look".

## Changing the schema
1. Add the column to `SCHEMA` and to `ADDED`, with a default.
2. `upgrade()` runs at every start and adds what is missing. Nothing is deleted.
3. The backfill at the end of `upgrade()` runs only when `source_url` is newly added (very old databases).
   A new backfill needs its own "was this column just added" test.
   Exception: an older `offers` (card and end date NOT NULL) is rebuilt once into `OFFERS_COLS` (copy, drop, rename, in one
   transaction; a row-count mismatch or a refused row rolls back and the app doesn't start). Self-tested on an old-shape DB.
4. Touch points for a new `cards` column: the edit select in `cards_page`, `card_form`, the save handler in
   `do_POST` (`fields`, update and insert SQL), the error-path `kept` dict, `reread`, and the card grid select.
