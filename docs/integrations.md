# Integrations

Back to [CLAUDE.md](../CLAUDE.md). Everything outside the app, what leaves the host, and what happens on failure.
All calls use the standard library (`urllib`); the added packages are `pywebpush` and,
on branch `barcode-b`, `zxing-cpp` 3.1.1 (Apache-2.0; one wheel, no system libraries) that draws loyalty barcodes as SVG.

## In front of the app
| Piece | Role | Where |
| --- | --- | --- |
| Reverse proxy (e.g. Traefik) | TLS, IP allow-list, forwards to `:8796` | `traefik-cards.yml` |
| oauth2-proxy v7.15.6 | OpenID Connect login against Authentik (PKCE S256), 30-day cookie, 10-minute upstream timeout | `compose.yml`, `auth.env` |
| Authentik | Who may log in (bindings on the `card-picker` application) | README "Login" |

The app reads `X-Forwarded-Preferred-Username`, then `X-Forwarded-Email`, then `X-Forwarded-User`.

## Called by the app
| Service | Used for | When | What is sent | Timeout | On failure | Code |
| --- | --- | --- | --- | --- | --- | --- |
| OpenAI-compatible LLM (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`) | Read a card page into card JSON; turn the quarterly post into proposals | Import, "read again with AI", opencard-db pick, daily roundup, Fill offer from this | Page text (first 20,000 characters), the post text plus names of cards marked rotating, or the selected blog text | 120 s per model | Next model in the list; else an error message, nothing saved | `llm_json`, `import_card`, `ask_llm` |
| Bank and review pages | Text for import and for the quote check | Import, opencard-db pick, check buttons, weekly check | A plain GET with a browser-like User-Agent | 15 s | Message on the form; weekly check skips | `page_text`, `verify_card` |
| Doctor of Credit feeds | Quarterly roundup; Amex/Chase Offers lists; per-card tag posts; shopping-portal deals (`PORTAL_TAGS`) | Daily; when a panel is opened | Nothing personal | 8 s | Kept 1 h; failure retried after 10 min; panel says the blog didn't answer | `feed`, `check_roundup` |
| Five blogs' search feeds (`SOURCES`) | Posts about a card or a store | When a panel is opened; daily news push | The card's search words or the store name | 8 s | Same as above | `posts`, `news_push` |
| Photon (komoot, OpenStreetMap) | Places near me; a chain's category | Only on "Where am I?"; when a store name is typed | Latitude/longitude; the store name | 6 s | "Couldn't look up"; category falls through to Wikidata | `nearby`, `guess_category` |
| Cashback Monitor | A store's shopping-portal rates | Never fetched: a link on a store's answer (`PORTAL_RATES`), opened by the person | The store name, in the link the person taps | – | – | `results` |
| Wikidata API | Category for online-only names | When the map gave nothing | The store name; User-Agent names the site address | 6 s | No category: the person taps a chip | `wikidata_category` |
| opencard-db (`raw.githubusercontent.com`) | List of US cards with fee and welcome offer | Once a day, when the picker is opened | Nothing | 20 s | Last good copy kept; retried after 10 min | `opencards` |
| Browser push services (Google for Chrome, Mozilla for Firefox) | Reminders | Daily job, "Send a test" | Encrypted message; `PUSH_CONTACT` as sender contact | 10 s | Subscriptions the service calls gone are deleted | `push` |

## Local, no network
- Pico CSS v2.1.1 (`app/pico.css`), icons drawn in code (`icon_png`).
- Barcode files, served from `STATIC` like `pico.css` (fetched 2026-11-14 from the npm registry tarball; its sha512
  `integrity` checked against the registry metadata before unpacking):

| `app/` file | Package, file in it | Licence | Bytes | sha256 |
| --- | --- | --- | --- | --- |
| `barcode-detector.js` | `barcode-detector@3.2.3` `dist/iife/ponyfill.js` ([tarball](https://registry.npmjs.org/barcode-detector/-/barcode-detector-3.2.3.tgz)) | MIT (`app/barcode-detector.LICENSE.txt`) | 43,758 | `915a6febe3edd6dab6a7c5a21f69cadd54e1d095cdde9a3eb62605b3db71bf60` |
| `zxing_reader.wasm` | `zxing-wasm@3.1.6` `dist/reader/zxing_reader.wasm` ([tarball](https://registry.npmjs.org/zxing-wasm/-/zxing-wasm-3.1.6.tgz)) | MIT (same file); built from zxing-cpp, Apache-2.0 | 946,860 | `5003fb4b88c4fbd1fd518a2fd8c8ad365c519e183a08c03a322dddfea3cea84e` |

## Licences and attribution
- opencard-db: code MIT, data CC BY 4.0. Credit is shown in the picker and the README.
- Pico CSS: MIT.
- barcode-detector, zxing-wasm: MIT; zxing-cpp (inside the wasm, and the Python package on `barcode-b`): Apache-2.0. Notices kept with the files (above).

## Known limits
- Groq's free tier allows roughly 8k tokens a minute: a second import right after the first can be refused (429).
- Pages that build their content with JavaScript have no rates in their text and are refused before the LLM call.
- Blog search feeds return unrelated posts; title matches are shown first.
- opencard-db entries were last verified July to October 2026. It is a small project (3 stars on 2026-11-13).
