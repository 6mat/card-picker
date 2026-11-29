"""card-picker: which credit card to use where. One page per job, SQLite, stdlib + pywebpush."""
import base64
import concurrent.futures
import html
import http.client
import ipaddress
import json
import os
import shutil
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid02
from pywebpush import webpush
import zxingcpp  # branch barcode-b: loyalty barcodes drawn here as SVG (Dockerfile pins zxing-cpp)

DB = os.path.join(os.environ.get("DATA_DIR", "data"), "cards.db")
DOC = "https://www.doctorofcredit.com/"
# The quarterly roundup ("Q1 2027 5% Quarterly Categories: ...") covers every rotating card and has
# carried this tag every quarter of 2025-2026.
ROUNDUP_FEED = DOC + "tag/chase-freedom/feed/"
ROUNDUP_TITLE = re.compile(r"\bQ([1-4]) (\d{4}) 5% Quarterly Categories")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "").rstrip("/")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
LLM_MODEL = os.environ.get("LLM_MODEL", "")  # one model, or several comma-separated: tried in order
PHOTON = "https://photon.komoot.io/reverse"
PHOTON_SEARCH = "https://photon.komoot.io/api/"
# The category names everything uses: card rows, the map lookup, imports, quarterly proposals
CATEGORIES = ["amazon", "car rental", "department stores", "dining", "drugstores", "entertainment", "ev charging",
              "flights", "gas", "groceries", "home improvement", "hotels", "online groceries", "online shopping",
              "phone & internet", "streaming", "transit", "travel", "utilities", "wholesale clubs"]
ALIASES = {"grocery": "groceries", "supermarket": "groceries", "supermarkets": "groceries",
           "restaurant": "dining", "restaurants": "dining", "fuel": "gas", "gas stations": "gas",
           "pharmacy": "drugstores", "pharmacies": "drugstores", "drugstore": "drugstores",
           "airfare": "flights", "airlines": "flights", "warehouse clubs": "wholesale clubs"}
# OpenStreetMap place types -> category names; use the same names on your cards
PLACE_CATEGORY = {
    "supermarket": "groceries", "grocery": "groceries", "greengrocer": "groceries",
    "restaurant": "dining", "fast_food": "dining", "cafe": "dining", "bar": "dining", "pub": "dining",
    "food_court": "dining", "ice_cream": "dining", "fuel": "gas", "charging_station": "ev charging",
    "pharmacy": "drugstores", "chemist": "drugstores", "department_store": "department stores",
    "wholesale": "wholesale clubs", "hotel": "hotels", "cinema": "entertainment", "theatre": "entertainment",
}
# for names the map doesn't know (online-only): Wikidata "instance of"/"industry" items -> category.
# Checked 2026-11-09 on Grubhub, DoorDash, Uber Eats, Netflix, Spotify, Hulu, Chewy, Uber, Lyft, eBay, Etsy,
# Expedia, Airbnb, Comcast, Verizon, Starbucks. Instacart is also "food delivery", so it comes out as dining: tap to fix.
WIKIDATA = "https://www.wikidata.org/w/api.php"
WIKIDATA_CATEGORY = {
    "Q10932402": "dining",  # food delivery
    "Q76212517": "dining",  # café chain
    "Q59152282": "streaming", "Q723685": "streaming", "Q15590336": "streaming",  # video streaming, VOD, music streaming
    "Q4382945": "online shopping", "Q3390477": "online shopping", "Q484847": "online shopping",  # online shop, marketplace, e-commerce
    "Q27973": "transit", "Q65295049": "transit", "Q41222493": "transit",  # ridesharing, online taxi, taxi service
    "Q118710708": "travel", "Q1276157": "travel", "Q57590076": "travel",  # online travel agency, travel site, hotel booking site
    "Q2401749": "phone & internet", "Q11371": "phone & internet",  # telecommunications company, internet service provider
    "Q18043413": "groceries",  # supermarket chain
}
# deal and card blogs. All run WordPress, so <address>?s=<words>&feed=rss2 searches each one (checked 2026-11-12)
SOURCES = {"Doctor of Credit": DOC, "Frequent Miler": "https://frequentmiler.com/",
           "US Credit Card Guide": "https://www.uscreditcardguide.com/",
           "Miles to Memories": "https://milestomemories.com/", "Danny the Deal Guru": "https://dannydealguru.com/"}
# Doctor of Credit tags that list a bank's own offers: tag -> (heading, words in a card name that mean this bank)
OFFER_TAGS = {"amex-offers": ("Amex Offers", ("american express", "amex")), "chase-offers": ("Chase Offers", ("chase",)),
              "capital-one-offers": ("Capital One Offers", ("capital one",))}
# Doctor of Credit tags for shopping-portal deals (buying online through a portal), shown on Offers; tag -> heading
PORTAL_TAGS = {"shopping-portals": "Shopping portals", "rakuten": "Rakuten", "topcashback": "TopCashback"}
# a store's rates on ~40 portals; a link only: the site has no feed and its robots.txt turns AI crawlers away
PORTAL_RATES = "https://www.cashbackmonitor.com/search.php?q="
CATEGORY_ICON = {"amazon": "📦", "car rental": "🚗", "department stores": "🏬", "dining": "🍽", "drugstores": "💊",
                 "entertainment": "🎟", "ev charging": "🔌", "flights": "✈", "gas": "⛽", "groceries": "🛒",
                 "home improvement": "🔨", "hotels": "🏨", "online groceries": "🥕", "online shopping": "🛍",
                 "phone & internet": "📱", "streaming": "📺", "transit": "🚌", "travel": "🧳", "utilities": "💡",
                 "wholesale clubs": "🏪"}
# how a card is drawn, by the bank in its name: look -> (words to find, gradient from, to). Text on it is white,
# and the self-test checks white is readable (4.5:1) on both ends.
FACES = {"amex": (("american express", "amex"), "#006fcf", "#00417a"), "chase": (("chase",), "#0b4a8f", "#06284f"),
         "capone": (("capital one",), "#004977", "#012a45"), "citi": (("citi",), "#0a5fb0", "#003b70"),
         "discover": (("discover",), "#c2410c", "#7c2d12"),
         "red": (("bank of america", "wells fargo", "u.s. bank", "us bank"), "#b31b1b", "#6e0f0f"),
         "dark": (("amazon", "apple"), "#37424f", "#1b222b"), "plain": ((), "#1f6f5c", "#134a3d")}
CATEGORY_HINTS = {"dining": "restaurants takeout delivery food", "streaming": "netflix spotify music video",
                  "transit": "uber lyft taxi bus train parking", "online shopping": "online web internet shop"}
VAPID_FILE = os.path.join(os.path.dirname(DB), "vapid_private.pem")
PUSH_CONTACT = "https://" + os.environ.get("CARDS_HOST", "cards.example.com")  # VAPID 'sub': who push services contact about this sender
# Settings tab: each login's own choices (table settings, JSON values); a key never saved is its default here
DEFAULTS = {"blogs_off": [], "my_blogs": [], "tags_off": [], "my_tags": [], "roundup": True, "places": True, "wikidata": True,
            "ai": True, "portals": True, "remind_hour": 9, "remind_off": [], "tiles_off": [], "soon_days": 7, "post_months": 4, "nicks": {}}
REMINDERS = {"ending": "An offer ends within 3 days", "quarter": "A card’s new quarter started (did you activate it?)",
             "roundup": "New quarterly categories to review", "news": "A new blog post names one of your cards",
             "recheck": "A card’s page no longer shows a saved rate", "stale": "Rates not checked for 90 days"}
_vapid = None
_feed_cache = {}  # shortcut: grows by one entry per distinct feed URL, fine for a few people; add eviction if it grows
_guess_cache = {}  # shortcut: one entry per distinct store typed, fine for a few people; add eviction if it grows

# the offers columns, in one place: SCHEMA and upgrade()'s rebuild of an older offers table both use it.
# A card offer has card_id, a store's own deal has store_id; ends NULL = no end date; spend/back/back_pct/cap are F2's numbers
OFFERS_COLS = """(id integer primary key,
  card_id integer references cards(id) on delete cascade,
  store_id integer references stores(id) on delete cascade,
  merchant text not null, deal text not null, ends text,
  spend real, back real, back_pct integer not null default 0, cap real,
  added text not null default '',
  check (card_id is not null or store_id is not null))"""
SCHEMA = f"""
create table if not exists cards(id integer primary key, owner text not null, name text not null,
  base_rate real not null, point_value real not null, doc_tag text not null default '',
  rotating integer not null default 0, source_url text not null default '', base_quote text not null default '',
  base_ok integer, checked text not null default '', news_term text not null default '', facts text not null default '', unique(owner, name));
create table if not exists rules(card_id integer not null references cards(id) on delete cascade,
  category text not null, rate real not null, starts text, ends text, notes text not null default '',
  quote text not null default '', ok integer);
create table if not exists stores(id integer primary key, owner text not null, name text not null,
  category text not null default '', unique(owner, name));
create table if not exists store_shares(store_id integer not null references stores(id) on delete cascade,
  username text not null, primary key(store_id, username));
create table if not exists loyalty(id integer primary key,
  store_id integer not null references stores(id) on delete cascade,
  holder text not null default '', number text not null, format text not null default 'code_128');
create table if not exists offers{OFFERS_COLS};
create table if not exists notes(store text not null, card_id integer not null references cards(id) on delete cascade,
  rate real not null, earned integer not null, by text not null, at text not null, primary key(store, card_id));
create table if not exists proposals(id integer primary key,
  card_id integer not null references cards(id) on delete cascade,
  category text not null, rate real not null, starts text not null, ends text not null,
  post_title text not null, post_link text not null);
create table if not exists roundup_cards(link text not null,
  card_id integer not null references cards(id) on delete cascade, primary key(link, card_id));
create table if not exists push_subs(endpoint text primary key, info text not null, username text not null);
create table if not exists shares(card_id integer not null references cards(id) on delete cascade,
  username text not null, primary key(card_id, username));
create table if not exists notified(key text primary key);
create table if not exists store_cats(store text primary key, category text not null);
create table if not exists settings(username text not null, key text not null, value text not null, primary key(username, key));
create table if not exists card_history(id integer primary key, card_id integer, card_name text not null, at text not null,
  action text not null, source text not null, url text not null default '', changes text not null default '');
"""


# columns added after the first version: an older database gets them added in place, nothing is deleted
ADDED = {"cards": {"source_url": "text not null default ''", "base_quote": "text not null default ''", "base_ok": "integer",
                   "checked": "text not null default ''", "news_term": "text not null default ''", "facts": "text not null default ''",
                   "looked": "text not null default ''"},
         "rules": {"quote": "text not null default ''", "ok": "integer"}}


def upgrade(con):
    """Bring a database of any age up to date: missing tables and columns are added, then filled from what
    is already known. Runs on every start; changes nothing the second time."""
    con.executescript(SCHEMA)
    new = set()
    for table, cols in ADDED.items():
        have = {r[1] for r in con.execute(f"pragma table_info({table})")}
        for col, kind in cols.items():
            if col not in have:
                con.execute(f"alter table {table} add column {col} {kind}")
                new.add(col)
    # offers from before store offers: card_id and ends were NOT NULL, which SQLite can't drop in place, so the table
    # is copied once into the new shape in one transaction; nothing references offers, so drop/rename is safe
    if con.execute("select \"notnull\" from pragma_table_info('offers') where name = 'card_id'").fetchone() == (1,):
        n = con.execute("select count(*) from offers").fetchone()[0]
        try:
            con.executescript(f"begin; create table offers_new{OFFERS_COLS}; insert into offers_new(id, card_id, merchant, deal, ends) "
                              "select id, card_id, merchant, deal, ends from offers; drop table offers; "
                              "alter table offers_new rename to offers;")
            if con.execute("select count(*) from offers").fetchone()[0] != n:
                raise RuntimeError("offers copy lost rows")
        except Exception:
            con.rollback()  # the old table stays as it was
            raise
        con.commit()
    if "source_url" not in new:  # filled once, when these columns arrive: a value you clear later stays cleared
        return
    # a card's page address used to be kept only in its history (a quarterly post's link is not the card's page)
    con.execute("""update cards set source_url = coalesce((select url from card_history h where h.card_id = cards.id
        and h.url like 'https://%' and h.action != 'quarter applied' order by h.id desc limit 1), '') where source_url = ''""")


def db():
    con = sqlite3.connect(DB)
    con.execute("pragma foreign_keys = on")
    return con


# cards :me may see: own ones and ones shared with them (use with named parameter :me, card alias c)
VISIBLE = "(c.owner = :me or c.id in (select card_id from shares where username = :me))"
USERNAME = re.compile(r"[\w.@+-]{1,100}")
# stores :me may see (store alias s), like VISIBLE for cards
STORE_VISIBLE = "(s.owner = :me or s.id in (select store_id from store_shares where username = :me))"
# offers :me may see (offer alias o): on a card they see, or a store's own deal of a store they see
OFFER_VISIBLE = (f"(o.card_id in (select c.id from cards c where {VISIBLE}) "
                 f"or o.store_id in (select s.id from stores s where {STORE_VISIBLE}))")


def card_users(con, cid):
    """Everyone who should hear about a card: its owner and the people it's shared with."""
    return [u for (u,) in con.execute("select owner from cards where id = ? union select username from shares "
                                      "where card_id = ?", (cid, cid))]


def prefs(con, me):
    """me's Settings: DEFAULTS with what they changed (a fresh copy, safe to change)."""
    got = {k: json.loads(v) for k, v in con.execute("select key, value from settings where username = ?", (me,)) if k in DEFAULTS}
    return {**json.loads(json.dumps(DEFAULTS)), **got}


def set_pref(con, me, key, value):
    con.execute("insert or replace into settings values (?, ?, ?)", (me, key, json.dumps(value)))


def blog_sources(p):
    """name -> address of the blogs to search: the built-in ones left on, then your own."""
    return {**{n: u for n, u in SOURCES.items() if n not in p["blogs_off"]}, **dict(p["my_blogs"])}


def offer_tags(p):
    """Doctor of Credit's bank-offer tags to show: tag -> (heading, words in a card name), built-in ones left on, then yours."""
    return {**{t: v for t, v in OFFER_TAGS.items() if t not in p["tags_off"]}, **{t: (h, (w,)) for t, h, w in p["my_tags"]}}


def store_users(con, sid):
    """Everyone who should hear about a store: its owner and the people it's shared with."""
    return [u for (u,) in con.execute("select owner from stores where id = ? union select username from store_shares "
                                      "where store_id = ?", (sid, sid))]


def store_match(con, me, typed):
    """[(name, category)] of the saved stores (visible to me) that `typed` means: the same name, else one name inside
    the other (3+ letters typed). One entry per name ignoring case; my own store's category wins."""
    t = {"me": me, "t": typed.strip().lower()}
    rows = con.execute(f"select name, category from stores s where {STORE_VISIBLE} and lower(name) = :t "
                       "order by owner != :me", t).fetchall() or con.execute(
        f"""select name, category from stores s where {STORE_VISIBLE} and (instr(lower(name), :t) and length(:t) >= 3
        or instr(:t, lower(name))) order by owner != :me, name""", t).fetchall()
    found = {}
    for name, cat in rows:
        found.setdefault(name.lower(), (name, cat))
    return list(found.values())


def number(text, label, lo, hi):
    try:
        n = float(text)
    except ValueError:
        n = float("nan")
    if not lo <= n <= hi:  # also rejects nan/inf
        raise ValueError(f"{label} must be a number from {lo} to {hi}")
    return n


OFFER_NUMS = ("spend", "back", "back_pct", "cap")  # the offer form's F2 number fields
DEAL_NUMS = re.compile(r"spend \$?(\d+(?:\.\d+)?)\+?(?: or more)?,? (?:and )?get \$?(\d+(?:\.\d+)?)(%)?(?: back)?"
                       r"(?:,? up to \$?(\d+(?:\.\d+)?))?", re.I)


def deal_numbers(deal):
    """F2 pre-fill only: "Spend $50, get $10 back" -> the offer form's numbers, for the person to check; {} when it doesn't fit."""
    m = DEAL_NUMS.search(deal or "")
    return {"spend": m[1], "back": m[2], "back_pct": "1" if m[3] else "", "cap": m[4] or ""} if m else {}


def iso(text):
    return date.fromisoformat(text).isoformat()


# Loyalty barcode types (Catima's 13), keyed as BarcodeDetector reports them (except pdf_417, which it calls pdf417):
# (label, bwip-js bcid (unused on barcode-b), zxing-cpp name). The first is the default. 'none' = show the number only.
BARCODES = {"code_128": ("Code 128", "code128", "Code128"), "ean_13": ("EAN-13", "ean13", "EAN13"),
            "upc_a": ("UPC-A", "upca", "UPCA"), "upc_e": ("UPC-E", "upce", "UPCE"), "ean_8": ("EAN-8", "ean8", "EAN8"),
            "code_39": ("Code 39", "code39", "Code39"), "code_93": ("Code 93", "code93", "Code93"),
            "itf": ("ITF", "interleaved2of5", "ITF"), "codabar": ("Codabar", "rationalizedCodabar", "Codabar"),
            "qr_code": ("QR code", "qrcode", "QRCode"), "pdf_417": ("PDF417", "pdf417", "PDF417"),
            "data_matrix": ("Data Matrix", "datamatrix", "DataMatrix"), "aztec": ("Aztec", "azteccode", "Aztec")}
TWO_D = ("qr_code", "pdf_417", "data_matrix", "aztec")  # may hold any text, so spaces are kept


def loyalty_number(fmt, raw):
    """The loyalty number to save for barcode type `fmt`; ValueError in plain words when it can't be right.
    1-D types drop spaces and dashes; EAN-13, UPC-A and EAN-8 need their length and a matching GS1 check digit."""
    if fmt != "none" and fmt not in BARCODES:
        raise ValueError("pick a barcode type from the list")
    n = raw.strip() if fmt in TWO_D else re.sub(r"[\s-]", "", raw)
    label = BARCODES.get(fmt, ("",))[0]
    size = {"ean_13": 13, "upc_a": 12, "ean_8": 8, "upc_e": 8}.get(fmt)
    if size and not re.fullmatch(r"[0-9]{%d}" % size, n):
        raise ValueError(f"{label} needs {size} digits; this has {len(n)}. Check the number or pick Code 128.")
    # GS1: from the right, the check digit weighs 1, then 3, 1, 3…; the sum must end in 0 (UPC-E's is checked when drawn)
    if size and fmt != "upc_e" and sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(reversed(n))) % 10:
        raise ValueError(f"{label}: the last digit doesn't match: check the number")
    if fmt == "itf" and not re.fullmatch(r"(?:[0-9]{2})+", n):
        raise ValueError(f"ITF needs an even number of digits; this has {len(n)}. Check the number or pick Code 128.")
    if not 1 <= len(n) <= 80:
        raise ValueError("type the number under the barcode (up to 80 characters)")
    return n


def barcode_svg(fmt, number):
    """The barcode as inline SVG drawn by zxing-cpp; '' (the dialog shows the number only) for 'none' or when it can't be drawn."""
    if fmt not in BARCODES:
        return ""
    if fmt == "codabar" and not re.fullmatch(r"[A-D].*[A-D]", number, re.I):
        number = f"A{number}A"  # Codabar needs start/stop letters; printed numbers usually leave them out, scanners drop them
    try:
        svg = zxingcpp.create_barcode(number, getattr(zxingcpp.BarcodeFormat, BARCODES[fmt][2])).to_svg()
    except Exception:  # bad check digit, a character the type can't hold: the till still gets the number, the page still shows
        return ""
    # Rebuilt from its size and bar paths only, so nothing else from the library is put in the page; viewBox lets CSS scale it
    size = re.search(r'<svg width="(\d+)" height="(\d+)"', svg)
    bars = re.findall(r'<path d="([MhvZ0-9. -]+)"/>', svg)
    if not size or not bars:
        return ""
    w, h = size.groups()
    paths = "".join(f'<path d="{d}"/>' for d in bars)
    return (f'<svg viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg" shape-rendering="crispEdges" role="img" '
            f'aria-label="Barcode"><rect width="{w}" height="{h}" fill="#fff"/>{paths}</svg>')


def loyalty_preview(fmt, raw):
    """The barcode a loyalty form would save, drawn as the till screen draws it, or why it can't be (GET /loyalty/preview)."""
    if not raw.strip():
        return '<p class="muted">Type the number to see the barcode.</p>'
    try:
        n = loyalty_number(fmt, raw)
    except ValueError as ex:
        return f'<p class="err">{e(str(ex))}</p>'
    svg = barcode_svg(fmt, n)
    if not svg:
        return ('<p class="muted">' + ("Number only: no barcode is shown." if fmt == "none" else
                f"{e(BARCODES[fmt][0])} can't draw this number, so only the number would show. Try Code 128.") + "</p>")
    return f'<div class="code">{svg}</div><p class="muted">Preview: compare it with the barcode in the store’s app or on the card.</p>'


def loyalty_fields(fid, number, fmt, holder):
    """Number, barcode type, a live preview (PREVIEW_JS) and for whom: the add form and each Edit form."""
    return (f'<label>Number <input name="number" required maxlength="80" inputmode="text" autocomplete="off" '
            f'aria-describedby="{fid}-hint" value="{e(number)}"></label><p id="{fid}-hint" class="muted">Check it against the card. '
            'The till reads exactly what you type.</p><label>Barcode type <select name="format">'
            + "".join(f'<option value="{k}"{" selected" if k == fmt else ""}>{e(v[0])}</option>'
                      for k, v in [*BARCODES.items(), ("none", ("None: show the number only",))])
            + f'</select></label><div class="preview" aria-live="polite">{loyalty_preview(fmt, number)}</div>'
            f'<label>For whom <input name="holder" maxlength="40" value="{e(holder)}"></label>')


PREVIEW_JS = """<script>
// the barcode preview follows the number and the type as they change (the server draws it, as for the till)
document.querySelectorAll("form[data-preview]").forEach(f => {
  const box = f.querySelector(".preview");
  let t;
  const show = () => { clearTimeout(t); t = setTimeout(async () => {
    const r = await fetch("/loyalty/preview?" + new URLSearchParams({format: f.format.value, number: f.number.value})).catch(() => null);
    if (r?.ok && !r.redirected) box.innerHTML = await r.text();  // redirected = login expired: keep the old preview
  }, 250); };
  f.number.addEventListener("input", show);
  f.format.addEventListener("change", show);
});
</script>"""


def loyalty_button(lid, store, holder, number, fmt):
    """The "Show loyalty card: <holder>" button and its full-screen <dialog> with the barcode drawn in; PAGE_JS opens it."""
    shown = " ".join(number[i:i + 4] for i in range(0, len(number), 4)) if number.isdigit() else number  # groups help read digits only
    return (f'<button type="button" class="show-card" data-show="L{lid}">Show loyalty card: {e(holder)}</button>'
            f'<dialog id="L{lid}" class="loyalty" data-format="{e(fmt)}" data-number="{e(number)}">'
            f'<p>{e(store)} · {e(holder)}</p><div class="code">{barcode_svg(fmt, number)}</div><p class="num">{e(shown)}</p>'
            '<p class="dim" hidden>Your phone may dim the screen. Tap it to keep it on.</p>'
            '<form method="dialog"><button>Done</button></form></dialog>')


def canon(cat):
    cat = " ".join(cat.lower().split())
    return ALIASES.get(cat, cat)


def kept_ok(ok, quote, rate):
    """A ✓/⚠ the form sends back ('1'/'0') is kept only with its quote, and ✓ only while the quote still names the rate.
    '2' = "I checked it myself" (picked on a ⚠ line): kept as is, and page checks leave it alone."""
    if ok == "2":
        return 2
    return int(ok == "1" and evidence(quote, rate, quote)[1]) if ok in ("1", "0") and quote else None


def parse_rule_rows(cats, news, rates, starts, ends, notes=None, quotes=None, oks=None):
    """Card form rows (parallel lists; '__new__' in cats means 'use the typed name').
    -> [(category, rate, starts|None, ends|None, notes, quote, ok)]. Rows with neither category nor rate are skipped."""
    rules = []
    notes, quotes, oks = (x or [""] * len(cats) for x in (notes, quotes, oks))
    for n, (cat, new, rate, st, en, note, quote, ok) in enumerate(zip(cats, news, rates, starts, ends, notes, quotes, oks), 1):
        cat = canon(new if cat == "__new__" else cat)
        if not cat and not rate.strip():
            continue
        if not 0 < len(cat) <= 40:
            raise ValueError(f"category row {n}: pick a category (or type a new one, up to 40 characters)")
        rate = number(rate.strip(), f"category row {n} ({cat}) rate", 0, 100)
        try:
            st, en = (iso(st) if st else None), (iso(en) if en else None)
        except ValueError:
            raise ValueError(f"category row {n} ({cat}): bad date")
        if st and en and st > en:
            raise ValueError(f"category row {n} ({cat}): start date is after end date")
        quote = quote.strip()[:200]
        rules.append((cat, rate, st, en, " ".join(note.split())[:200], quote, kept_ok(ok, quote, rate)))
    return rules


def all_categories(con, me=None):
    """The master list plus categories on cards `me` can see (all cards when me is None: background jobs)."""
    sql = "select distinct r.category from rules r join cards c on c.id = r.card_id"
    rows = con.execute(sql + (f" where {VISIBLE}" if me else ""), {"me": me})
    return sorted(set(CATEGORIES) | {c for (c,) in rows})


def pick_category(places, query):
    """[(name, osm type)] from a map search -> our category when one type clearly dominates that chain, else None."""
    types = [t for n, t in places if query in n.lower()]
    cats = [PLACE_CATEGORY.get(t) for t in types]
    best = max(set(cats), key=cats.count) if cats else None
    return best if best and len(cats) >= 3 and cats.count(best) / len(cats) >= 0.6 else None


def guess_category(store):
    """Category of a chain from OpenStreetMap ('safeway' -> groceries). None for online-only or unclear names."""
    if store in _guess_cache:
        return _guess_cache[store]
    url = PHOTON_SEARCH + "?" + urllib.parse.urlencode([("q", store), ("limit", 10), ("lang", "en"),
                                                         ("osm_tag", "shop"), ("osm_tag", "amenity")])
    req = urllib.request.Request(url, headers={"User-Agent": "card-picker/1.0 (personal use)"})
    try:
        with urllib.request.urlopen(req, timeout=6) as r:
            features = json.loads(r.read())["features"]
    except Exception as ex:  # no guess is fine: the page offers category buttons instead
        print("photon search failed:", ex, file=sys.stderr, flush=True)
        return None
    places = [(f["properties"].get("name") or "", f["properties"].get("osm_value")) for f in features]
    _guess_cache[store] = pick_category([(n.lower(), t) for n, t in places], store)
    return _guess_cache[store]


def wikidata_category(store, site):
    """Category from Wikidata for an online-only name ('grubhub' -> dining). None when unsure or unreachable."""
    key = "wikidata:" + store
    if key in _guess_cache:
        return _guess_cache[key]
    # Wikimedia asks every program to name itself with a way to reach its operator: the address this app is served at
    ua = {"User-Agent": f"card-picker/1.0 ({site or 'personal use'})"}

    def get(**params):
        url = WIKIDATA + "?" + urllib.parse.urlencode({**params, "format": "json"})
        with urllib.request.urlopen(urllib.request.Request(url, headers=ua), timeout=6) as r:
            return json.loads(r.read())
    try:
        hit = get(action="wbsearchentities", search=store, language="en", type="item", limit=1)["search"]
        cats = []
        if hit and hit[0]["match"]["text"].lower() == store:  # the exact name, not "Target Corporation" for "target"
            claims = get(action="wbgetentities", ids=hit[0]["id"], props="claims")["entities"][hit[0]["id"]]["claims"]
            cats = [WIKIDATA_CATEGORY.get(c["mainsnak"]["datavalue"]["value"]["id"]) for p in ("P31", "P452")
                    for c in claims.get(p, []) if "datavalue" in c["mainsnak"]]
            cats = [c for c in cats if c]
    except Exception as ex:  # not cached: try again next time
        print("wikidata lookup failed:", ex, file=sys.stderr, flush=True)
        return None
    best = sorted(set(cats), key=cats.count, reverse=True)
    # one clear winner only: Uber is food delivery once and taxi twice -> transit; a tie -> no guess
    _guess_cache[key] = best[0] if best and (len(best) == 1 or cats.count(best[0]) > cats.count(best[1])) else None
    return _guess_cache[key]


def format_rule(cat, rate, starts, ends):
    when = f" {starts}..{ends}" if starts else f" {ends}" if ends else ""
    return f"{cat} {rate:g}{when}"


def rule_label(cat, rate, starts, ends, notes=""):
    return format_rule(cat, rate, starts, ends) + (f" ({notes})" if notes else "")


def active(starts, ends, today):
    return (starts is None or starts <= today) and (ends is None or today <= ends)


def rank(cards, rules, category, today, amount=None, offers=(), noted=None):
    """cards [(id, name, base_rate, point_value)], rules [(card_id, category, rate, starts, ends[, notes])],
    offers [(card_id, spend, back, back_pct, cap, ...)] live card offers for this store (extra items ride along),
    noted {card_id: rate} "didn't earn it here" notes for this store
    -> [(value, name, rate, matched_category, notes, card_id, credit, offer, skipped)] best first.
    value = % back without `amount`; with it, dollars back on `amount` incl. the best offer whose minimum it meets.
    skipped = the special rate a note took away (the card then counts at its base rate); a note about another rate is ignored."""
    best = {}
    for cid, cat, rate, starts, ends, *note in rules:
        if cat == category and active(starts, ends, today) and rate > best.get(cid, (0, ""))[0]:
            best[cid] = (rate, note[0] if note else "")
    out = []
    for cid, name, base, pv in cards:
        rate, note = best.get(cid, (None, ""))
        skipped = rate if rate is not None and (noted or {}).get(cid) == rate else None
        if skipped:
            rate, note = None, ""
        r = base if rate is None else rate
        credit, offer = 0, None
        for o in offers if amount else ():
            ocid, spend, back, pct, cap = o[:5]
            if ocid == cid and back is not None and amount >= (spend or 0):
                got = min(amount * back / 100, cap or float("inf")) if pct else back
                if got > credit:
                    credit, offer = got, o
        out.append((round(amount * r * pv + credit, 2) if amount else round(r * pv * 100, 2), name, r, rate is not None,
                    note, cid, credit, offer, skipped))
    return sorted(out, key=lambda r: -r[0])


def rss_items(raw, site, keep_text=False):
    """RSS bytes -> [(title, link, text, YYYY-MM-DD)], only links on the feed's own site."""
    items = []
    for i in ET.fromstring(raw).iter("item"):
        try:
            when = parsedate_to_datetime(i.findtext("pubDate", "")).date().isoformat()
        except (TypeError, ValueError):
            when = ""
        text = i.findtext("{http://purl.org/rss/1.0/modules/content/}encoded", "") if keep_text else ""
        items.append((i.findtext("title", "").strip(), i.findtext("link", "").strip(), text, when))
    return [i for i in items if i[1].startswith(site)]


def feed(url, keep_text=False, checked=False):
    """[(title, link, text, date)] from a blog's RSS feed, cached an hour. None if unreadable (retried after 10 min).
    The post text is only kept when asked for: a search feed can be over a megabyte."""
    hit = _feed_cache.get(url)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    try:  # checked: an address someone typed (their own blog), so public https only, redirects too
        req = urllib.request.Request(public_https(url) if checked else url, headers={"User-Agent": "Mozilla/5.0 (card-picker)"})
        try:
            with (urllib.request.build_opener(_CheckedRedirect).open(req, timeout=8) if checked else urllib.request.urlopen(req, timeout=8)) as r:
                raw = r.read()
        except urllib.error.HTTPError as ex:  # some blogs (One Mile at a Time) send their search feed with status 404
            if ex.code != 404 or "xml" not in (ex.headers.get("Content-Type") or ""):
                raise
            raw = ex.read()
        items = rss_items(raw, "{0.scheme}://{0.netloc}/".format(urllib.parse.urlsplit(url)), keep_text)
    except Exception as ex:  # a dead feed only hides a panel
        print("feed failed:", url, ex, file=sys.stderr, flush=True)
        # remembered, so a slow site doesn't cost 8s on every look
        _feed_cache[url] = (time.time() - 3000, None)
        return None
    _feed_cache[url] = (time.time(), items)
    return items


ISSUERS = ("american express", "amex", "bank of america", "capital one", "chase", "citi", "u.s. bank", "us bank", "wells fargo")


def card_term(name):
    """Words to search the blogs for a card: its name without the bank and filler words
    ('Chase Sapphire Preferred' -> 'sapphire preferred'). Discover stays: 'it cash back' finds nothing."""
    t = " " + re.sub(r"[^a-z0-9.+ ]", " ", name.lower()) + " "
    for w in (*ISSUERS, "credit", "card", "from", "the"):
        t = t.replace(f" {w} ", " ")
    return " ".join(t.split()) or name.lower()


def pick_posts(items, term, today, n=8):
    """[(title, link, date, blog)] -> the n to show: from the last year, the words in the title first, then newest."""
    floor = (date.fromisoformat(today) - timedelta(days=365)).isoformat()
    words = term.lower().split()
    fresh = {p[1]: p for p in items if p[2] >= floor}.values()  # one per link
    return sorted(fresh, key=lambda p: (all(w in p[0].lower() for w in words), p[2]), reverse=True)[:n]


# a post title about getting a card (welcome/sign-up bonus, referrals), not about using one
BONUS_POST = re.compile(r"sign[- ]?up|welcome (?:bonus|offer)|elevated|referral|\b\d{2,3}k\b|\b\d{2,3},000 (?:points|miles)|"
                        r"\bbonus (?:points|miles)\b|card bonus|\bnew cardmembers?\b|best (?:ever )?offer|"
                        r"\$\d{3,}(?:,\d{3})? (?:bonus|offer)\b|card review\b|\bbonus for\b|"
                        r"\$\d+ for (?:american express|amex|bank of america|capital one|chase|citi|u\.?s\.? bank|wells fargo)\b", re.I)


# a post title that is a deal you can use (a % or $ amount, Nx, an offer), not a roundup, review or ended deal
DEAL_POST = re.compile(r"\d\s*%|\$\d|\b\d+(?:\.\d+)?x\b|\boffers?\b|\bdeals?\b|cash ?back|statement credit|\bbogo\b|\bfree\b", re.I)
NOT_DEAL = re.compile(r"\[expired\]|\bexpired\b|best posts|best current|\bweek(?:ly)? (?:recap|review)|checklist|\breview\b|"
                      r"\bguide\b|\bvs\.?\s|\bpodcast\b|\bquestions?\b|\bdiscussion\b|\bthoughts\b|\bmy (?:take|experience)\b", re.I)
GENERIC = {"card", "cash", "back", "rewards", "preferred", "plus", "visa", "world", "signature", "everyday", "business",
           "elite", "points", "miles"}


def deal_posts(found, term, card=False):
    """Search hits -> only titles that name the store or card (a distinctive word of `term`) and read as a deal you can
    use; with `card` (you hold it) sign-up bonus posts go too. The blogs' search matches whole posts, hence this."""
    words = [w for w in term.lower().split() if len(w) >= 4 and w not in GENERIC] or term.lower().split()
    return [p for p in found if any(re.search(rf"\b{re.escape(w)}\b", p[0].lower()) for w in words)
            and DEAL_POST.search(p[0]) and not NOT_DEAL.search(p[0]) and not (card and BONUS_POST.search(p[0]))]


def title_ended(title, posted, today):
    """A deal title's own last day, "(11/1 – 11/7)" or "(11/14 Only)", is before `today` (YYYY-MM-DD). Year from the post date."""
    m = re.search(r"(\d{1,2})/(\d{1,2})(?:/\d{2,4})?(?: only)?\)", title, re.I)
    if not m or not posted:
        return False
    try:
        end = date(int(posted[:4]), int(m[1]), int(m[2]))
    except ValueError:
        return False
    if end.month < int(posted[5:7]):  # posted in December about a January end
        end = end.replace(year=end.year + 1)
    return end.isoformat() < today


def posts(term, n=8, sources=None):
    """Search the blogs (`sources`: name -> address, default every blog in SOURCES) at once ->
    ([(title, link, date, blog)], [blogs that didn't answer])."""
    term, sources = " ".join(term.split())[:80], SOURCES if sources is None else sources
    if not sources:
        return [], []

    def one(blog):
        got = feed(sources[blog] + "?" + urllib.parse.urlencode({"s": term, "feed": "rss2"}), checked=blog not in SOURCES)
        return None if got is None else [(t, l, d, blog) for t, l, _, d in got]
    with concurrent.futures.ThreadPoolExecutor(len(sources)) as pool:
        got = dict(zip(sources, pool.map(one, sources)))
    return (pick_posts([p for r in got.values() if r for p in r], term, date.today().isoformat(), n),
            [blog for blog, r in got.items() if r is None])


def quarter_bounds(q, year):
    m = 3 * (q - 1) + 1
    end = date(year + 1, 1, 1) if q == 4 else date(year, m + 3, 1)
    return date(year, m, 1).isoformat(), date.fromordinal(end.toordinal() - 1).isoformat()


def ask_llm(post_text, cards, categories):
    """Ask an OpenAI-compatible chat API to turn the roundup post into rules. Returns parsed JSON."""
    prompt = (
        "From this Doctor of Credit post, list the bonus categories for ONLY these cards: "
        f"{json.dumps(cards)}.\nUse these category names when one fits: {json.dumps(categories)}; "
        "otherwise a short lowercase name.\nReply with JSON only: "
        '{"rules":[{"card":"<exact name from the list>","category":"...","rate":5,'
        '"starts":"YYYY-MM-DD","ends":"YYYY-MM-DD"}]}. Rate is the total % back or points per $ '
        "in that category for the quarter. Skip cards the post doesn't cover.\n\nPOST:\n" + post_text)
    return llm_json(prompt)


def json_in(text):
    """The JSON object in a model reply, even when wrapped in ```json fences or a sentence."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise ValueError("no JSON in the reply")
    return json.loads(m[0])


AI = threading.local()  # .on = False while a request runs for a login who turned AI off in Settings


def llm_json(prompt):
    """Chat call to the OpenAI-compatible API in .env, answer parsed as JSON. With several models in
    LLM_MODEL, the next one is tried when one is rate-limited, gone, or replies with unusable JSON."""
    if not getattr(AI, "on", True):
        raise ValueError("AI is off in Settings, so nothing was sent to it")
    models = [m.strip() for m in LLM_MODEL.split(",") if m.strip()]
    if not (LLM_BASE_URL and models):
        raise ValueError("set LLM_BASE_URL and LLM_MODEL in .env first")
    errors = []
    for model in models:
        body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}],
                           "response_format": {"type": "json_object"}, "temperature": 0}).encode()
        req = urllib.request.Request(LLM_BASE_URL + "/chat/completions", data=body, headers={
            "Content-Type": "application/json", "Authorization": f"Bearer {LLM_API_KEY}",
            "User-Agent": "card-picker/1.0"})  # Groq's Cloudflare rejects urllib's default agent (error 1010)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                reply = json.loads(r.read())
            answer = json_in(reply["choices"][0]["message"]["content"])
        except Exception as ex:
            errors.append(f"{model}: {ex}")
            print("LLM model failed, trying next:", errors[-1], file=sys.stderr, flush=True)
            continue
        print("LLM answered by", reply.get("model", model), flush=True)  # openrouter/free reports the real model
        return answer
    raise ValueError("every model failed: " + "; ".join(errors))


def public_https(url):
    """Only fetch public https sites, never something on the LAN (checked again on every redirect)."""
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or not u.hostname:
        raise ValueError("use the page's https:// address")
    try:
        addrs = {i[4][0] for i in socket.getaddrinfo(u.hostname, 443)}
    except OSError:
        raise ValueError(f"can't find {u.hostname}")
    if not all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs):
        raise ValueError("that address isn't a public website")
    return url


class _CheckedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, public_https(newurl))


def page_text(url, limit=20000, lines=False):
    """A page's text. With `lines`: only its first <article> when it has one, and paragraph breaks kept (for reading)."""
    req = urllib.request.Request(public_https(url), headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"})
    try:
        with urllib.request.build_opener(_CheckedRedirect).open(req, timeout=15) as r:
            raw = r.read(8_000_000).decode(r.headers.get_content_charset() or "utf-8", "replace")
    except ValueError:
        raise
    except Exception as ex:
        raise ValueError(f"couldn't open that page ({ex})")
    raw = re.sub(r"<(script|style|noscript|svg)\b.*?</\1>", " ", raw, flags=re.S | re.I)
    if lines:
        art = re.search(r"<article\b.*?</article>", raw, flags=re.S | re.I)
        raw = re.sub(r"<(?:br|/p|/li|/h[1-6]|/tr|/div)\b[^>]*>", "\n", art.group(0) if art else raw, flags=re.I)
        text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
        return re.sub(r"\s*\n\s*", "\n", re.sub(r"[^\S\n]+", " ", text)).strip()[:limit]
    # limit ~5k tokens: under Groq's free 8k tokens/minute (Chase/Amex/Discover rates sit in the first ~7k chars).
    # Quote checks send nothing to an LLM, so they read the whole page (Bank of America's rates are past 20k).
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw))).strip()[:limit]


RATE_TEXT = re.compile(r"\b\d+(?:\.\d+)?\s*(?:x\b|%|points?\b|miles?\b)", re.I)


def norm(t):
    """Compare page text and quotes ignoring case, punctuation, symbols and spacing; "5X miles" reads as "5 miles"."""
    t = re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)x\b", r"\1", t.lower())
    return " ".join(re.findall(r"\$?[a-z0-9]+(?:\.\d+)?%?", t))  # keeps 1.5% and $50k, drops full stops


def evidence(quote, rate, text):
    """(quote, ok): ok only if the quote mentions the rate's number and is on the page word for word,
    or at least its first six words are (models often reword the tail of a long sentence)."""
    quote = str(quote or "").strip()[:200]
    number = re.compile(rf"(?<![\d.]){re.escape(f'{rate:g}')}(?![\d])")
    q, page = norm(quote), norm(text)
    head = " ".join(q.split()[:6])
    ok = len(q) >= 6 and number.search(q) and (q in page or (len(q.split()) >= 6 and number.search(head) and head in page))
    return quote, bool(ok)


def blog_page(url):
    """A public web page (a blog post, a store's deal page) -> its text with paragraph breaks. page_text() refuses
    non-https and private addresses, also after redirects."""
    return page_text(url, 100000, lines=True)


OFFER_PROMPT = """List the card-linked offers or deals the text below describes that are still running today. Reply with JSON only:
{"offers": [{"merchant": "<store or brand>", "deal": "<the deal in under 15 words, e.g. Spend $50, get $10 back>",
"ends": "<last day as YYYY-MM-DD, or null if the text gives none>", "quote": "<exact words from the text that state the deal>"}]}
Use only what the text says. Today is TODAY.
Blog posts often repeat one deal with dated updates and a deal history: give only the newest round of each store's deal,
and leave out any whose last day is before today. One entry per store.CARD"""


def read_offers(text, card=""):
    """Text from a blog post -> [(merchant, deal, ends, (quote, found_in_text))] read by the LLM. Nothing is saved here.
    With `card` (the card the person came from) that bank's version of a deal is asked for. Offers that already ended are
    dropped and only the first per store is kept (posts repeat a deal's past rounds); an unreadable end date is left empty."""
    hint = f"\nThe reader holds the {card} card: when banks differ, give that bank's version." if card else ""
    answer = llm_json(OFFER_PROMPT.replace("TODAY", date.today().isoformat()).replace("CARD", hint) + "\n\nTEXT:\n" + text[:20000])
    out, seen = [], set()
    for o in (answer.get("offers") if isinstance(answer, dict) else None) or []:
        if not isinstance(o, dict):
            continue
        merchant, deal = (" ".join(str(o.get(k) or "").split()) for k in ("merchant", "deal"))
        try:
            ends = iso(str(o.get("ends")))
        except ValueError:
            ends = ""
        quote = " ".join(str(o.get("quote") or "").split())[:200]
        if merchant and deal and merchant.lower() not in seen and (not ends or ends >= date.today().isoformat()):
            seen.add(merchant.lower())
            out.append((merchant[:80], deal[:160], ends, (quote, len(norm(quote)) >= 6 and norm(quote) in norm(text))))
    return out[:20]


def read_page(url, text, offer):
    """A blog post's text on our own page, so a selection in it can be sent back with "Fill offer from this"."""
    hidden = "".join(f'<input type="hidden" name="{k}" value="{e(v)}">' for k, v in {**offer, "url": url}.items())
    return (f'<h1>Read the page</h1><p class="muted"><a href="{e(url)}" rel="noopener noreferrer" target="_blank">Open the original</a></p>'
            f'<form method="post" action="/offers/fill" id="fill" class="sticky">{hidden}<input type="hidden" name="text">'
            '<button>Fill offer from this</button> <span class="muted" id="picked" aria-live="polite">Select the lines about the '
            'offer first. With nothing selected, the whole post is read.</span></form>'
            f'<article class="read">{e(text)}</article>')


def offer_choices(found, offer):
    """Offers read from a post -> a list, each with "Use this" opening the Add-an-offer form filled in."""
    if not found:
        return ('<h1>No offer found</h1><p>The AI found no offer in that text. Go back, select the lines about the offer, '
                'and try again.</p>')
    li = []
    for merchant, deal, ends, check in found:
        pre = {"card": offer.get("card", ""), "merchant": merchant, "deal": deal, "ends": ends}
        li.append(f'<li><b>{e(merchant)}</b>: {e(deal)}<br><span class="muted">{"ends " + e(ends) if ends else "no end date found: set it on the form"}'
                  f'</span>{check_line(check)}<a href="/offers?{e(urllib.parse.urlencode(pre))}#add" role="button" class="small">Use this</a></li>')
    return ('<h1>Offers in that text</h1><p class="muted">Read by AI. ✓ = its words are in the text. Check the store, deal and end date '
            'on the form before you add it.</p><ul class="posts">' + "".join(li) + "</ul>")


CARD_TEMPLATE = """{
  "name": "<card name as the bank writes it>",
  "source_url": "<https address of the page you read>",
  "base_rate": <number: points per $ or % back on everything else>,
  "base_quote": "<exact words from the page that state the base rate>",
  "point_value": <dollars one point is worth: 0.01 for cash back; null if unknown>,
  "categories": [
    {
      "category": "<a category name from the list>",
      "rate": <number: total points per $ or % back in this category>,
      "starts": "<YYYY-MM-DD: only for a limited-time rate, otherwise leave out>",
      "ends": "<YYYY-MM-DD: only for a limited-time rate, otherwise leave out>",
      "notes": "<conditions: e.g. only when booked through the bank's travel site, spending cap, activation, exclusions; empty if none>",
      "quote": "<exact words from the page that state this rate>"
    }
  ],
  "rotating": <true if the bonus categories change every quarter (you activate each one), else false>,
  "doc_tag": "",
  "notes": "<anything that applies to the whole card; empty if none>"
}"""
# A made-up card: shows the shape only
CARD_EXAMPLE = {
    "name": "Example Bank Everyday Card", "source_url": "https://www.example.com/cards/everyday",
    "base_rate": 1, "base_quote": "1% cash back on all other purchases", "point_value": 0.01,
    "categories": [{"category": "dining", "rate": 3, "notes": "", "quote": "3% cash back at restaurants"},
                   {"category": "hotels", "rate": 5, "notes": "only when booked through Example Travel",
                    "quote": "5% cash back on hotels booked through Example Travel"}],
    "rotating": False, "doc_tag": "", "notes": "3% dining on up to $6,000 a year, then 1%"}


def card_prompt(categories):
    """The instructions for filling CARD_TEMPLATE, shared by the import and the copy-able chatbot prompt."""
    return ("Read the credit card page and fill in this JSON template with the card's CURRENT everyday "
            "earning rates.\n\nTEMPLATE:\n" + CARD_TEMPLATE
            + "\n\nEXAMPLE (a made-up card, only to show the shape):\n" + json.dumps(CARD_EXAMPLE)
            + "\n\nRules:\n"
            f"- category: use one of these names when one fits: {json.dumps(categories)}; otherwise a short lowercase name.\n"
            "- One entry per category. If a rate only applies through the bank's travel site, app, or with a cap or "
            "activation, say so in that category's notes.\n"
            "- quote and base_quote: copy the exact words from the page, under 120 characters.\n"
            "- Skip sign-up bonuses and intro offers.\n"
            "- Reply with the JSON only: real numbers, no placeholders, no comments.")


def import_card(url, categories):
    """Read a card's web page with the LLM -> form prefill dict + a note. Nothing is saved here."""
    text = page_text(url)
    if not RATE_TEXT.search(text):
        raise ValueError("couldn't find any rates in that page's text. It may load them with JavaScript, or it "
                         "isn't the card's own page. Try the bank's card page or its 'rewards details' page.")
    answer = llm_json(card_prompt(categories) + f"\n\nsource_url is {url}.\n\nPAGE:\n" + text)
    return card_prefill(answer, url, text, "import")


def paste_card(raw, source="paste"):
    """Card JSON pasted by you (written by any AI or by hand) -> the same prefill and checks as an import.
    With a source_url the page is fetched and every quote checked against it."""
    try:
        answer = json.loads(raw)
    except json.JSONDecodeError as ex:
        raise ValueError(f"that isn't valid JSON: line {ex.lineno}, column {ex.colno}: {ex.msg}")
    if isinstance(answer, list) and len(answer) == 1:
        answer = answer[0]
    if not isinstance(answer, dict):
        raise ValueError("paste one card: a single { ... } object in the card format")
    url, text = str(answer.get("source_url") or "").strip(), ""
    if url:
        try:
            text = page_text(url, None)
        except ValueError as ex:  # still usable, just unchecked
            print("paste: source page unreadable:", ex, file=sys.stderr, flush=True)
            url = url if url.startswith("https://") else ""
    return card_prefill(answer, url, text, source)


def card_prefill(answer, url, text="", source="import"):
    """Validate a card in CARD_TEMPLATE's shape like form input; anything doubtful falls back to a default and is flagged.
    Quotes are checked against `text` (the source page); with no text they stay unchecked."""
    if not isinstance(answer, dict):
        raise ValueError("the card details weren't usable; try again or fill the form by hand")
    check = (lambda quote, rate: evidence(quote, rate, text)) if text else \
        (lambda quote, rate: (str(quote or "").strip()[:200], None))
    warn = []
    name = str(answer.get("name") or "").strip()[:80]
    try:
        base = number(str(answer.get("base_rate")), "base", 0, 100)
    except ValueError:
        base, _ = 1, warn.append("base rate not found, set to 1")
    base_check = check(answer.get("base_quote"), base)
    try:
        pv = number(str(answer.get("point_value")), "pv", 0.0001, 1)
    except ValueError:
        pv, _ = 0.01, warn.append("point value not on the page, set to 0.01 (cash)")
    rules = []
    for r in answer.get("categories") or answer.get("rules") or []:
        try:
            cat = canon(str(r["category"]))
            rate = number(str(r["rate"]), "rate", 0, 100)
            st, en = (iso(r["starts"]) if r.get("starts") else None), (iso(r["ends"]) if r.get("ends") else None)
        except (KeyError, TypeError, ValueError, AttributeError):
            warn.append(f"skipped an unreadable category: {str(r)[:60]}")
            continue
        if 0 < len(cat) <= 40:
            rules.append((cat, rate, st, en, " ".join(str(r.get("notes") or "").split())[:200], check(r.get("quote"), rate)))
    tag = str(answer.get("doc_tag") or "").strip().lower()
    tag = tag if re.fullmatch(r"[a-z0-9-]{0,60}", tag) else ""
    host = urllib.parse.urlsplit(url).hostname if url else None
    if not text:
        note = (("From the card list. " if source == "catalog" else "Pasted card. ") + (f"Couldn't read {host}, so " if host else "No source_url, so ")
                + "nothing could be checked against a page: check every value before saving.")
    else:
        unproven = sum(r[5][1] is False for r in rules) + (base_check[1] is False)
        label = {"import": "Imported from", "catalog": "From the card list, checked against"}.get(source, "Pasted card, checked against")
        note = (f"{label} {host}. "
                + (f"{unproven} value(s) couldn't be matched to the page: check those (⚠) before saving."
                   if unproven else "Every rate was found in the page's own words (✓). Still check caps and exclusions."))
    notes = str(answer.get("notes") or "").strip()[:300]
    note += (" Page notes: " + notes if notes else "") + ("" if not warn else " (" + "; ".join(warn) + ")")
    return {"name": name, "base": f"{base:g}", "pv": f"{pv:g}", "rules": rules, "tag": tag, "base_check": base_check,
            "rotating": answer.get("rotating") is True, "source": source, "source_url": url,
            "checked": date.today().isoformat() if text else "", "checked_url": url if text else "",
            "heading": {"import": "Check imported card", "catalog": "Check this card"}.get(source, "Check pasted card")}, note


OPENCARDS = "https://raw.githubusercontent.com/thedavidweng/opencard-db/main/exports/cards-all.json"
_open = [0, None]  # when fetched, {id: card}


def opencards():
    """US cards from opencard-db (github.com/thedavidweng/opencard-db, data CC BY 4.0) by id, fetched once a day.
    A failed fetch keeps the last good copy and is retried after 10 minutes; None if there never was one."""
    if time.time() - _open[0] > 86400:
        try:
            req = urllib.request.Request(OPENCARDS, headers={"User-Agent": "card-picker/1.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                cards = json.load(r)
            _open[:] = time.time(), {c["id"]: c for c in cards if c.get("country") == "us" and c.get("name") and c.get("id")
                                     and c.get("status") != "discontinued" and str(c.get("official_url")).startswith("https://")}
        except Exception as ex:
            print("opencard-db failed:", ex, file=sys.stderr, flush=True)
            _open[0] = time.time() - 86400 + 600
    return _open[1]


def open_card(c, cats):
    """An opencard-db entry -> (a card in CARD_TEMPLATE's shape, without quotes; its annual fee and welcome offer in words).
    shortcut: a label becomes the longest known category or alias named in it, else the label itself. Wrong for a label
    naming two categories, so these rates are shown unchecked and only used when the bank's page can't be read."""
    name, issuer = re.sub("[®™℠]", "", str(c["name"])).strip(), str(c.get("issuer") or "")
    if issuer.lower() not in name.lower():  # the bank in the name picks the card's colours and its bank's offers
        name = f"{issuer} {name}"
    known = {**{k: k for k in cats}, **ALIASES}

    def rule(r):
        label = " ".join(str(r.get("label") or "").split())
        low = " " + re.sub(r"[^a-z&]+", " ", label.lower()) + " "
        low = re.split(" (?:excluding|except|other than|not including) ", low)[0] + " "  # "groceries (excluding wholesale clubs)"
        hit = max((k for k in known if f" {k} " in low), key=len, default="")
        cap = r.get("cap") if isinstance(r.get("cap"), dict) else {}
        limit = f"; up to ${cap['amount']:,} a {str(cap.get('period') or 'period').replace('_', ' ')}" \
            if isinstance(cap.get("amount"), (int, float)) else ""
        return {"category": known[hit] if hit else label[:40], "rate": r.get("points_per_dollar"), "notes": label + limit}

    rw = c.get("rewards") if isinstance(c.get("rewards"), dict) else {}
    card = {"name": name[:80], "source_url": c["official_url"], "base_rate": (rw.get("base_rate") or {}).get("points_per_dollar"),
            "point_value": 0.01 if rw.get("rate_type") == "cashback_percent" else None,
            "categories": [rule(r) for r in rw.get("categories") or [] if isinstance(r, dict)]}
    fee, bonus = c.get("annual_fee") or {}, c.get("signup_bonus") or {}
    facts = []
    if isinstance(fee.get("amount"), (int, float)):
        first = fee.get("first_year")
        facts.append(f"Annual fee ${fee['amount']:g}"
                     + (f" (${first:g} the first year)" if isinstance(first, (int, float)) and first != fee["amount"] else ""))
    if bonus.get("description"):
        facts.append(f"Welcome offer{' as of ' + str(bonus['as_of']) if bonus.get('as_of') else ''}: {str(bonus['description'])[:180]}")
    return card, " · ".join(facts)[:300]


def open_labels():
    """'Card name · Bank' -> opencard-db entry, for the type-then-pick box."""
    return {f'{re.sub("[®™℠]", "", str(c["name"])).strip()} · {c.get("issuer") or "Other"}': c for c in (opencards() or {}).values()}


def open_matches(typed, hits):
    """Several (or no) opencard-db cards for what was typed -> a page to tap the right one on."""
    if not hits:
        return (f'<h1>No card matches “{e(typed)}”</h1><p>Try fewer or other words, e.g. “sapphire” or “blue cash”. '
                'Card not in the list? Add it from its web page on the <a href="/cards">Cards</a> screen.</p>' + open_picker())
    return (f'<h1>Which card?</h1><p class="muted">{len(hits)} cards match “{e(typed)}”.</p><form method="post" action="/cards/open">'
            + "".join(f'<p><button class="quiet" name="card" value="{e(l)}">{e(l)}</button></p>' for l in hits[:40])
            + ("<p class=muted>Only the first 40 are shown: type more of the name.</p>" if len(hits) > 40 else "") + "</form>")


def open_diffs(prefill, card, cats):
    """Where opencard-db's rates differ from those read off the bank's page -> ' opencard-db differs, …' or ''.
    Only categories the app knows are compared; a label it couldn't place would be noise."""
    page, ours = {}, {}
    for r in prefill["rules"]:
        page[r[0]] = max(page.get(r[0], 0), r[1])
    for r in card["categories"]:
        if r["category"] in cats and isinstance(r["rate"], (int, float)):
            ours[r["category"]] = max(ours.get(r["category"], 0), r["rate"])
    out = [f"{c} {x:g}x (page {page[c]:g}x)" if c in page else f"{c} {x:g}x (not on the page)"
           for c, x in ours.items() if page.get(c) != x]
    b = card.get("base_rate")
    if isinstance(b, (int, float)) and b != float(prefill["base"]):
        out.insert(0, f"base {b:g}x (page {prefill['base']}x)")
    return " opencard-db differs, check these: " + "; ".join(out) + "." if out else ""


def card_state(con, cid):
    """What a card looks like for history: base, point value, tag and its rule lines."""
    row = con.execute("select base_rate, point_value, doc_tag, rotating from cards where id = ?", (cid,)).fetchone()
    if not row:
        return None
    rules = sorted(rule_label(*r) for r in con.execute(
        "select category, rate, starts, ends, notes from rules where card_id = ?", (cid,)))
    return {"base": row[0], "pv": row[1], "tag": row[2], "rotating": bool(row[3]), "rules": rules}


def card_changes(before, after):
    """Human-readable differences between two card_state()s."""
    if before is None:
        return ["created: base " + f"{after['base']:g}x"] + ["+ " + r for r in after["rules"]]
    out = [f"{label} {before[k]:g} → {after[k]:g}" for k, label in (("base", "base"), ("pv", "point value"))
           if before[k] != after[k]]
    if before["tag"] != after["tag"]:
        out.append(f"Doctor of Credit tag '{before['tag']}' → '{after['tag']}'")
    if before.get("rotating") != after.get("rotating"):
        out.append("rotating categories " + ("on" if after.get("rotating") else "off"))
    gone = [r for r in before["rules"] if r not in after["rules"]]
    new = [r for r in after["rules"] if r not in before["rules"]]
    undated = lambda r: (m := re.match(r"(\D+) (\d+(?:\.\d+)?)(.*)$", r)) and m[3][:2] in ("", " (") and m
    for r in gone[:]:  # an undated rate replaced in the same category reads as one change, the old rate kept in History
        m = undated(r)
        n = m and next((n for x in new if (n := undated(x)) and n[1] == m[1]), None)
        if n:
            gone.remove(r), new.remove(n[0])
            out.append(f"{m[1]} {m[2]}x → {n[2]}x (old rate ended {date.today().isoformat()})")
    return out + ["− " + r for r in gone] + ["+ " + r for r in new]


def log_change(con, cid, card_name, action, who, source, url="", changes=()):
    con.execute("insert into card_history(card_id, card_name, at, action, source, url, changes) values (?,?,?,?,?,?,?)",
                (cid, card_name, datetime.now().isoformat(sep=" ", timespec="minutes"), action,
                 f"{source} by {who}", url, "; ".join(changes)))


def card_json(con, cid):
    """A saved card in CARD_TEMPLATE's shape (export, backup, or to hand to an AI for updating)."""
    name, base, pv, tag, rot, url, base_quote = con.execute(
        "select name, base_rate, point_value, doc_tag, rotating, source_url, base_quote from cards where id = ?", (cid,)).fetchone()
    cats = [{"category": c, "rate": r, **({"starts": st} if st else {}), **({"ends": en} if en else {}),
             **({"notes": nt} if nt else {}), **({"quote": q} if q else {})}
            for c, r, st, en, nt, q in con.execute("select category, rate, starts, ends, notes, quote from rules "
                                                   "where card_id = ? order by category, starts", (cid,))]
    return {"name": name, "source_url": url, "base_rate": base, **({"base_quote": base_quote} if base_quote else {}),
            "point_value": pv, "categories": cats, "rotating": bool(rot), "doc_tag": tag}


def verify_card(cid):
    """Read a card's page again and check each saved rate's words against it -> (checked, not found, [newly not found]).
    (0, 0, []) without fetching when the card has no page address or no saved words. ValueError when the page can't be used."""
    with db() as con:
        card = con.execute("select source_url, base_rate, base_quote, base_ok from cards where id = ?", (cid,)).fetchone()
        rules = con.execute("select rowid, category, rate, quote, ok from rules where card_id = ? and quote != '' "
                            "and coalesce(ok, -1) != 2", (cid,)).fetchall()  # 2: you checked it yourself
        if card and card[3] == 2:
            card = (*card[:2], "", 2)
    if not card or not card[0] or not (card[2] or rules):
        return 0, 0, []
    url, base, base_quote, base_ok = card
    text = page_text(url, None)  # outside the connection: this takes seconds
    if not RATE_TEXT.search(text):
        raise ValueError("its page shows no rates right now")
    bad, new = 0, []
    with db() as con:  # each update names the values it checked, so a save made meanwhile is not overwritten
        if base_quote:
            ok = evidence(base_quote, base, text)[1]
            bad += not ok
            new += [f"base {base:g}"] if not ok and base_ok != 0 else []
            con.execute("update cards set base_ok = ? where id = ? and base_quote = ? and base_rate = ?", (int(ok), cid, base_quote, base))
        for rowid, cat, rate, quote, was in rules:
            ok = evidence(quote, rate, text)[1]
            bad += not ok
            new += [f"{cat} {rate:g}"] if not ok and was != 0 else []
            con.execute("update rules set ok = ? where rowid = ? and card_id = ? and quote = ? and rate = ?", (int(ok), rowid, cid, quote, rate))
        con.execute("update cards set checked = ? where id = ? and source_url = ?", (date.today().isoformat(), cid, url))
    return bool(base_quote) + len(rules), bad, new


def check_cards(cards):
    """Check these [(id, name)] against their pages, four at a time -> one sentence per card."""
    def one(card):
        try:
            n, bad, _ = verify_card(card[0])
        except ValueError as ex:
            return f"{card[1]}: couldn't check ({ex})."
        if not n:
            return f"{card[1]}: no page words saved to check. Open it and press “Read the page again with AI”."
        return f"{card[1]}: {bad} of {n} rates not found on its page (⚠)." if bad else f"{card[1]}: all {n} rates found on its page (✓)."
    if not cards:
        return "No card has a page address yet. Add it on the card's edit page."
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        return " ".join(pool.map(one, cards))


def reread(con, cid, prefill):
    """Make a fresh read of a saved card's page safe to save over that card: your name, point value, tag, rotating tick,
    search words and dated rates are kept (a card's page doesn't list a quarter). Returns what differs, in words."""
    name, pv, tag, rot, news, facts = con.execute(
        "select name, point_value, doc_tag, rotating, news_term, facts from cards where id = ?", (cid,)).fetchone()
    saved = con.execute("select category, rate, starts, ends, notes, quote, ok from rules where card_id = ?", (cid,)).fetchall()
    was = {(c, r) for c, r, st, en, *_ in saved if not st and not en}
    now = {(r[0], r[1]) for r in prefill["rules"] if not r[2] and not r[3]}
    prefill["rules"] += [(c, r, st, en, nt, (q, None if ok is None else bool(ok))) for c, r, st, en, nt, q, ok in saved if st or en]
    prefill.update(name=name, pv=f"{pv:g}", tag=tag, rotating=bool(rot), news=news, facts=facts, id=cid, heading=f"Check {name} again")
    diff = [f"+ {c} {r:g}" for c, r in sorted(now - was)] + [f"− {c} {r:g}" for c, r in sorted(was - now)]
    return ("The page differs from what you saved: " + "; ".join(diff) + "." if diff else "The page has the same rates you saved.")


STALE = "rates not checked"  # prefix of needs_look()'s stale line: cards_page puts "Still right" on it


def stale(checked, looked, today):
    """The stale line for a card whose rates were last checked or confirmed ("Still right") over 90 days ago, else ''."""
    last = max(checked, looked)
    if last and last >= (date.fromisoformat(today) - timedelta(days=90)).isoformat():
        return ""
    return f"{STALE} since {last}" if last else f"{STALE} yet"


def needs_look(con, me, today):
    """My cards that want attention -> [(id, name, what)]."""
    out = []
    for cid, name, url, base_ok, rot, checked, looked in con.execute(
            "select id, name, source_url, base_ok, rotating, checked, looked from cards where owner = ? order by name", (me,)).fetchall():
        rules = con.execute("select ok, starts, ends from rules where card_id = ?", (cid,)).fetchall()
        bad = (base_ok == 0) + sum(ok == 0 for ok, _, _ in rules)
        what = [f"{bad} rate(s) not found on its page" if bad else "",
                "" if url else "no page address, so its rates can't be checked",
                "a dated rate has ended: remove or renew it" if any(en and en < today for _, _, en in rules) else "",
                "no category for this quarter yet" if rot and not any(st and active(st, en, today) for _, st, en in rules) else "",
                stale(checked, looked, today)]
        out += [(cid, name, w) for w in what if w]
    return out


def card_status(url, checked, oks):
    """(badge class, words) for a card: its page address, the last check's date and each saved rate's result."""
    bad = sum(o == 0 for o in oks)
    if not url:
        return "", "no page address"
    if bad:
        return "warn", f"⚠ {bad} not found on its page"
    return ("ok", f"✓ checked {checked}") if checked and oks and all(o in (1, 2) for o in oks) else ("", "not checked yet")


def check_proposals(answer, cards, q_start, q_end):
    """Keep only well-formed rules for known cards inside the quarter. cards {lower name: [ids]}.
    The model's output is untrusted, same as form input."""
    keep = []
    for r in answer.get("rules", []) if isinstance(answer, dict) else []:
        try:
            ids = cards[str(r["card"]).strip().lower()]
            cat = canon(str(r["category"]))
            rate = number(str(r["rate"]), "rate", 0, 100)
            starts, ends = max(iso(r.get("starts") or q_start), q_start), min(iso(r.get("ends") or q_end), q_end)
            if not 0 < len(cat) <= 40 or starts > ends:
                raise ValueError(cat)
        except (KeyError, TypeError, ValueError) as ex:
            print("dropped model rule:", r, ex, file=sys.stderr, flush=True)
            continue
        keep += [(cid, cat, rate, starts, ends) for cid in ids]
    return keep


def check_roundup():
    """Find the newest quarterly roundup and turn it into proposals. Returns a status line."""
    items = feed(ROUNDUP_FEED, True)
    if items is None:
        return "Couldn't read Doctor of Credit."
    today = date.today().isoformat()
    for title, link, content, _ in items:
        m = ROUNDUP_TITLE.search(title)
        if not m:
            continue
        q_start, q_end = quarter_bounds(int(m[1]), int(m[2]))
        if q_end < today:
            return "No roundup for the current or next quarter yet."
        with db() as con:
            if not con.execute("select 1 from cards where rotating = 1").fetchone():
                return "No card is marked 'rotating categories' (tick it on the card's form)."
            # only cards this roundup hasn't seen: ones added (or people who joined) after the last check
            new = [(i, n) for i, n, owner in con.execute("select id, name, owner from cards where rotating = 1 and id not in "
                   "(select card_id from roundup_cards where link = ?)", (link,)).fetchall()
                   if (p := prefs(con, owner))["roundup"] and p["ai"]]
            cats = all_categories(con)
        if not new:
            return f"Already checked: {title}"
        cards = {}
        for i, n in new:
            cards.setdefault(n.lower(), []).append(i)
        names = sorted({n for _, n in new})
        if not (LLM_BASE_URL and LLM_MODEL):
            return f"Found {title}, but LLM_BASE_URL / LLM_MODEL aren't set in .env."
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(content)))[:30000]
        try:
            answer = ask_llm(text, names, cats)
        except Exception as ex:  # retried on the next check; nothing written
            print("LLM call failed:", ex, file=sys.stderr, flush=True)
            return f"Found {title}, but the LLM call failed: {ex}"
        rows = check_proposals(answer, cards, q_start, q_end)
        with db() as con:
            con.executemany("""insert into proposals(card_id, category, rate, starts, ends, post_title, post_link)
                values (?,?,?,?,?,?,?)""", [(*r, title, link) for r in rows])
            con.executemany("insert or ignore into roundup_cards values (?, ?)", [(link, i) for i, _ in new])
        return f"{title}: {len(rows)} change(s) to review."
    return "No quarterly roundup in the feed."


def nearby(lat, lon):
    """Named shops/restaurants within ~100 m, nearest first: [(name, category|None)]. None if lookup fails."""
    # without osm_tag, streets and houses crowd out shops (a CVS 70 m away was missed)
    url = PHOTON + "?" + urllib.parse.urlencode([("lat", lat), ("lon", lon), ("limit", 20), ("radius", 0.1),
                                                 ("osm_tag", "shop"), ("osm_tag", "amenity"), ("osm_tag", "tourism")])
    req = urllib.request.Request(url, headers={"User-Agent": "card-picker/1.0 (personal use)"})
    try:
        with urllib.request.urlopen(req, timeout=6) as r:
            features = json.loads(r.read())["features"]
    except Exception as ex:
        print("photon lookup failed:", ex, file=sys.stderr, flush=True)
        return None
    out = []
    for f in features:
        p = f.get("properties", {})
        if p.get("name") and p.get("osm_key") in ("shop", "amenity", "tourism"):
            if p.get("osm_key") == "shop" or p.get("osm_value") in PLACE_CATEGORY:
                out.append((p["name"], PLACE_CATEGORY.get(p.get("osm_value"))))
    return out


def vapid():
    """This server's push signing key, created on first use and kept in the data folder."""
    global _vapid
    if _vapid is None:
        if not os.path.exists(VAPID_FILE):
            v = Vapid02()
            v.generate_keys()
            v.save_key(VAPID_FILE)
            os.chmod(VAPID_FILE, 0o600)
        _vapid = Vapid02.from_file(VAPID_FILE)
    return _vapid


def vapid_public():
    raw = vapid().public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def push(title, body, url, users):
    """Notify these users' subscribed browsers. Drops subscriptions the push service says are gone.
    Returns how many got it."""
    with db() as con:
        subs = con.execute(f"select endpoint, info from push_subs where username in ({','.join('?' * len(users))})",
                           list(users)).fetchall()
    sent = 0
    for endpoint, info in subs:
        try:
            webpush(json.loads(info), json.dumps({"title": title, "body": body, "url": url}), vapid_private_key=vapid(),
                    vapid_claims={"sub": PUSH_CONTACT}, ttl=3 * 86400, timeout=10)  # ttl: phone may be offline a while
            sent += 1
        except Exception as ex:
            status = getattr(getattr(ex, "response", None), "status_code", None)
            if status in (404, 410):  # unsubscribed or expired
                with db() as con:
                    con.execute("delete from push_subs where endpoint = ?", (endpoint,))
            print("push failed:", endpoint[:60], status, ex, file=sys.stderr, flush=True)
    return sent


def notify_once(key, title, body, url, users):
    """Push to each user unless already sent to them. Not recorded when none of their devices got it,
    so a device subscribed later still gets it."""
    for user in users:
        with db() as con:
            if con.execute("select 1 from notified where key = ?", (f"{key}:{user}",)).fetchone():
                continue
        if push(title, body, url, [user]):
            with db() as con:
                con.execute("insert or ignore into notified values (?)", (f"{key}:{user}",))


def due_users(con, now, done):
    """{login: Settings} of everyone whose reminder hour (Settings) has come today and who hasn't had today's run
    (`done`: login -> day of their last run)."""
    today, out = now.date().isoformat(), {}
    for (u,) in con.execute("select owner from cards union select owner from stores union select username from push_subs"):
        p = prefs(con, u)
        if done.get(u) != today and now.hour >= p["remind_hour"]:
            out[u] = p
    return out


def wanted(due, users, kind):
    """The users who are due now and leave reminder `kind` (REMINDERS) on."""
    return [u for u in users if u in due and kind not in due[u]["remind_off"]]


def daily_reminders(today, due):
    soon = (date.fromisoformat(today) + timedelta(days=3)).isoformat()
    week_ago = (date.fromisoformat(today) - timedelta(days=7)).isoformat()
    with db() as con:
        ending = con.execute("""select o.id, o.card_id, o.store_id, c.name, o.merchant, o.deal, o.ends from offers o
            left join cards c on c.id = o.card_id where o.ends between ? and ?""", (today, soon)).fetchall()
        starting = con.execute("""select c.id, c.name, r.starts, group_concat(r.category || ' ' || printf('%g', r.rate) || 'x', ', ')
            from rules r join cards c on c.id = r.card_id where r.starts between ? and ?
            group by c.id, r.starts""", (week_ago, today)).fetchall()
        users = {cid: card_users(con, cid) for cid in {r[0] for r in starting}}
        offer_users = {r[0]: card_users(con, r[1]) if r[1] else store_users(con, r[2]) for r in ending}
    for i, cid, sid, card, merchant, deal, ends in ending:
        notify_once(f"offer:{i}", f"Offer ends {ends}", f"{merchant or 'Any store'}: {deal} " + (f"on {card}" if cid else "(store's own deal)"),
                    "/?" + urllib.parse.urlencode({"q": merchant}) if merchant else "/offers", wanted(due, offer_users[i], "ending"))
    for cid, card, starts, what in starting:
        notify_once(f"start:{cid}:{starts}", f"{card}: new quarter started",
                    f"{what} from {starts}. Did you activate it?", "/cards", wanted(due, users[cid], "quarter"))


def recheck_due(today, due):
    """Once a week per card of the logins due now: read its page again and tell the owner when a rate that was there is gone."""
    week_ago = (date.fromisoformat(today) - timedelta(days=7)).isoformat()
    with db() as con:  # never checked ('') counts as due
        cards = con.execute("select id, name, owner from cards where source_url != '' and checked < ? and (base_quote != '' or id in (select card_id from rules where quote != ''))", (week_ago,)).fetchall()
    for cid, name, owner in cards:
        if owner not in due:
            continue
        try:
            new = verify_card(cid)[2]
        except ValueError as ex:  # page down or blocked: tried again tomorrow
            print("weekly check failed:", name, ex, file=sys.stderr, flush=True)
            continue
        if new and wanted(due, [owner], "recheck"):
            push(f"{name}: check its rates", "Not found on the card's page: " + ", ".join(new), f"/cards?edit={cid}", [owner])


def news_push(today, due):
    """The newest blog post from the last two days that names a card in its title -> one push to each of the card's
    people due now, from the blogs their Settings leave on."""
    floor = (date.fromisoformat(today) - timedelta(days=2)).isoformat()
    with db() as con:
        cards = [(name, term or card_term(name), card_users(con, cid))
                 for cid, name, term in con.execute("select id, name, news_term from cards").fetchall()]
    for name, term, users in cards:
        for u in wanted(due, users, "news"):
            for title, link, when, blog in posts(term, sources=blog_sources(due[u]))[0][:1]:  # title matches first, newest first
                if when >= floor and all(w in title.lower() for w in term.lower().split()):
                    notify_once("post:" + link, f"{name}: new on {blog}", title, link, [u])


def stale_push(today, due):
    """One push per owner naming every card whose rates are stale; sent again only when that set or its dates change."""
    with db() as con:
        rows = con.execute("select id, name, owner, checked, looked from cards order by name").fetchall()
    by_owner = {}
    for cid, name, owner, checked, looked in rows:
        if stale(checked, looked, today):
            by_owner.setdefault(owner, []).append((cid, name, max(checked, looked)))
    for owner, cards in by_owner.items():
        notify_once("stale:" + ",".join(f"{cid}@{last}" for cid, _, last in cards), "Rates not checked for 90 days",
                    ", ".join(n for _, n, _ in cards), "/cards", wanted(due, [owner], "stale"))


def proposals_push(due):
    """Quarterly changes waiting on the Cards screen -> one push per roundup post to each owner due now."""
    with db() as con:
        rows = con.execute("select distinct p.post_link, c.owner from proposals p join cards c on c.id = p.card_id").fetchall()
    for link, owner in rows:
        notify_once("roundup:" + link, "New quarter categories", "Changes to review and activate.", "/cards",
                    wanted(due, [owner], "roundup"))


def daily_loop():
    """At start and then every hour on the hour: the roundup check once a day, then reminders, the weekly page check and
    blog news for each login whose reminder hour (Settings, default 9:00) has come, once a day each. A restart runs
    them again; notify_once keeps that from repeating a push."""
    time.sleep(10)
    day, done = "", {}
    while True:
        now = datetime.now()
        today, due = now.date().isoformat(), {}
        jobs = [lambda: print("roundup check:", check_roundup(), flush=True)] if today != day else []
        day = today
        try:
            with db() as con:
                due = due_users(con, now, done)
        except Exception as ex:
            print("daily job failed:", ex, file=sys.stderr, flush=True)
        if due:
            jobs += [lambda: daily_reminders(today, due), lambda: recheck_due(today, due), lambda: news_push(today, due),
                     lambda: stale_push(today, due), lambda: proposals_push(due)]
        for job in jobs:
            try:
                job()
            except Exception as ex:  # one bad day must not stop the loop
                print("daily job failed:", ex, file=sys.stderr, flush=True)
        done.update(dict.fromkeys(due, today))
        nxt = (now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
        time.sleep(max(60, (nxt - datetime.now()).total_seconds()))


e = html.escape

MANIFEST = json.dumps({
    "name": "Card picker", "short_name": "Cards", "start_url": "/", "display": "standalone",
    "background_color": "#1f6f5c", "theme_color": "#1f6f5c",
    "icons": [{"src": f"/icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png", "purpose": "any maskable"}
              for n in (192, 512)]}).encode()


def icon_png(size):
    """Green square with a white card and dark stripe, kept inside the maskable safe zone (centre 80%)."""
    green, white, dark = b"\x1f\x6f\x5c", b"\xff\xff\xff", b"\x22\x22\x22"
    rows = []
    for y in range(size):
        row = bytearray(b"\x00")  # PNG filter byte
        for x in range(size):
            in_card = 0.22 * size <= x < 0.78 * size and 0.32 * size <= y < 0.68 * size
            row += (dark if 0.40 * size <= y < 0.47 * size else white) if in_card else green
        rows.append(bytes(row))
    chunk = lambda t, d: len(d).to_bytes(4, "big") + t + d + zlib.crc32(t + d).to_bytes(4, "big")
    ihdr = size.to_bytes(4, "big") * 2 + b"\x08\x02\x00\x00\x00"  # 8-bit RGB
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b"")


ICONS = {}  # filled at startup
# Vendored files (sources, versions, sha256 in docs/integrations.md), served from here so pages make no outside calls
STATIC = {"/pico.css": ("pico.css", "text/css"),
          "/barcode-detector.js": ("barcode-detector.js", "text/javascript"),
          "/zxing_reader.wasm": ("zxing_reader.wasm", "application/wasm")}
for _path, (_name, _ctype) in STATIC.items():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), _name), "rb") as _f:
        STATIC[_path] = (_f.read(), _ctype)

# App-specific look, on top of Pico. Colours: --ink is the text colour (also the focus ring), --soft is secondary text
# (5.9:1 on white, 6.7:1 on the dark card background), --line is a hairline.
CSS = """
:root{--ink:var(--pico-color);--soft:#5d6470;--line:#8886}
@media (prefers-color-scheme:dark){:root{--soft:#9aa3b2}}
html{scroll-padding-bottom:6rem} body{padding-inline:env(safe-area-inset-left) env(safe-area-inset-right)}
a:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible,
details summary:focus-visible:not([role]){outline:2px solid var(--ink);outline-offset:2px}
.face :focus-visible{outline-color:#fff} [tabindex="-1"]:focus{outline:0}
td{font-variant-numeric:tabular-nums} th,td{padding:.5rem .4rem;vertical-align:top} td button{padding:.2rem .6rem;margin:0} td form{margin:0}
table{display:block;overflow-x:auto} tbody{display:table;width:100%}
.err{background:#c003;padding:.5rem;border-radius:.4rem} .note{background:#08f2;padding:.5rem;border-radius:.4rem}
.warn{background:#fc03;padding:.2rem .4rem;border-radius:.3rem} .muted{color:var(--soft)} form.inline{display:inline}
.rule{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center;padding:.4rem 0;border-bottom:1px solid var(--line)}
.rule>*{margin:0} .rule select{flex:1 1 10rem;width:auto} .rule input[name=r_rate]{width:5rem}
.rule input[name=r_notes]{flex:1 1 100%} .rule details{flex:1 1 auto} .rule p,label+p{flex-basis:100%;margin:.1rem 0;font-size:.9em}
#find{display:block} #find label{display:block} #find label.amount{display:flex;align-items:center;gap:.5rem;margin-top:-.5rem} #find #a{max-width:8rem;margin:0}
.hero{margin-bottom:1rem} .where{display:flex;flex-wrap:wrap;gap:.3rem .6rem;align-items:center;margin-bottom:.5rem}
.where form,.where button{margin:0}
.face{border-radius:.9rem;padding:1rem 1.1rem;background:linear-gradient(135deg,var(--a),var(--b));
 box-shadow:0 1px 2px #0003,0 6px 16px #0002;border:1px solid transparent}
.face,.face h2,.face h3,.face a,.face p,.face .muted{color:#fff} .face h2,.face h3{margin:0;font-size:1.25rem;line-height:1.25;text-wrap:balance}
.face p{margin:.2rem 0 0} .face a{text-decoration-color:#fffa}
.big{font-size:2.6rem;font-weight:700;line-height:1.1;font-variant-numeric:tabular-nums;letter-spacing:-.01em}
.offer{background:#fc03;padding:.4rem .6rem;border-radius:.5rem;margin:.5rem 0 0}
.bars,.offers,.posts{padding:0;margin:0 0 1rem}
.read{white-space:pre-line;font-size:1rem;line-height:1.6}
.sticky{position:sticky;top:0;z-index:1;background:var(--pico-background-color);padding:.5rem 0;margin:0}
.bars li,.offers li,.posts li{list-style:none;margin:0;padding:.55rem 0;border-bottom:1px solid var(--line)}
.bars li{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:.2rem .8rem;align-items:center}
.bars form{grid-column:1/-1;margin:0} .bars b{font-variant-numeric:tabular-nums} .bars i{grid-column:1/-1;height:.35rem;border-radius:1rem;background:var(--pico-primary-background)}
.offers li{display:flex;gap:.8rem;justify-content:space-between;align-items:center} .offers form,.offers button{margin:0}
.small{padding:.25rem .7rem;font-size:.85rem;width:auto}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(8.5rem,1fr));gap:.6rem;margin-bottom:1rem}
.tile{display:flex;flex-direction:column;gap:.1rem;padding:.7rem .8rem;border:1px solid var(--line);border-radius:.8rem;
 text-decoration:none;color:var(--ink);background:var(--pico-card-background-color);overflow-wrap:anywhere}
.tile .pct{font-size:1.4rem;font-weight:700;line-height:1.2;color:var(--pico-primary);font-variant-numeric:tabular-nums}
.tile .muted{font-size:.85rem}
input.short{width:5.5rem;display:inline-block;margin:0 .3rem} #chips{margin-bottom:1rem} .sub{font-size:1rem;margin:1rem 0 .5rem} p.ok{background:#0a02;padding:.2rem .4rem;border-radius:.3rem}
.chip{display:inline-block;margin:.2rem;padding:.35rem .8rem;border:1px solid #888;border-radius:2rem;text-decoration:none;color:var(--ink)}
.chip[aria-current]{background:var(--pico-primary-background);color:var(--pico-primary-inverse);border-color:transparent;font-weight:600}
.tag{display:inline-block;margin:.15rem;padding:.1rem .6rem;border-radius:1rem;background:#8882;font-size:.9em}
.tag.old{text-decoration:line-through;color:var(--soft)}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(17rem,100%),1fr));gap:1rem;margin-bottom:1rem}
.card{display:flex;flex-direction:column;margin:0;padding:0;border-radius:.9rem;overflow:hidden}
.cols{display:grid;gap:0 2.5rem} .narrow{max-width:46rem}
@media (min-width:62rem){.cols{grid-template-columns:minmax(0,1fr) minmax(0,1fr);align-items:start} .cols>div>:first-child{margin-top:0}}
.rows{display:grid;gap:.5rem;margin-bottom:1rem} .row{display:block;padding:.8rem 1rem;border:1px solid var(--pico-muted-border-color);
border-radius:.6rem;text-decoration:none} .row::after{content:" ›";float:inline-end}
details.section{border-bottom:1px solid var(--pico-muted-border-color);padding-bottom:.5rem}
.card .face{border-radius:0;box-shadow:none} .card details{margin:0} .card summary.face{display:block;cursor:pointer}
.card summary.face::after{filter:brightness(0) invert(1)} .card .body>*{margin:.6rem 1rem 0} .card .body>.actions{margin:.6rem 1rem .9rem}
.actions{display:flex;flex-wrap:wrap;gap:.8rem;align-items:center;margin:0 0 1rem} .actions *{margin:0}
.badge{display:inline-block;padding:.15rem .6rem;border-radius:1rem;background:#8882;font-size:.85rem}
.badge.ok{background:#0a03} .badge.warn{background:#fc04}
.quiet,.del,button[aria-label^=Delete]{background:transparent;color:inherit;border-color:#888} mark{background:#fc03;color:inherit}
details.lazy>div{padding-bottom:.6rem}
.tabs a{color:var(--ink);text-decoration:none} .tabs a[aria-current]{color:var(--pico-primary);font-weight:600;box-shadow:inset 0 -2px 0 var(--pico-primary)}
@media (max-width:40rem){
 body{padding-bottom:calc(4.2rem + env(safe-area-inset-bottom))}
 .tabs{position:fixed;inset:auto 0 0 0;z-index:5;background:var(--pico-background-color);border-top:1px solid var(--line);
  padding:0 0 env(safe-area-inset-bottom);margin:0}
 .tabs li{flex:1;padding:0;text-align:center} .tabs a{display:block;margin:0;padding:.5rem 0;font-size:.8rem;border-radius:0}
 .tabs a span{display:block;font-size:1.25rem;line-height:1.3} .tabs a[aria-current]{box-shadow:inset 0 2px 0 var(--pico-primary)}
}
#results[aria-busy=true]{opacity:.5}
dialog.loyalty{flex-direction:column;justify-content:space-between;padding:1rem;background:#fff;color:#000;text-align:center;overflow:auto}
dialog.loyalty p{color:#000;margin:0} .loyalty .code{width:100%;padding:1.5rem;background:#fff}
.loyalty .code svg{width:100%;height:auto;max-height:50dvh} .preview .code{background:#fff;padding:.8rem;border-radius:.3rem;margin-bottom:.3rem}
.preview svg{display:block;width:100%;height:auto;max-height:9rem} .loyalty .num{font:700 clamp(1.1rem,6.5vw,2rem)/1.2 ui-monospace,monospace;overflow-wrap:anywhere}
.loyalty form{width:100%;margin:0} .loyalty form button{width:100%;font-size:1.25rem;padding:1rem}
@media (prefers-reduced-motion:no-preference){
 #results{transition:opacity .15s} .hero .face{animation:rise .25s ease-out both}
 @keyframes rise{from{opacity:0;translate:0 12px}}
 button,[role=button],.chip,.tile{transition:background-color .2s,border-color .2s,color .2s,box-shadow .2s,scale .15s ease-out}
 button:not(:disabled):active,[role=button]:active,.chip:active,.tile:active{scale:.96}
}
@media (hover:hover){.chip:hover,.tile:hover{border-color:var(--pico-primary)}}
""" + "".join(f".face-{k}{{--a:{a};--b:{b}}}" for k, (_, a, b) in FACES.items())

PAGE_JS = """<script>
// a fold with class "keep" stays as you left it on this phone; one an address (#id) points into opens
document.querySelectorAll("details.keep[id]").forEach(d => { try { const v = localStorage.getItem("open:" + d.id); if (v) d.open = v == "1"; } catch {} });
addEventListener("toggle", ev => { const d = ev.target; if (d.matches?.("details.keep[id]")) try { localStorage.setItem("open:" + d.id, d.open ? "1" : "0"); } catch {} }, true);
if (location.hash) document.getElementById(decodeURIComponent(location.hash.slice(1)))?.closest("details")?.setAttribute("open", "");
// a pressed button shows a spinner until the next page arrives (imports take up to a minute)
addEventListener("submit", ev => ev.defaultPrevented || ev.submitter?.setAttribute("aria-busy", "true"));
addEventListener("pageshow", () => document.querySelectorAll("button[aria-busy]").forEach(b => b.removeAttribute("aria-busy")));
// a closed posts panel asks the app for its list the first time it is opened; without this script its link opens the list
// "Read here": the last selection inside the post goes with "Fill offer from this" (tapping the button can clear it on phones)
let picked = "";
document.addEventListener("selectionchange", () => {
  const sel = getSelection(), t = sel.toString().trim();
  if (!t || !sel.anchorNode?.parentElement?.closest("article.read")) return;
  picked = t.slice(0, 5000);
  const n = document.getElementById("picked");
  if (n) n.textContent = `Using your selection (${picked.split(/\\s+/).length} words). Select again to change it.`;
});
addEventListener("submit", ev => { if (ev.target.id == "fill") ev.target.text.value = picked; });
addEventListener("toggle", async ev => {
  const d = ev.target;
  if (!d.open || !d.matches("details.lazy[data-src]")) return;
  const box = d.lastElementChild, url = d.dataset.src;
  d.removeAttribute("data-src");
  box.textContent = d.dataset.wait || "Looking through the blogs…"; box.setAttribute("aria-busy", "true");
  try {
    const r = await fetch(url);
    if (!r.ok) throw new Error(r.status);
    box.innerHTML = await r.text();
  } catch { box.textContent = "Couldn't load the posts. Close this and open it again to retry."; d.dataset.src = url; }
  box.removeAttribute("aria-busy");
}, true);
// "Show loyalty card": full screen (the server drew the barcode into it); the screen is kept awake
// while it is open (a hint shows where Wake Lock is missing or refused).
let lock;
const awake = async d => { try { lock = await navigator.wakeLock.request("screen"); } catch { d.querySelector(".dim").hidden = false; } };
document.addEventListener("click", ev => {
  const d = document.getElementById(ev.target.closest("[data-show]")?.dataset.show);
  if (!d) return;
  d.showModal(); awake(d); fit(d);
});
// whole screen pixels per bar (or QR module): a bar scaled by 3.77 px is drawn 3 or 4 px wide and tills misread it.
// Bars also get taller (stretched only up and down); a 2-D code stays square and at most half the screen high.
const fit = d => {
  const s = d.querySelector(".code svg"), box = s?.parentElement;
  if (!s) return;
  const {width: w, height: h} = s.viewBox.baseVal, dpr = devicePixelRatio || 1, cs = getComputedStyle(box);
  const room = box.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  const twoD = ["qr_code", "pdf_417", "data_matrix", "aztec"].includes(d.dataset.format);
  const k = Math.max(1, Math.floor(Math.min(room, twoD ? innerHeight / 2 * w / h : room) * dpr / w));  // device px per module
  s.setAttribute("preserveAspectRatio", "none");
  s.style.cssText = `display:block;margin:0 auto;max-height:none;width:${k * w / dpr}px;height:${
    twoD ? k * h / dpr : Math.max(k * h / dpr, Math.min(innerHeight * 0.3, k * w / dpr * 0.45))}px`;
};
addEventListener("resize", () => { const d = document.querySelector("dialog.loyalty[open]"); if (d) fit(d); });
document.addEventListener("visibilitychange", () => {
  const d = document.querySelector("dialog.loyalty[open]");
  if (d && document.visibilityState == "visible") awake(d);
});
addEventListener("close", ev => { if (ev.target.matches?.("dialog.loyalty")) { lock?.release(); lock = null; } }, true);
// F3 offline: the service worker keeps a copy of the screens; Which card answers offline from a copy of your data
// (/data.json) kept on this phone, refreshed on every page opened online (FIND_JS ranks it)
navigator.serviceWorker?.register("/sw.js");
navigator.storage?.persist?.();
if (navigator.onLine) fetch("/data.json", {redirect: "manual"}).then(r => r.ok ? r.json() : null)
  .then(d => d && localStorage.setItem("card-data", JSON.stringify({...d, at: Date.now()}))).catch(() => {});
// offline (or a saved copy is showing): no saving, and offers that ended since the copy was saved are hidden
function offline() {
  const off = !navigator.onLine || !!document.querySelector("p.offline");
  document.querySelectorAll('form[method="post"] button, #shared').forEach(b => {
    b.disabled = off;
    off ? b.title = "Needs a connection" : b.removeAttribute("title");
  });
  const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  document.querySelectorAll("[data-ends]").forEach(p => { if (p.dataset.ends < today) p.hidden = true; });
}
offline();
addEventListener("online", offline);
addEventListener("offline", offline);
// Log out also clears the saved screens and the data copy (a shared phone)
document.addEventListener("click", async ev => {
  const a = ev.target.closest('a[href="/oauth2/sign_out"]');
  if (!a) return;
  ev.preventDefault();
  try { localStorage.removeItem("card-data"); } catch {}
  await window.caches?.delete("pages").catch(() => {});
  location.href = a.href;
});
</script>"""

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><title>Card picker</title>
<link rel="manifest" href="/manifest.json" crossorigin="use-credentials"><link rel="icon" href="/icon-192.png"><meta name="theme-color" content="#1f6f5c">
<link rel="stylesheet" href="/pico.css"><style>{css}</style></head>
<body><header><nav aria-label="Main"><ul><li><strong>Card picker</strong></li></ul>{tabs}<ul><li>{who}</li></ul></nav></header>
<main>{err}{body}</main>{js}</body></html>"""

# two everyday screens; setting up (cards, stores, sources, reminders) is under Settings
TABS = (("/", "🔎", "Which card"), ("/offers", "🎁", "Offers"), ("/settings", "⚙", "Settings"))
TAB_PATHS = {"/offers": ("/offers", "/posts", "/read"),
             "/settings": ("/settings", "/push", "/cards", "/shares", "/proposals", "/roundup", "/stores", "/loyalty")}


BACK = '<p><a href="/settings">← Settings</a></p>'


def fold(id_, title, hint, *inner, open_=False):
    """A Settings/Offers section: one tap opens it, it shows what is inside when closed, and it stays as you left it."""
    return (f'<details class="keep section" id="{id_}"{" open" if open_ else ""}><summary><b>{title}</b>'
            f'{f" <span class=muted>{hint}</span>" if hint else ""}</summary>{"".join(inner)}</details>')


def tabs(path):
    """The three tabs, the one this address belongs to marked (Cards and Stores count as Settings). A bar along the bottom on a phone."""
    here = urllib.parse.urlsplit(path).path
    here = next((tab for tab, starts in TAB_PATHS.items() if here.startswith(starts)), here)
    return '<ul class="tabs">' + "".join(
        f'<li><a href="{href}"{" aria-current=page" if href == here else ""}><span aria-hidden="true">{sign}</span> {label}</a></li>'
        for href, sign, label in TABS) + "</ul>"


def face(name):
    """Which FACES look a card gets, from the bank in its name."""
    low = name.lower()
    return next((k for k, (words, _, _) in FACES.items() if any(w in low for w in words)), "plain")


def icon(cat):
    """A category's picture, hidden from screen readers (the name follows it). U+FE0F asks for the colour form."""
    return f'<span aria-hidden="true">{CATEGORY_ICON.get(cat, "🏷")}️</span> '


SW_JS = b"""self.addEventListener("push", e => {
  const d = e.data ? e.data.json() : {title: "Card picker", body: "", url: "/"};
  e.waitUntil(self.registration.showNotification(d.title, {body: d.body, icon: "/icon-192.png", data: d.url}));
});
self.addEventListener("notificationclick", e => {
  e.notification.close();
  e.waitUntil(clients.openWindow(e.notification.data || "/"));
});
// F3 offline: the four screens, network first (3 s), the saved copy when that fails. Which card's answers (?part=1)
// pass through: offline they fail and FIND_JS answers from the data copy (/data.json) instead
const PAGES = ["/", "/stores", "/offers", "/cards"], FILES = ["/pico.css", "/icon-192.png", "/manifest.json"];
const key = url => {  // params sorted, so one page has one copy
  const u = new URL(url, location.origin), p = new URLSearchParams(u.search);
  p.sort(); u.search = p;
  return u.pathname + u.search;
};
// manual redirects: the login redirect comes back as an opaqueredirect, never ok, so it is never saved (research 5)
const get = req => req.mode == "navigate" ? fetch(req) : fetch(req, {redirect: "manual"});
const keep = async (url, r) => {
  // Which card is kept only bare (/): a /?q= page offline is that copy with the answer drawn by FIND_JS
  const u = new URL(url, location.origin);
  if (r.ok && !r.redirected && r.type == "basic" && !(u.pathname == "/" && u.search))
    await (await caches.open("pages")).put(key(url), r.clone());
  return r;
};
self.addEventListener("install", e => {
  self.skipWaiting();
  e.waitUntil(Promise.all(["/", ...FILES].map(u => get(new Request(u)).then(r => keep(u, r)).catch(() => {}))));
});
self.addEventListener("activate", e => e.waitUntil(clients.claim()));
async function saved(req) {
  const c = await caches.open("pages"), path = new URL(req.url).pathname;
  let r = await c.match(path == "/" ? "/" : key(req.url)), line;
  if (FILES.includes(path)) return r || Response.error();
  if (r) line = "Offline: saved copy from " + new Date(r.headers.get("Date")).toLocaleString("en-GB",
    {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}) + ".";
  else {
    r = await c.match("/");
    line = "You're offline and this one isn't saved on this phone. Tap what you're buying:";
  }
  if (!r) return Response.error();
  const t = await r.text();
  return new Response(t.replace("<main>", '<main><p class="muted offline">' + line + "</p>"),
    {headers: {"Content-Type": "text/html; charset=utf-8"}});
}
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url);
  if (e.request.method != "GET" || u.origin != location.origin || u.searchParams.has("part")
      || !PAGES.includes(u.pathname) && !FILES.includes(u.pathname)) return;
  const net = get(e.request).then(r => keep(e.request.url, r));
  e.waitUntil(net.catch(() => {}));  // a late answer is still saved for next time
  e.respondWith(Promise.race([net, new Promise((_, no) => setTimeout(no, 3000))])
    // a 5xx means the server or the network is down: same as offline
    .then(r => r.status >= 500 ? saved(e.request) : r).catch(() => saved(e.request)));
});
"""

PUSH_UI = """<button type="button" id="pushon">🔔 Turn on for this device</button>
<form class="inline" method="post" action="/push/test"><button class="quiet">Send a test</button></form>
<p id="pushstatus" role="status"></p>
<script>
document.getElementById("pushon").onclick = async () => {
  const status = document.getElementById("pushstatus");
  try {
    if (!("serviceWorker" in navigator) || !("PushManager" in window))
      throw new Error("This browser can't do push here (it needs the https address).");
    if (await Notification.requestPermission() !== "granted")
      throw new Error("Notifications are blocked for this site in the browser's settings.");
    const reg = await navigator.serviceWorker.register("/sw.js");
    await navigator.serviceWorker.ready;
    const k = "__KEY__".replace(/-/g, "+").replace(/_/g, "/");
    const key = Uint8Array.from(atob(k), c => c.charCodeAt(0));
    const sub = await reg.pushManager.getSubscription()
      || await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: key});
    const r = await fetch("/push/subscribe", {method: "POST", headers: {"Content-Type": "application/json"},
                                              body: JSON.stringify(sub)});
    if (!r.ok) throw new Error("The app didn't accept this device.");
    status.textContent = "On for this device.";
  } catch (err) { status.textContent = err.message; }
};
</script>"""


def post_list(found, offer=None):
    """[(title, link, date, blog)] as a list. With `offer` (a card id and/or a store) each post gets a link that
    opens the Add-an-offer form with its title filled in."""
    if found is None:
        return '<p class="muted">Couldn\'t reach the blogs. Try again in a few minutes.</p>'
    if not found:
        return '<p class="muted">No posts found.</p>'
    li = []
    for t, l, d, blog in found:
        save = (f' · <a href="/offers?{e(urllib.parse.urlencode({**offer, "deal": t[:160]}))}#add" '
                f'aria-label="Save as offer: {e(t)}">Save as offer</a>') if offer else ""
        read = f' · <a href="/read?{e(urllib.parse.urlencode({**(offer or {}), "url": l}))}">Read here</a>'
        li.append(f'<li><a href="{e(l)}" rel="noopener noreferrer" target="_blank">{e(t)}</a><br>'
                  f'<span class="muted">{e(blog)} · {e(d)}</span>{read}{save}</li>')
    return '<ul class="posts">' + "".join(li) + "</ul>"


def lazy_posts(summary, **params):
    """A closed panel that gets its blog posts from /posts the first time it is opened (PAGE_JS)."""
    url = "/posts?" + urllib.parse.urlencode({k: v for k, v in params.items() if v})
    return (f'<details class="lazy" data-src="{e(url)}&amp;part=1"><summary>{e(summary)}</summary>'
            f'<div><a href="{e(url)}">Show the posts</a></div></details>')


def near_list(places):
    if places is None:
        return "<p>Couldn't look up nearby places. Type the store above instead.</p>"
    if not places:
        return "<p>No shops or restaurants found within about 100 m. Type the store above instead.</p>"
    li = []
    for name, cat in places:
        link = "/?" + urllib.parse.urlencode({"q": cat or name, "at": name})
        li.append(f'<li><a class="go" href="{e(link)}">{e(name)}</a> <span class="muted">{e(cat or "category unknown")}</span></li>')
    return "<p>Which one are you at?</p><ul>" + "".join(li) + "</ul>"


def card_options(con, me, selected="", first=""):
    """<option>s of the visible cards; `first` (a real choice, value '') turns off picking the only card for you."""
    cards = con.execute(f"""select id, name || case when owner = :me then '' else ' (' || owner || '’s)' end from cards c
        where {VISIBLE} order by name""", {"me": me}).fetchall()
    return f'<option value="">{e(first or "pick a card…")}</option>' + "".join(
        f'<option value="{i}"{" selected" if str(i) == selected or len(cards) == 1 and not first else ""}>{e(n)}</option>' for i, n in cards)


def store_category(con, store, site, p=DEFAULTS):
    """(category, where it came from) for a store name: your earlier pick, else the map, else Wikidata
    (each lookup only if `p`, the login's Settings, leaves it on)."""
    row = con.execute("select category from store_cats where store = ?", (store,)).fetchone()
    if row:
        return row[0], "picked before"
    cat = guess_category(store) if p["places"] else None
    if cat:
        return cat, "from the map"
    cat = wikidata_category(store, site) if p["wikidata"] else None
    return (cat, "from Wikidata") if cat else (None, "")


def chip_words(cat):
    """What typing should find a category chip by: its name, the aliases that mean it, a hint."""
    return " ".join([cat, *(a for a, c in ALIASES.items() if c == cat), CATEGORY_HINTS.get(cat, "")])


def usd(v):
    return "$" + f"{v:,.2f}".removesuffix(".00")


def card_rows(con, me):
    """Which card's inputs (results() and /data.json): [(id, name (+ " (owner’s)"), base_rate, point_value, mine)]
    and the rules of those cards [(card_id, category, rate, starts, ends, notes)]."""
    nicks = prefs(con, me)["nicks"]
    return ([(i, nicks.get(str(i)) or n, *rest) for i, n, *rest in con.execute(
        f"""select id, name || case when owner = :me then '' else ' (' || owner || '’s)' end,
        base_rate, point_value, owner = :me from cards c where {VISIBLE} order by name""", {"me": me})],
            con.execute(f"""select r.card_id, r.category, r.rate, r.starts, r.ends, r.notes from rules r
        join cards c on c.id = r.card_id where {VISIBLE}""", {"me": me}).fetchall())


def results(con, me, q, at="", site="", mine_only=False, a=""):
    """The answer part of the home page; also sent alone (?part=1) when a chip or search swaps it in place.
    mine_only (cookie mine=1, F5): rank only :me's own cards. a (F2): "about how much?", ranks by dollars back."""
    rows, rules = card_rows(con, me)
    p = prefs(con, me)
    faces = {i: face(n) for i, n in con.execute(f"select id, name from cards c where {VISIBLE}", {"me": me})}
    shared = any(not r[4] for r in rows)
    cards = [r[:4] for r in rows if r[4] or not mine_only]
    own = {r[0] for r in rows if r[4]}
    pvs = {r[0]: r[3] for r in rows}
    amount, bad = None, ""
    if a:
        try:
            amount = number(a, "amount", 0.01, 100000)
        except ValueError:
            bad = '<p class="err" role="alert">Type an amount like 60 or 59.99.</p>'
    fmt = (lambda v: f"${v:,.2f}") if amount else (lambda v: f"{v:g}%")
    skip = set()  # categories left out of the chips (home: those with a tile)
    keep = {"a": a} if amount else {}  # links keep the amount (product: it stays while you tap chips)
    # shown only when someone shares a card with you; kept above "No cards yet" so it can be ticked back
    box = (f'<label><input type="checkbox" id="shared"{"" if mine_only else " checked"}> Count shared cards</label>'
           if shared else "")
    if not cards:
        return box + '<article><h2>No cards yet</h2><p>Add the cards you carry, then ask which one to use.</p>' \
               '<p><a href="/cards" role="button">Add your cards</a></p></article>'
    cats = all_categories(con, me)
    today = date.today()
    key, shop, how, found = "", "", "", []
    if q:
        key = canon(q)
        if key in cats:
            shop = at
            found = store_match(con, me, at) if at else []
            # shortcut: a link (GET) writes here, so a crafted link could set a store's category; it is only a
            # remembered guess with a "Forget this pick" button. Make the chips forms if that ever matters.
            if at and canon(at) not in cats:
                con.execute("insert or replace into store_cats values (?, ?)", (at.strip().lower(), key))
        else:
            shop = at or q
            found = store_match(con, me, shop)
            if len(found) == 1:  # a saved store: its own name in the box, so a wrong partial match shows
                shop, cat = found[0]
                key, how = (cat, "saved store") if cat else store_category(con, shop.strip().lower(), site, p)
                if not key:  # saved without a category and not guessed: ask for it, as FIND_JS does
                    found = []
            elif not found:
                key, how = store_category(con, shop.strip().lower(), site, p)
    b = [box, bad]
    if key:
        store = shop.strip().lower() or key
        hits = live_offers(con, me, today, store)
        back = "/?" + urllib.parse.urlencode({k: v for k, v in (("q", q), ("at", at), ("a", a)) if v})  # this answer
        # F4: notes on the cards you see, for a store answer only (a category alone has no store to note)
        notes = {r[0]: r[1:] for r in con.execute(f"""select n.card_id, n.rate, n.earned, n.by, n.at from notes n
            join cards c on c.id = n.card_id where {VISIBLE} and n.store = :s""", {"me": me, "s": shop.strip().lower()})} if shop else {}

        def note_line(cid, r, matched, skipped):
            """Under a card: its note for this store with Remove note, or the two one-tap buttons on a special rate."""
            hidden = (f'<input type="hidden" name="store" value="{e(shop.strip().lower())}"><input type="hidden" name="card_id" '
                      f'value="{cid}"><input type="hidden" name="next" value="{e(back)}">')
            if cid in notes:
                nr, earned, by, at_ = notes[cid]
                day = f"{date.fromisoformat(at_).day} {date.fromisoformat(at_):%b}"
                who = "you" if by == me else e(by)
                text = (f"✓ earned {nr:g}x here, {day}" if earned else
                        f"{r:g}x here: {who} noted on {day} it didn't earn {nr:g}x." if skipped else
                        f"Note is about {nr:g}x; the card now earns {r:g}x.")
                rm = (f' <button class="small quiet">Remove note</button>' if cid in own or by == me else "")
                return f'<form method="post" action="/notes/delete">{hidden}<p class="muted">{text}{rm}</p></form>'
            if matched:
                return (f'<form method="post" action="/notes">{hidden}<input type="hidden" name="rate" value="{r:g}"><p>'
                        f'<button name="earned" value="0" class="small quiet">Didn’t get {r:g}x here?</button> '
                        f'<button name="earned" value="1" class="small quiet">It did</button></p></form>')
            return ""
        # card offers in rank()'s shape, each carrying its live_offers row at [5] for the why line
        ranked = rank(cards, rules, key, today.isoformat(), amount, [h[6:] + (h,) for h in hits if h[6]],
                      {c: n[0] for c, n in notes.items() if not n[1]})
        # the loyalty cards of every visible store with the matched name (two people's "Safeway": both, by holder)
        loyal = con.execute(f"""select l.id, s.name, l.holder, l.number, l.format from loyalty l join stores s on s.id = l.store_id
            where {STORE_VISIBLE} and lower(s.name) = lower(:n) order by s.owner != :me, l.id""",
                            {"me": me, "n": found[0][0]}).fetchall() if len(found) == 1 else []
        pct, name, rate, matched, nt, cid, credit, offer, skipped = ranked[0]
        why = ""
        if offer:
            o = offer[5]
            why = (f'<p>{fmt(pct - credit)} at {round(rate * pvs[cid] * 100, 2):g}% + {usd(credit)} {e(o[2])} offer '
                   f'({"spend " + usd(o[7]) + "+, " if o[7] else ""}{"ends " + e(o[4]) if o[4] else "no end date: check it’s still on"})</p>'
                   f'<form method="post" action="/offers/delete" onsubmit="return confirm(\'Delete this offer? Everyone who sees it loses it too.\')">'
                   f'<input type="hidden" name="id" value="{o[0]}"><input type="hidden" name="next" value="{e(back)}">'
                   f'<p>Already used it? <button class="small">Remove offer</button></p></form>')
        forget = (f'<form method="post" action="/stores/forget"><input type="hidden" name="store" value="{e(store)}">'
                  '<button class="quiet small">Forget this pick</button></form>') if how == "picked before" else ""
        hero_at = len(b)
        b.append(f'''<div class="hero"><div class="where"><span>{icon(key)}{e(f"{shop} · {key}" if shop else key)}{f" ({e(how)})" if how else ""}</span>{forget}</div>
<div class="face face-{faces[cid]}"><h2 tabindex="-1">Use {e(name)}</h2><p class="big">{fmt(pct)} back{f" <small>on {usd(amount)}</small>" if amount else ""}</p>
<p>{rate:g}x {"on " + e(key) if matched else "base rate" if skipped or any(x[3] for x in ranked) else "base rate (no card has a special rate for " + e(key) + " right now)"}{f"<br>{e(nt)}" if nt else ""}</p>{note_line(cid, rate, matched, skipped)}{why}{mine_line(ranked, own, fmt)}</div>'''
                 + "".join(f'<p class="offer"{f" data-ends={e(end)}" if end else ""}>🎁 <b>{e(m)}</b>: {e(d)} '
                           f'{"on " + e(c) if c else "(store’s own deal)"} <span class=muted>({"ends " + e(end) if end else "no end date"})'
                           f'{f"; needs {usd(sp)}+; you said {usd(amount)}" if amount and sp and amount < sp else ""}</span></p>'
                           for _, c, m, d, end, _, _, sp, *_ in hits)
                 + "".join(f"<div>{loyalty_button(*row)}</div>" for row in loyal)  # a div: <dialog> may not sit in a <p>
                 + f'<p><a href="/offers?{e(urllib.parse.urlencode({"merchant": shop}))}#add">＋ Add an offer{" for " + e(shop) if shop else ""}</a></p>'
                 + (f'<p><a href="{e(PORTAL_RATES + urllib.parse.quote_plus(shop.strip()))}" target="_blank" rel="noopener noreferrer">'
                    f'Buying online? Shopping portal rates ↗</a></p>' if shop and p["portals"] else "")
                 + (f'<p><a href="/stores?{e(urllib.parse.urlencode({"name": shop, "category": key}))}#add">＋ Save {e(shop)} as a store</a></p>'
                    if shop and not found else "") + '</div>')
        if len(ranked) > 1:
            bars = [f'<li><span>{e(n)}<br><span class="muted">{r:g}x {"on " + e(key) if m else "base"}{f" · {e(note)}" if note else ""}</span></span>'
                    f'<b>{fmt(p)}</b><i style="width:{round(100 * p / pct) if pct else 0}%"></i>{note_line(c, r, m, sk)}</li>'
                    for p, n, r, m, note, c, _, _, sk in ranked[1:]]
            b.append(other_cards(bars))
        b.append(lazy_posts(f"Deals at {shop or key}", q=store, merchant=shop))
        b[hero_at:] = [cols(b[hero_at], "".join(b[hero_at + 1:]))]  # wide screen: the answer, and beside it the rest
        label = "Wrong category? Pick the right one"
    elif found:  # several saved stores fit what was typed
        b.append('<article class="hero"><h2 tabindex="-1">Which store?</h2><ul>' + "".join(
            f'<li><a class="go" href="/?{e(urllib.parse.urlencode({"q": n, **keep}))}">{e(n)}</a></li>' for n, _ in found) + "</ul></article>")
        label = "Or tap what you're buying:"
    elif q:
        b.append(f'<article class="hero"><h2 tabindex="-1">What kind of store is {e(q)}?</h2>'
                 "<p>Tap a category below. It's remembered for next time.</p></article>")
        label = ""
    else:
        iso_today = today.isoformat()
        tiles = [(c, rank(cards, rules, c, iso_today)[0]) for c in sorted({r[1] for r in rules if active(r[3], r[4], iso_today)})
                 if c not in p["tiles_off"]]
        base = rank(cards, [], "", iso_today)[0]
        b.append('<h2 class="sub">Your best card by category</h2><div class="tiles">' + "".join(
            f'<a class="tile go" href="/?{e(urllib.parse.urlencode({"q": c}))}"><span>{icon(c)}{e(c)}</span>'
            f'<span class="pct">{p:g}%</span><span class="muted">{e(n)}</span></a>' for c, (p, n, *_) in tiles)
            + f'<div class="tile"><span>everything else</span><span class="pct">{base[0]:g}%</span>'
              f'<span class="muted">{e(base[1])}</span></div></div>')
        label, skip = "More categories:", {c for c, _ in tiles}  # the tiles already link to theirs
    chips = "".join(
        f'<a class="chip" href="/?{e(urllib.parse.urlencode({"q": c, "at": shop, **keep} if shop else {"q": c, **keep}))}"'
        f' data-words="{e(chip_words(c))}"{" aria-current=true" if c == key else ""}>{icon(c)}{e(c)}</a>' for c in cats if c not in skip)
    b.append(chip_box(label, chips, bool(key)))
    return "".join(b)


def cols(left, right):
    """Two columns on a wide screen (CSS .cols), one after the other on a phone."""
    return f'<div class="cols"><div>{left}</div><div>{right}</div></div>'


def other_cards(bars):
    """The runners-up: the next 3 shown, the rest folded (FIND_JS draws the same)."""
    ul = lambda x: f'<ul class="bars">{"".join(x)}</ul>'
    return ('<h3 class="sub">Other cards</h3>' + ul(bars[:3])
            + (f'<details class="rest"><summary>All {len(bars)} other cards</summary>{ul(bars[3:])}</details>' if len(bars) > 3 else ""))


def chip_box(label, chips, folded):
    """The category chips; under an answer they are folded, since they only matter when the answer is wrong."""
    if folded:
        return f'<details id="chips"><summary>{label}</summary>{chips}</details>'
    return f'<div id="chips"><p class="muted">{label}</p>{chips}</div>'


def mine_line(ranked, own, fmt):
    """F5: when the winner is someone else's card, one line naming your own best (none if you have no cards).
    own = your card ids; fmt shows a rank() value (% or $)."""
    if ranked[0][5] in own:
        return ""
    best = next((r for r in ranked if r[5] in own), None)
    return f'<p>Not in your wallet? Your own best: {e(best[1])}, {fmt(best[0])}</p>' if best else ""


# offline-b: rank(), store_match() and the answer in JS, for answers from the data copy; self_test() runs them in node against the Python ones
RANK_JS = """
const active = (s, e, t) => (s == null || s <= t) && (e == null || t <= e);
// shortcut: toFixed rounds an exact binary tie (0.125) up where Python's round() goes to even; 1 cent apart at most
const round2 = v => +v.toFixed(2);
function rank(cards, rules, category, today, amount = null, offers = [], noted = {}) {
  const best = {};
  for (const [cid, cat, rate, starts, ends, note = ""] of rules)
    if (cat == category && active(starts, ends, today) && rate > (best[cid] || [0])[0]) best[cid] = [rate, note];
  return cards.map(([cid, name, base, pv]) => {
    let [rate, note] = best[cid] || [null, ""], credit = 0, offer = null;
    const skipped = rate != null && noted[cid] === rate ? rate : null;
    if (skipped) [rate, note] = [null, ""];
    const r = rate == null ? base : rate;
    for (const o of amount ? offers : []) {
      const [ocid, spend, back, pct, cap] = o;
      if (ocid == cid && back != null && amount >= (spend || 0)) {
        const got = pct ? Math.min(amount * back / 100, cap || Infinity) : back;
        if (got > credit) [credit, offer] = [got, o];
      }
    }
    return [round2(amount ? amount * r * pv + credit : r * pv * 100), name, r, rate != null, note, cid, credit, offer, skipped];
  }).sort((x, y) => y[0] - x[0]);
}
function storeMatch(stores, typed) {  // stores [[name, category]], own first then by name, as /data.json sends them
  const t = typed.trim().toLowerCase(), low = s => s[0].toLowerCase(), found = new Map();
  let rows = stores.filter(s => low(s) == t);
  if (!rows.length) rows = stores.filter(s => low(s).includes(t) && t.length >= 3 || t.includes(low(s)));
  rows.forEach(s => found.has(low(s)) || found.set(low(s), s));
  return [...found.values()];
}
// The answer for url (/?q=…&at=…&a=…) from d (/data.json + at), drawn like results() without its buttons (they need
// a connection). mine: cookie mine=1 (count only your own cards).
function offlineAnswer(url, d, mine) {
  const p = new URL(url, "http://x").searchParams, q = (p.get("q") || "").slice(0, 80), at = (p.get("at") || "").slice(0, 80);
  const a = (p.get("a") || "").slice(0, 20).trim();
  const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  const h = s => String(s ?? "").replace(/[&<>"']/g, c => "&#" + c.charCodeAt(0) + ";"), g = v => String(+(+v).toPrecision(6));
  const money = v => "$" + v.toLocaleString("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const usd = v => money(v).replace(/[.]00$/, ""), icon = c => '<span aria-hidden="true">' + (d.icons[c] || "🏷") + "\\ufe0f</span> ";
  const day = s => new Date(s + "T00:00").toLocaleDateString("en-GB", {day: "numeric", month: "short"});
  const cards = d.cards.filter(c => c[4] || !mine), own = new Set(d.cards.filter(c => c[4]).map(c => c[0]));
  const pvs = Object.fromEntries(d.cards.map(c => [c[0], c[3]])), cats = d.cats.map(c => c[0]);
  let amount = null, bad = "";
  if (a) +a >= 0.01 && +a <= 100000 ? amount = +a : bad = '<p class="err" role="alert">Type an amount like 60 or 59.99.</p>';
  const fmt = v => amount ? money(v) : g(v) + "%", keep = amount ? {a} : {};
  const b = ['<p class="muted offline">Offline: saved copy from ' + new Date(d.at).toLocaleString("en-GB",
    {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}) + ".</p>"];
  if (d.cards.some(c => !c[4])) b.push(`<label><input type="checkbox" id="shared"${mine ? "" : " checked"}> Count shared cards</label>`);
  if (!cards.length) return b.join("") + "<article><h2>No cards yet</h2><p>Add the cards you carry, then ask which one to use.</p></article>";
  b.push(bad);
  let key = "", shop = "", how = "", found = [], label = "Or tap what you're buying:", skip = new Set();
  if (q) {
    key = q.toLowerCase().trim().split(/\\s+/).join(" ");
    key = d.aliases[key] || key;
    if (cats.includes(key)) {
      shop = at;
      found = at ? storeMatch(d.stores, at) : [];
    } else {
      found = storeMatch(d.stores, shop = at || q);
      // a saved store with a category; anything else would need the map, the picks or Wikidata, so: tap a category
      [shop, key, how] = found.length == 1 && found[0][1] ? [...found[0], "saved store"] : [shop, "", ""];
      if (found.length == 1 && !key) found = [];
    }
  }
  if (key) {
    const store = shop.trim().toLowerCase() || key, sl = shop.trim().toLowerCase(), notes = {}, noted = {};
    const hits = d.offers.filter(o => (o[4] == null || o[4] >= today)
      && o[2] && (o[2].toLowerCase().includes(store) || store.includes(o[2].toLowerCase())));
    if (shop) d.notes.forEach(n => { if (n[0] == sl) notes[n[1]] = n.slice(2); });
    for (const c in notes) if (!notes[c][1]) noted[c] = notes[c][0];
    const ranked = rank(cards, d.rules, key, today, amount, hits.filter(o => o[6]).map(o => [...o.slice(6), o]), noted);
    const noteLine = (cid, r, skipped) => {
      if (!notes[cid]) return "";
      const [nr, earned, by, on] = notes[cid];
      return '<p class="muted">' + (earned ? `✓ earned ${g(nr)}x here, ${day(on)}` : skipped
        ? `${g(r)}x here: ${by == d.me ? "you" : h(by)} noted on ${day(on)} it didn't earn ${g(nr)}x.`
        : `Note is about ${g(nr)}x; the card now earns ${g(r)}x.`) + "</p>";
    };
    const [pct, name, rate, matched, nt, cid, credit, offer, skipped] = ranked[0];
    const o = offer?.[5], ownBest = own.has(cid) ? null : ranked.find(r => own.has(r[5]));
    const at = b.length;
    b.push(`<div class="hero"><div class="where"><span>${icon(key)}${h(shop ? shop + " · " + key : key)}${how ? ` (${how})` : ""}</span></div>
<div class="face face-${d.faces[cid]}"><h2 tabindex="-1">Use ${h(name)}</h2><p class="big">${fmt(pct)} back${amount ? ` <small>on ${usd(amount)}</small>` : ""}</p>
<p>${g(rate)}x ${matched ? "on " + h(key) : skipped || ranked.some(x => x[3]) ? "base rate" : "base rate (no card has a special rate for " + h(key) + " right now)"}${nt ? "<br>" + h(nt) : ""}</p>${noteLine(cid, rate, skipped)}`
      + (o ? `<p>${fmt(pct - credit)} at ${g(round2(rate * pvs[cid] * 100))}% + ${usd(credit)} ${h(o[2])} offer (${o[7] ? "spend " + usd(o[7]) + "+, " : ""}${o[4] ? "ends " + h(o[4]) : "no end date: check it’s still on"})</p>` : "")
      + (ownBest ? `<p>Not in your wallet? Your own best: ${h(ownBest[1])}, ${fmt(ownBest[0])}</p>` : "") + "</div>"
      + hits.map(([, c, m, deal, end, , , sp]) => `<p class="offer"${end ? ` data-ends=${h(end)}` : ""}>🎁 <b>${h(m)}</b>: ${h(deal)} `
        + `${c ? "on " + h(c) : "(store’s own deal)"} <span class=muted>(${end ? "ends " + h(end) : "no end date"})`
        + `${amount && sp && amount < sp ? `; needs ${usd(sp)}+; you said ${usd(amount)}` : ""}</span></p>`).join("")
      + (found.length == 1 ? d.loyalty.filter(l => l[0] == found[0][0].toLowerCase()).map(l => "<div>" + l[1] + "</div>").join("") : "") + "</div>");
    if (ranked.length > 1) {  // as other_cards(): the next 3, the rest folded
      const bars = ranked.slice(1).map(([v, n, r, m, note, c, , , sk]) =>
        `<li><span>${h(n)}<br><span class="muted">${g(r)}x ${m ? "on " + h(key) : "base"}${note ? " · " + h(note) : ""}</span></span>`
        + `<b>${fmt(v)}</b><i style="width:${pct ? Math.round(100 * v / pct) : 0}%"></i>${noteLine(c, r, sk)}</li>`), ul = x => `<ul class="bars">${x.join("")}</ul>`;
      b.push('<h3 class="sub">Other cards</h3>' + ul(bars.slice(0, 3))
        + (bars.length > 3 ? `<details class="rest"><summary>All ${bars.length} other cards</summary>${ul(bars.slice(3))}</details>` : ""));
    }
    b.splice(at, b.length, `<div class="cols"><div>${b[at]}</div><div>${b.slice(at + 1).join("")}</div></div>`);  // as cols()
    label = "Wrong category? Pick the right one";
  } else if (found.length) {
    b.push('<article class="hero"><h2 tabindex="-1">Which store?</h2><ul>' + found.map(([n]) =>
      `<li><a class="go" href="/?${h(new URLSearchParams({q: n, ...keep}))}">${h(n)}</a></li>`).join("") + "</ul></article>");
  } else if (q) {
    b.push(`<article class="hero"><h2 tabindex="-1">What kind of store is ${h(q)}?</h2><p>Tap a category below.</p></article>`);
    label = "";
  } else {
    const tiles = [...new Set(d.rules.filter(r => active(r[3], r[4], today)).map(r => r[1]))].sort().filter(c => !d.tiles_off.includes(c)), base = rank(cards, [], "", today)[0];
    b.push('<h2 class="sub">Your best card by category</h2><div class="tiles">' + tiles.map(c => [c, rank(cards, d.rules, c, today)[0]])
      .map(([c, [v, n]]) => `<a class="tile go" href="/?${h(new URLSearchParams({q: c}))}"><span>${icon(c)}${h(c)}</span>`
        + `<span class="pct">${g(v)}%</span><span class="muted">${h(n)}</span></a>`).join("")
      + `<div class="tile"><span>everything else</span><span class="pct">${g(base[0])}%</span><span class="muted">${h(base[1])}</span></div></div>`);
    label = "More categories:"; skip = new Set(tiles);
  }
  const chips = d.cats.filter(([c]) => !skip.has(c)).map(([c, words]) =>
    `<a class="chip" href="/?${h(new URLSearchParams(shop ? {q: c, at: shop, ...keep} : {q: c, ...keep}))}" data-words="${h(words)}"`
    + `${c == key ? " aria-current=true" : ""}>${icon(c)}${h(c)}</a>`).join("");  // as chip_box(): folded under an answer
  return b.join("") + (key ? `<details id="chips"><summary>${label}</summary>${chips}</details>` : `<div id="chips"><p class="muted">${label}</p>${chips}</div>`);
}
"""

FIND_JS = """<script>""" + RANK_JS + """
// offline: the data copy PAGE_JS saved, if it is this login's
function fromCopy(url) {
  let d;
  try { d = JSON.parse(localStorage.getItem("card-data")); } catch {}
  return d && d.me === res.dataset.me ? offlineAnswer(url, d, /(^|; *)mine=1(;|$)/.test(document.cookie)) : null;
}
// Search and chips swap the answer in place; without this script the links and the form still work.
const res = document.getElementById("results"), qbox = document.getElementById("q"), abox = document.getElementById("a"), go = document.querySelector("#find button");
async function show(url, push) {
  res.setAttribute("aria-busy", "true");
  try {
    const r = await fetch(url + (url.includes("?") ? "&" : "?") + "part=1").catch(() => null);
    // no answer, or the server or network is down (5xx): the data copy's; a login redirect (not ok) loads the page
    const html = !r || r.status >= 500 ? fromCopy(url) : r.ok ? await r.text() : null;
    if (html == null) throw new Error(r?.status);
    res.innerHTML = html;
    offline();
    if (push) history.pushState(null, "", url);
    res.querySelector("h2")?.focus();
  } catch { location.href = url; }
  res.removeAttribute("aria-busy"); go.removeAttribute("aria-busy");
}
document.addEventListener("click", ev => {
  const a = ev.target.closest("a.chip, a.go");
  if (!a || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button) return;
  ev.preventDefault();
  const u = new URL(a.href);
  qbox.value = u.searchParams.get("at") || u.searchParams.get("q");
  if (a.classList.contains("chip")) abox.value.trim() ? u.searchParams.set("a", abox.value.trim()) : u.searchParams.delete("a");
  show(u.pathname + u.search, true);
});
document.getElementById("find").addEventListener("submit", ev => {
  ev.preventDefault();
  const a = abox.value.trim();
  if (qbox.value.trim()) show("/?" + new URLSearchParams(a ? {q: qbox.value.trim(), a} : {q: qbox.value.trim()}), true);
});
qbox.addEventListener("input", () => {  // typing narrows the chips to matching categories
  const t = qbox.value.trim().toLowerCase();
  document.querySelectorAll("#chips a.chip").forEach(a => a.hidden = t && !a.dataset.words.includes(t));
});
addEventListener("popstate", () => show(location.pathname + location.search, false));
// opened offline at /?q=…: the service worker gave the saved Which card page; draw this answer from the data copy
if (document.querySelector("main > p.offline") && location.search) {
  const html = fromCopy(location.href), u = new URLSearchParams(location.search);
  if (html != null) {
    document.querySelector("main > p.offline").remove();
    res.innerHTML = html;
    qbox.value = u.get("at") || u.get("q") || ""; abox.value = u.get("a") || "";
    offline();
  }
}
document.addEventListener("change", ev => {  // F5: remembered on this device; the server reads the cookie
  if (ev.target.id !== "shared") return;
  document.cookie = "mine=1; path=/; max-age=" + (ev.target.checked ? 0 : 31536000) + "; samesite=lax";
  show(location.pathname + location.search, false);
});
const places = document.getElementById("places");
document.getElementById("near").onclick = ev => {
  if (!navigator.geolocation) return places.textContent = "This browser can't share location.";
  places.textContent = "Finding you…"; ev.target.setAttribute("aria-busy", "true");
  const done = () => ev.target.removeAttribute("aria-busy");
  navigator.geolocation.getCurrentPosition(
    p => fetch(`/near?lat=${p.coords.latitude}&lon=${p.coords.longitude}`).then(r => r.text())
      .then(h => places.innerHTML = h).catch(() => places.textContent = "Couldn't look up nearby places.").finally(done),
    err => { done(); places.textContent = err.code === 1
      ? "Location permission is off for this site (it only works on the https address)."
      : "Couldn't get your location."; },
    {enableHighAccuracy: true, timeout: 15000, maximumAge: 60000});
};
</script>"""


def ends_in(end, today):
    days = (date.fromisoformat(end) - today).days
    return "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days"


def live_offers(con, me, today, store=None):
    """[(id, card name or None, merchant, deal, ends, added, card_id, spend, back, back_pct, cap)] of the offers :me sees that haven't ended, soonest end first;
    with `store` (lower case) only those whose merchant matches it (one name inside the other, as the answer matches)."""
    nicks = prefs(con, me)["nicks"]
    return [(r[0], nicks.get(str(r[6])) or r[1], *r[2:]) for r in con.execute(f"""select o.id, c.name, o.merchant, o.deal, o.ends, o.added, o.card_id, o.spend, o.back, o.back_pct, o.cap
        from offers o left join cards c on c.id = o.card_id
        where {OFFER_VISIBLE} and (o.ends is null or o.ends >= :today)
        and (:store is null or o.merchant != '' and (instr(lower(o.merchant), :store) or instr(:store, lower(o.merchant))))
        order by o.ends is null, o.ends, o.merchant""", {"me": me, "today": today.isoformat(), "store": store})]


def offer_items(rows, today):
    """The Offers list lines (with ✕) for live_offers() rows."""
    def when(end, added):
        if end:
            return "ends " + ends_in(end, today)
        old = (today - date.fromisoformat(added)).days if added else 0
        return "no end date" + (f" · added {old} days ago: still on?" if old > 60 else "")
    return '<ul class="offers">' + "".join(
        f'''<li><span>{f'<a href="/?{e(urllib.parse.urlencode({"q": m}))}"><b>{e(m)}</b></a>' if m else "<b>Any store</b>"}: {e(d)}<br>
<span class="muted">{"💳 " + e(c) if c else "🏪 store’s own deal"} · {when(end, added)}</span></span><form method="post" action="/offers/delete"
onsubmit="return confirm('Delete this offer? Everyone who sees it loses it too.')"><input type="hidden" name="id" value="{i}">
<button class="small" aria-label="Delete {e(m)} offer">✕</button></form></li>''' for i, c, m, d, end, added, *_ in rows) + "</ul>"


def offline_data(con, me):
    """GET /data.json (offline-b): what Which card needs to answer on this phone without the app, only rows :me may see
    (the same queries as results()). FIND_JS ranks it when the app can't be reached."""
    cards, rules = card_rows(con, me)
    return {"me": me, "cards": cards, "rules": rules, "tiles_off": prefs(con, me)["tiles_off"],
            "faces": {i: face(n) for i, n in con.execute(f"select id, name from cards c where {VISIBLE}", {"me": me})},
            "offers": live_offers(con, me, date.today()),
            "notes": con.execute(f"""select n.store, n.card_id, n.rate, n.earned, n.by, n.at from notes n
                join cards c on c.id = n.card_id where {VISIBLE}""", {"me": me}).fetchall(),
            "stores": con.execute(f"select name, category from stores s where {STORE_VISIBLE} order by owner != :me, name",
                                  {"me": me}).fetchall(),
            "loyalty": [(s.lower(), loyalty_button(*row)) for s, *row in con.execute(
                f"""select s.name, l.id, s.name, l.holder, l.number, l.format from loyalty l join stores s on s.id = l.store_id
                where {STORE_VISIBLE} order by s.owner != :me, l.id""", {"me": me})],
            "cats": [(c, chip_words(c)) for c in all_categories(con, me)], "aliases": ALIASES, "icons": CATEGORY_ICON}


def home(con, me, q, at="", site="", mine_only=False, a=""):
    return f'''<form id="find" method="get" role="search"><label for="q">What are you buying, or where?</label>
<fieldset role="group"><input id="q" name="q" list="cats" value="{e(at or q)}" autocomplete="off"
 placeholder="e.g. Safeway"><button>Go</button></fieldset>
<label class="amount">About $ <input id="a" name="a" inputmode="decimal" value="{e(a)}" autocomplete="off"
 placeholder="optional" aria-label="About how much? (optional)"></label>
<datalist id="cats">{"".join(f'<option value="{e(c)}">' for c in all_categories(con, me) + [n for (n,) in con.execute(
    f"select distinct name from stores s where {STORE_VISIBLE} order by name", {"me": me})])}</datalist></form>
<p{"" if prefs(con, me)["places"] else " hidden"}><button type="button" id="near" class="quiet">📍 Where am I?</button></p><div id="places" role="status"></div>
<section id="results" aria-live="polite" data-me="{e(me)}">{results(con, me, q, at, site, mine_only, a)}</section>''' + FIND_JS


def offers_page(con, me, pre):
    """One way to add an offer (from a link, or by hand: a card, a store, or a card at a store), the saved offers by
    when they end, and deal posts for your cards and your stores. `pre` fills the form: card, merchant, deal, ends."""
    today, p = date.today(), prefs(con, me)
    cards = con.execute(f"select id, name, news_term from cards c where {VISIBLE} order by name", {"me": me}).fetchall()
    stores = [n for (n,) in con.execute(f"select distinct name from stores s where {STORE_VISIBLE} order by name", {"me": me})]
    offers = live_offers(con, me, today)
    nums = pre if any(pre.get(k) for k in OFFER_NUMS) else deal_numbers(pre.get("deal", ""))
    b = ["<h1>Offers</h1>", f'''<details id="add"{" open" if not offers or any(pre.values()) else ""}><summary>＋ Add an offer</summary>
<form method="get" action="/read"><label for="from-link">From a link</label><fieldset role="group"><input id="from-link" name="url"
 type="url" required placeholder="https://… a deal page or post"><button>Open</button></fieldset></form>
<p class="muted">The page opens here: select the offer in it and the AI fills the form below. Your bank’s offers page needs
its login, so add those by hand.</p>
<form method="post" action="/offers"><p class="muted">For a card, a store, or a card at a store: fill one or both.</p>
<label>Card <select name="card_id">{card_options(con, me, pre.get("card", ""), "No card (the store’s own deal)")}</select></label>
<label>Store <input name="merchant" maxlength="80" list="store-names" placeholder="Empty: any store" value="{e(pre.get("merchant", ""))}"></label>
<datalist id="store-names">{"".join(f'<option value="{e(n)}">' for n in stores)}</datalist>
<label>Deal <input name="deal" required maxlength="160" placeholder="10% back, up to $20" value="{e(pre.get("deal", ""))}"></label>
<label>Spend at least $ (optional) <input name="spend" type="number" inputmode="decimal" min="0" step="0.01" value="{e(nums.get("spend", ""))}"></label>
<label>You get back (optional)</label><fieldset role="group"><input name="back" type="number" inputmode="decimal" min="0" step="0.01"
 aria-label="You get back" value="{e(nums.get("back", ""))}"><select name="back_pct" aria-label="Dollars or percent">
<option value="">$</option><option value="1"{" selected" if nums.get("back_pct") == "1" else ""}>%</option></select></fieldset>
<label>Up to $ (only for %) <input name="cap" type="number" inputmode="decimal" min="0" step="0.01" value="{e(nums.get("cap", ""))}"></label>
<label>Ends (optional) <input name="ends" type="date" min="{today.isoformat()}" value="{e(pre.get("ends", ""))}"></label>
<button>Add offer</button></form></details>''']
    week = (today + timedelta(days=p["soon_days"])).isoformat()
    soon = [o for o in offers if o[4] and o[4] <= week]
    later = [o for o in offers if o not in soon]
    within = "a week" if p["soon_days"] == 7 else str(p["soon_days"]) + " days"
    left_at = len(b)
    b.append(f"<h2>Ending within {within} ({len(soon)})</h2>" + (offer_items(soon, today) if soon else
             "<p class=muted>Nothing saved ends soon.</p>" if offers else "<p class=muted>No saved offers yet. Add one above, or from a post below.</p>"))
    if later:
        b.append(fold("o-saved", f"Your other saved offers ({len(later)})", "later or no end date", offer_items(later, today)))
    right_at = len(b)
    b.append("<h2>Out there</h2><p class=muted>Deal posts from the last "
             f"{p['post_months']} months that name your card or store. “Read here” shows one: select the offer and the AI fills the form.</p>")
    if cards:
        b.append(f'<details class="keep section" id="o-cards"><summary><b>Card offers</b> <span class=muted>{len(cards)} cards</span></summary>')
    for i, n, term in cards:  # under each card: its bank's offer list (if Doctor of Credit has one), then its deals
        shown = p["nicks"].get(str(i)) or n
        b += [lazy_posts(f"{shown}: {heading} (Doctor of Credit)", tag=tag, card=i)
              for tag, (heading, words) in offer_tags(p).items() if any(w in n.lower() for w in words)]
        b.append(lazy_posts(f"{shown}: deals", q=term or card_term(n), card=i))
    if cards:
        b.append("</details>")
    if stores:
        b.append(fold("o-stores", "Store deals", f"{len(stores)} stores",
                      *(lazy_posts(f"{n}: deals", q=n, merchant=n) for n in stores)))
    if p["portals"]:
        b.append(fold("o-portals", "Shopping portal deals", "for buying online",
                      *(lazy_posts(f"{h} (Doctor of Credit)", tag=t) for t, h in PORTAL_TAGS.items())))
    b[left_at:] = [cols("".join(b[left_at:right_at]), "".join(b[right_at:]))]  # wide screen: yours | out there
    return "".join(b)


def settings_page(con, me, note=""):
    """Settings: what this login's screens, searches and reminders use (prefs()), and a backup of their own data."""
    p = prefs(con, me)
    box = lambda name, value, on, label: (f'<label><input type="checkbox" name="{name}" value="{e(value)}"{" checked" if on else ""}> '
                                         f'{label}</label>')
    form = lambda section, inner, button="Save": (f'<form method="post" action="/settings" id="{section}"><input type="hidden" name="section" '
                                                  f'value="{section}">{inner}<button>{button}</button></form>')
    remove = lambda section, value, label: (f'<form method="post" action="/settings" class="inline"><input type="hidden" name="section" '
                                            f'value="{section}"><input type="hidden" name="name" value="{e(value)}">{label} '
                                            f'<button class="small quiet">Remove</button></form>')
    ai_on = bool(LLM_BASE_URL and LLM_MODEL)
    ai_where = (f"{urllib.parse.urlsplit(LLM_BASE_URL).hostname}, model {', '.join(m.strip() for m in LLM_MODEL.split(',') if m.strip())}"
                if ai_on else "none set up (LLM_BASE_URL and LLM_MODEL in .env)")
    iso_today = date.today().isoformat()
    tiles = sorted({c for (c,) in con.execute(f"""select r.category from rules r join cards c on c.id = r.card_id where {VISIBLE}
        and (r.starts is null or r.starts <= :t) and (r.ends is null or r.ends >= :t)""", {"me": me, "t": iso_today})} | set(p["tiles_off"]))
    cards = con.execute(f"""select id, name || case when owner = :me then '' else ' (' || owner || '’s)' end from cards c
        where {VISIBLE} order by name""", {"me": me}).fetchall()
    n_cards = sum(1 for _, n in cards if not n.endswith("’s)"))
    n_stores = con.execute(f"select count(*) from stores s where {STORE_VISIBLE}", {"me": me}).fetchone()[0]
    look = len(needs_look(con, me, iso_today))
    row = lambda href, title, hint: (f'<a class="row" href="{href}"><b>{title}</b> <span class=muted>{hint}</span></a>')
    b = ['<div class="narrow"><h1>Settings</h1>', f'<p class="ok" role="status">{e(note)}</p>' if note else "",
         '<nav class="rows" aria-label="Set up">',
         row("/cards", "💳 Your cards", f"{len(cards)} · add, edit, share{f' · <b>{look} need a look</b>' if look else ''}"),
         row("/stores", "🏪 Stores and loyalty cards", f"{n_stores} · categories and barcodes"), "</nav>",
         fold("s-reminders", "🔔 Reminders", f"at {p['remind_hour']}:00 · {len(REMINDERS) - len(p['remind_off'])} of {len(REMINDERS)} kinds",
              form("reminders", '<label>Send them at <select name="hour">' + "".join(
                  f'<option value="{h}"{" selected" if h == p["remind_hour"] else ""}>{h}:00</option>' for h in range(24)) + "</select></label>"
                   + "".join(box("remind", k, k not in p["remind_off"], e(v)) for k, v in REMINDERS.items())),
              "<p><b>On this phone</b></p>" + PUSH_UI.replace("__KEY__", vapid_public()),
              '''<form method="post" action="/roundup"><button class="quiet">Check for a new quarter now</button>
<span class="muted">Looks at Doctor of Credit's quarterly post; also runs daily.</span></form>'''),
         fold("s-blogs", "📰 Blogs searched for deals", f"{len(blog_sources(p))} on",
              form("blogs", "".join(box("blog", n, n not in p["blogs_off"], f'{e(n)} <span class=muted>{e(urllib.parse.urlsplit(u).hostname)}</span>')
                                    for n, u in SOURCES.items())),
              "".join(f"<div>{remove('del_blog', n, e(n) + ' <span class=muted>' + e(urllib.parse.urlsplit(u).hostname) + '</span>')}</div>"
                      for n, u in p["my_blogs"]),
              '<p><b>＋ Add a blog</b></p><form method="post" action="/settings"><input type="hidden" name="section" value="add_blog">'
              '<label>Name <input name="name" required maxlength="40" placeholder="e.g. One Mile at a Time"></label>'
              '<label>Address <input name="url" type="url" required placeholder="https://onemileatatime.com/"></label>'
              '<p class="muted">Works with blogs that run WordPress (most deal blogs): the app checks the blog’s search before saving it.</p>'
              '<button class="quiet">Add blog</button></form>'),
         fold("s-tags", "🏦 Bank offer lists", f"{len(offer_tags(p))} on",
              '<p class=muted>Doctor of Credit’s list of a bank’s offers, shown on Offers for that bank’s cards.</p>',
              form("tags", "".join(box("tag", t, t not in p["tags_off"], e(h)) for t, (h, _) in OFFER_TAGS.items())),
              "".join(f"<div>{remove('del_tag', t, e(h) + ' <span class=muted>cards named “' + e(w) + '”</span>')}</div>" for t, h, w in p["my_tags"]),
              '<p><b>＋ Add a bank’s list</b></p><form method="post" action="/settings"><input type="hidden" name="section" value="add_tag">'
              '<label>Doctor of Credit tag or its address <input name="tag" required maxlength="120" placeholder="citi-merchant-offers"></label>'
              '<label>For cards whose name has <input name="word" required maxlength="30" placeholder="citi"></label>'
              '<p class="muted">Open the bank’s tag on doctorofcredit.com and copy the address (…/tag/<b>name</b>/).</p>'
              '<button class="quiet">Add list</button></form>'),
         fold("s-lookups", "🔌 Other lookups", "map, Wikidata, portals, AI",
              form("lookups", box("roundup", "1", p["roundup"], "Quarterly 5% categories: read Doctor of Credit’s roundup for your "
                                  "rotating cards (uses the AI)")
                   + box("places", "1", p["places"], "OpenStreetMap: 📍 Where am I, and a store’s type from the map")
                   + box("wikidata", "1", p["wikidata"], "Wikidata: a store’s type when the map doesn’t know it")
                   + box("portals", "1", p["portals"], "Shopping portals: Doctor of Credit’s portal deals on Offers, and a Cashback "
                         "Monitor link on a store’s answer")
                   + box("ai", "1", p["ai"], f"AI: reads pages and posts for you <span class=muted>({e(ai_where)})</span>")
                   + '<p class="muted">Off means nothing is sent there; you type the store’s type or the offer yourself.</p>')),
         fold("s-screens", "📱 Screens", f"{len([c for c in tiles if c not in p['tiles_off']])} tiles · {len(p['nicks'])} nicknames",
              "<p><b>Which card: tiles on the first screen</b> <span class=muted>(the rest stay as chips)</span></p>",
              form("tiles", "".join(f'<input type="hidden" name="listed" value="{e(c)}">' + box("tile", c, c not in p["tiles_off"], icon(c) + e(c))
                                    for c in tiles) or "<p class=muted>No card has a special rate yet.</p>"),
              "<p><b>Offers</b></p>",
              form("offers", f'<label>“Ending soon” means within <input name="soon_days" type="number" min="1" max="60" value="{p["soon_days"]}"'
                   ' inputmode="numeric" class="short"> days</label>'
                   f'<label>Show posts from the last <input name="post_months" type="number" min="1" max="24" value="{p["post_months"]}"'
                   ' inputmode="numeric" class="short"> months</label>'),
              "<p><b>Card nicknames</b> <span class=muted>(shown instead of the full name; empty = the card’s name)</span></p>",
              form("nicks", "".join(f'<label>{e(n)} <input name="nick_{i}" maxlength="30" value="{e(p["nicks"].get(str(i), ""))}"></label>'
                                    for i, n in cards) or "<p class=muted>No cards yet.</p>")),
         fold("s-backup", "💾 Backup", "download or restore",
              "<p class=muted>Your own cards (with rates), stores, loyalty cards, offers and these settings, as one file.</p>",
              '<p><a href="/settings/backup.json" download role="button" class="quiet">Download backup</a></p>'
              '<label>Restore from a backup file <input type="file" id="restore-file" accept=".json,application/json"></label>'
              '<p class="muted">Adds what’s missing (by card, store and offer name); nothing here is changed or deleted. Settings are replaced.</p>'
              '<button type="button" id="restore-go" class="quiet">Restore</button><p id="restore-note" role="status"></p>' + RESTORE_JS),
         '<p class="muted">Only for you: other logins keep their own settings.</p></div>']
    return "".join(b)


RESTORE_JS = """<script>
document.getElementById("restore-go").onclick = async () => {
  const f = document.getElementById("restore-file").files[0], out = document.getElementById("restore-note");
  if (!f) return out.textContent = "Pick a backup file first.";
  out.textContent = "Restoring…";
  try {
    const r = await fetch("/settings/restore", {method: "POST", headers: {"Content-Type": "application/json"}, body: await f.text()});
    out.textContent = await r.text();
  } catch (_) { out.textContent = "Couldn't reach the app."; }
};
</script>"""

TAG = re.compile(r"(?:https?://(?:www\.)?doctorofcredit\.com/tag/)?([a-z0-9-]{2,60})/?(?:feed/?)?")


def save_settings(con, me, f, multi):
    """POST /settings: one section of the Settings form -> saved; ValueError with what to fix."""
    p, s, on = prefs(con, me), f.get("section"), lambda k: multi.get(k, [])
    if s == "blogs":
        set_pref(con, me, "blogs_off", [n for n in SOURCES if n not in on("blog")])
    elif s == "add_blog":
        name, url = " ".join(f.get("name", "").split())[:40], f.get("url", "")
        u = urllib.parse.urlsplit(url)
        if not name or u.scheme != "https" or not u.hostname:
            raise ValueError("give the blog a name and its https:// address")
        if name in SOURCES or name in dict(p["my_blogs"]):
            raise ValueError(f"you already have a blog named {name}")
        if len(p["my_blogs"]) >= 10:
            raise ValueError("up to 10 blogs of your own")
        base = f"https://{u.netloc}{u.path.rstrip('/')}/"
        if feed(base + "?" + urllib.parse.urlencode({"s": "offer", "feed": "rss2"}), checked=True) is None:
            raise ValueError(f"couldn't search {u.hostname} (it works with WordPress blogs)")
        set_pref(con, me, "my_blogs", p["my_blogs"] + [[name, base]])
    elif s == "del_blog":
        set_pref(con, me, "my_blogs", [b for b in p["my_blogs"] if b[0] != f.get("name")])
    elif s == "tags":
        set_pref(con, me, "tags_off", [t for t in OFFER_TAGS if t not in on("tag")])
    elif s == "add_tag":
        m, word = TAG.fullmatch(f.get("tag", "").strip().lower()), " ".join(f.get("word", "").lower().split())[:30]
        if not m or not word:
            raise ValueError("give the tag (like citi-merchant-offers) and a word from the bank's card names")
        if m[1] in offer_tags(p) or m[1] in OFFER_TAGS:
            raise ValueError("that list is already there (tick it above if it's off)")
        if not feed(f"{DOC}tag/{m[1]}/feed/"):
            raise ValueError(f"Doctor of Credit has no posts tagged {m[1]}")
        set_pref(con, me, "my_tags", p["my_tags"] + [[m[1], m[1].replace("-", " ").title(), word]])
    elif s == "del_tag":
        set_pref(con, me, "my_tags", [t for t in p["my_tags"] if t[0] != f.get("name")])
    elif s == "lookups":
        for k in ("roundup", "places", "wikidata", "ai", "portals"):
            set_pref(con, me, k, k in multi)
    elif s == "reminders":
        set_pref(con, me, "remind_hour", int(number(f.get("hour", ""), "hour", 0, 23)))
        set_pref(con, me, "remind_off", [k for k in REMINDERS if k not in on("remind")])
    elif s == "tiles":
        listed = set(on("listed"))
        set_pref(con, me, "tiles_off", sorted((set(p["tiles_off"]) - listed) | (listed - set(on("tile")))))
    elif s == "offers":
        set_pref(con, me, "soon_days", int(number(f.get("soon_days", ""), "“ending soon” days", 1, 60)))
        set_pref(con, me, "post_months", int(number(f.get("post_months", ""), "months of posts", 1, 24)))
    elif s == "nicks":
        ids = [i for (i,) in con.execute(f"select id from cards c where {VISIBLE}", {"me": me})]
        set_pref(con, me, "nicks", {str(i): " ".join(f.get(f"nick_{i}", "").split())[:30] for i in ids if f.get(f"nick_{i}", "").strip()})
    else:
        raise ValueError("unknown settings form")


def backup(con, me):
    """GET /settings/backup.json: everything :me owns (not what others share with them), restore()'s input."""
    names = dict(con.execute(f"select id, name from cards c where {VISIBLE}", {"me": me}).fetchall())
    p = prefs(con, me)
    p["nicks"] = {names[int(i)]: n for i, n in p["nicks"].items() if int(i) in names}  # by name: ids differ in another database
    return {"card_picker_backup": 1, "made": date.today().isoformat(), "login": me,
            "cards": [card_json(con, i) for (i,) in con.execute("select id from cards where owner = ? order by name", (me,))],
            "stores": [{"name": n, "category": c, "loyalty": [{"holder": h, "number": num, "format": fm} for h, num, fm in con.execute(
                "select holder, number, format from loyalty where store_id = ? order by id", (sid,))]}
                for sid, n, c in con.execute("select id, name, category from stores where owner = ? order by name", (me,)).fetchall()],
            "offers": [dict(zip(("card", "store", "merchant", "deal", "ends", "spend", "back", "back_pct", "cap", "added"), r))
                       for r in con.execute("""select c.name, s.name, o.merchant, o.deal, o.ends, o.spend, o.back, o.back_pct, o.cap, o.added
                from offers o left join cards c on c.id = o.card_id left join stores s on s.id = o.store_id
                where c.owner = :me or s.owner = :me order by o.id""", {"me": me})],
            "settings": p}


def restore(con, me, data):
    """A backup() file -> adds to :me what isn't there yet (cards by name, stores by name, loyalty cards by number,
    offers by card/store and deal); changes and deletes nothing. Settings are replaced, each value checked.
    Returns a summary line; ValueError if the file isn't a backup."""
    if not isinstance(data, dict) or data.get("card_picker_backup") != 1:
        raise ValueError("That isn't a card picker backup file.")
    n = dict.fromkeys(("cards", "stores", "loyalty cards", "offers"), 0)
    text = lambda v, k: " ".join(str(v or "").split())[:k]
    opt = lambda v, label, hi: None if v in (None, "") else number(str(v), label, 0, hi)
    day = lambda v: iso(str(v)) if v else None
    for c in data.get("cards") or []:
        name = text(c.get("name"), 100)
        if not name or con.execute("select 1 from cards where owner = ? and name = ?", (me, name)).fetchone():
            continue
        rules = [(text(r.get("category"), 80).lower(), number(str(r.get("rate")), "rate", 0, 100), day(r.get("starts")),
                  day(r.get("ends")), text(r.get("notes"), 200), text(r.get("quote"), 500)) for r in c.get("categories") or []]
        cid = con.execute("""insert into cards(owner, name, base_rate, point_value, doc_tag, rotating, source_url, base_quote)
            values (?,?,?,?,?,?,?,?)""", (me, name, number(str(c.get("base_rate", 1)), "base rate", 0, 100),
                                          number(str(c.get("point_value", 0.01)), "point value", 0, 1), text(c.get("doc_tag"), 80),
                                          int(bool(c.get("rotating"))), text(c.get("source_url"), 500), text(c.get("base_quote"), 500))).lastrowid
        con.executemany("insert into rules(card_id, category, rate, starts, ends, notes, quote) values (?,?,?,?,?,?,?)",
                        [(cid, *r) for r in rules if r[0]])
        log_change(con, cid, name, "created", me, "backup", text(c.get("source_url"), 500), [f"{len(rules)} rates from a backup"])
        n["cards"] += 1
    for st in data.get("stores") or []:
        name = text(st.get("name"), 80)
        if not name:
            continue
        row = con.execute("select id from stores where owner = ? and lower(name) = lower(?)", (me, name)).fetchone()
        sid = row[0] if row else con.execute("insert into stores(owner, name, category) values (?,?,?)",
                                             (me, name, text(st.get("category"), 80).lower())).lastrowid
        n["stores"] += not row
        for l in st.get("loyalty") or []:
            fmt = l.get("format") if l.get("format") in BARCODES else "code_128"
            num = loyalty_number(fmt, text(l.get("number"), 80))
            if not con.execute("select 1 from loyalty where store_id = ? and number = ?", (sid, num)).fetchone():
                con.execute("insert into loyalty(store_id, holder, number, format) values (?,?,?,?)", (sid, text(l.get("holder"), 80), num, fmt))
                n["loyalty cards"] += 1
    for o in data.get("offers") or []:
        cid = con.execute("select id from cards where owner = ? and name = ?", (me, text(o.get("card"), 100))).fetchone() if o.get("card") else None
        sid = con.execute("select id from stores where owner = ? and name = ?", (me, text(o.get("store"), 80))).fetchone() if o.get("store") else None
        merchant, deal = text(o.get("merchant"), 80), text(o.get("deal"), 160)
        if not deal or not (cid or sid) or con.execute("select 1 from offers where card_id is ? and store_id is ? and merchant = ? and deal = ?",
                                                        (cid and cid[0], sid and sid[0], merchant, deal)).fetchone():
            continue
        con.execute("""insert into offers(card_id, store_id, merchant, deal, ends, spend, back, back_pct, cap, added)
            values (?,?,?,?,?,?,?,?,?,?)""", (cid and cid[0], sid and sid[0], merchant, deal, day(o.get("ends")),
                                              opt(o.get("spend"), "spend", 1e6), opt(o.get("back"), "back", 1e6), int(bool(o.get("back_pct"))),
                                              opt(o.get("cap"), "cap", 1e6), day(o.get("added")) or date.today().isoformat()))
        n["offers"] += 1
    got = data.get("settings")
    if isinstance(got, dict):
        names = {nm: i for i, nm in con.execute(f"select id, name from cards c where {VISIBLE}", {"me": me})}
        for k, d in DEFAULTS.items():
            v = got.get(k, d)
            try:
                if type(v) is not type(d):
                    continue
                if k == "nicks":
                    v = {str(names[c]): text(x, 30) for c, x in v.items() if c in names and text(x, 30)}
                elif k == "my_blogs":
                    v = [[text(a, 40), u] for a, u in v[:10] if text(a, 40) and re.fullmatch(r"https://[\w.-]+(?::\d+)?/[\w./~-]*", u)]
                elif k == "my_tags":
                    v = [[t, t.replace("-", " ").title(), text(w, 30)] for t, _, w in v[:20] if TAG.fullmatch(t) and text(w, 30)]
                elif isinstance(d, list):
                    v = [text(x, 80) for x in v][:200]
                elif k in ("remind_hour", "soon_days", "post_months"):
                    v = int(number(str(v), k, *{"remind_hour": (0, 23), "soon_days": (1, 60), "post_months": (1, 24)}[k]))
                set_pref(con, me, k, v)
            except (ValueError, TypeError, AttributeError):  # one odd value keeps its old setting
                continue
    return "Restored: " + ", ".join(f"{v} {k}" for k, v in n.items()) + ", and your settings."


def stores_page(con, me, sid, pre):
    """Your stores and the form to add one (filled from `pre`: name, category, error); or, with `sid`, one store's page."""
    cur = con.execute(f"select id, owner, name, category from stores s where s.id = :id and {STORE_VISIBLE}",
                      {"id": sid, "me": me}).fetchone() if sid else None
    err = pre.get("error", "")
    dup = con.execute("select id, name from stores where owner = ? and lower(name) = lower(?)",
                      (me, pre.get("name", ""))).fetchone() if err else None
    msg = (f'<p class="err" role="alert">{e(err)}' + (f' <a href="/stores?id={dup[0]}">Open {e(dup[1])}</a>' if dup else "")
           + "</p>") if err else ""

    def cat_select(selected):
        return '<select name="category"><option value="">Guess it (from the map)</option>' + "".join(
            f'<option{" selected" if c == selected else ""}>{e(c)}</option>' for c in all_categories(con, me)) + "</select>"

    if cur:  # one store; M3, M5 and M9 add their sections (offers, loyalty cards, notes) below the name
        i, owner, name, cat = cur
        b = ['<p><a href="/stores">← All stores</a></p>', f"<h1>{e(name)}</h1>", "" if owner == me else msg,
             f'<p>{icon(cat) if cat else ""}{e(cat or "category not set: guessed when you ask Which card")}'
             + ("" if owner == me else f' <span class="muted">· shared by {e(owner)}</span>') + "</p>"]
        offers = live_offers(con, me, date.today(), name.lower())
        b.append("<h2>Offers</h2>" + (offer_items(offers, date.today()) if offers else f"<p class=muted>No offers for {e(name)}.</p>")
                 + f'<p><a href="/offers?{e(urllib.parse.urlencode({"merchant": name}))}#add">＋ Add an offer for {e(name)}</a></p>')
        notes = con.execute(f"""select c.id, c.name, c.owner = :me, n.rate, n.earned, n.at, n.by from notes n
            join cards c on c.id = n.card_id where {VISIBLE} and n.store = :s order by n.at desc""", {"me": me, "s": name.lower()}).fetchall()
        b.append("<h2>Notes</h2>" + ('<ul class="offers">' + "".join(
            f'<li><span><b>{e(cn)}</b>: {"earned" if ok else "didn’t earn"} {r:g}x here<br><span class="muted">{e(at)} · {e(by)}</span></span>'
            + (f'<form method="post" action="/notes/delete"><input type="hidden" name="store" value="{e(name.lower())}">'
               f'<input type="hidden" name="card_id" value="{c}"><input type="hidden" name="next" value="/stores?id={i}">'
               '<button class="small quiet">Remove note</button></form>' if mine or by == me else "") + "</li>"
            for c, cn, mine, r, ok, at, by in notes) + "</ul>" if notes else
            "<p class=muted>No notes. On this store's answer, tap “Didn’t get …x here?” under a card when its bonus rate didn’t come.</p>"))
        loyal = con.execute("select id, holder, number, format from loyalty where store_id = ? order by id", (i,)).fetchall()

        def mine_err(lid):  # the error is this card's Edit form's
            return "format" in pre and pre.get("lid") == str(lid)
        b.append("<h2>Loyalty cards</h2>" + ("" if loyal else "<p class=muted>No loyalty card saved.</p>") + "".join(
            f'<div class="actions">{loyalty_button(l, name, h, n, fm)}<span class="muted">{e(BARCODES.get(fm, ("number only",))[0])}'
            f' · {e(n)}</span>' + (f'''<details{" open" if mine_err(l) else ""}><summary class="muted">Edit {e(h)}’s card</summary>{msg if mine_err(l) else ""}
<form method="post" action="/loyalty" data-preview><input type="hidden" name="store_id" value="{i}"><input type="hidden" name="id" value="{l}">
{loyalty_fields(f"L{l}", *((pre["number"], pre["format"], pre.get("holder", h)) if mine_err(l) else (n, fm, h)))}<button>Save changes</button></form>
<form method="post" action="/loyalty/delete"><input type="hidden" name="id" value="{l}"><button class="del small">✕ Delete {e(h)}’s loyalty card</button></form></details>'''
                                     if owner == me else "") + "</div>" for l, h, n, fm in loyal))
        if owner == me:  # the add form; a loyalty error (pre has "format") shows above it, not in Edit
            lmsg, picked = (msg, pre.get("format")) if "format" in pre and not pre.get("lid") else ("", "code_128")
            b.append(f'''<details id="loyalty"{" open" if lmsg or not loyal else ""}><summary>＋ Add loyalty card</summary>{lmsg}
<form method="post" action="/loyalty" data-preview><input type="hidden" name="store_id" value="{i}">
<p><button type="button" id="scan" class="quiet" hidden>📷 Scan it</button> <button type="button" id="shot" class="quiet" hidden>🖼 From a screenshot</button><input type="file" id="shot-file" accept="image/*" hidden></p>
<video id="cam" hidden playsinline muted style="width:100%"></video><p id="scanned" role="status"></p>
{loyalty_fields("add", pre.get("number", "") if lmsg else "", picked, pre.get("holder", me) if lmsg else me)}
<button>Save loyalty card</button></form></details>''' + SCAN_JS + PREVIEW_JS)
            if "format" in pre:  # the error was the loyalty form's
                msg = err = ""
            shared = [u for (u,) in con.execute("select username from store_shares where store_id = ? order by 1", (i,))]
            b.append(f'''<details{" open" if err else ""}><summary>Edit {e(name)}</summary>{msg}<form method="post" action="/stores">
<input type="hidden" name="id" value="{i}"><label>Name <input name="name" required maxlength="80" value="{e(pre.get("name") or name)}"></label>
<label>Category {cat_select(pre.get("category", "") if pre.get("name") else cat)}</label><button>Save store</button></form></details>''')
            b.append(f"<details{' open' if shared else ''}><summary>Share {e(name)}{f' ({len(shared)})' if shared else ''}</summary><p class=muted>People you share with see this store, show its loyalty cards "
                     "and can add and remove its offers. Only you can edit or delete it.</p>"
                     + "".join(f'''<div class="actions"><span>{e(u)}</span><form class="inline" method="post" action="/shares/remove">
<input type="hidden" name="store_id" value="{i}"><input type="hidden" name="username" value="{e(u)}">
<button aria-label="Stop sharing with {e(u)}" class="quiet">Stop sharing</button></form></div>''' for u in shared)
                     + f'''<form method="post" action="/shares/add"><input type="hidden" name="store_id" value="{i}">
<label>Their login name <input name="username" required maxlength="100" autocomplete="off"></label>
<button>Share</button> <span class=muted>Your login name is <b>{e(me)}</b>.</span></form></details>''')
            b.append(f'''<hr><details><summary>Other actions</summary><form method="post" action="/stores/delete"
onsubmit="return confirm('Delete this store, its loyalty cards and its own offers? People you share it with lose it too.')">
<input type="hidden" name="id" value="{i}"><button class="del">Delete {e(name)}</button></form></details>''')
        return "".join(b)
    rows = con.execute(f"select id, name, category, owner from stores s where {STORE_VISIBLE} order by owner != :me, lower(name)",
                       {"me": me}).fetchall()
    b = [BACK, "<h1>Stores</h1>", "<p class=muted>No stores yet. Add the shops where you show a loyalty card or get deals.</p>"
         if not rows else '<ul class="offers">' + "".join(
        f'<li><span><a href="/stores?id={i}"><b>{e(n)}</b></a><br><span class="muted">{icon(c) if c else ""}{e(c or "category not set")}'
        f'{"" if o == me else " · shared by " + e(o)}</span></span></li>' for i, n, c, o in rows) + "</ul>"]
    b.append(f'''<details id="add"{" open" if not rows or any(pre.values()) else ""}><summary>＋ Add a store</summary>{msg}
<form method="post" action="/stores">
<label>Name <input name="name" required maxlength="80" placeholder="Safeway" value="{e(pre.get("name", ""))}"></label>
<label>Category {cat_select(pre.get("category", ""))}</label>
<button>Save store</button></form></details>''')
    return "".join(b)


SCAN_JS = """<script src="/barcode-detector.js"></script><script>
// "Scan it" (store page only, so the scanner files load nowhere else): the camera reads the barcode into Number and
// Barcode type. Without the scanner script the button stays hidden; typing always works.
if (window.BarcodeDetectionAPI) {
  const scan = document.getElementById("scan"), video = document.getElementById("cam"), say = document.getElementById("scanned"), f = scan.form;
  BarcodeDetectionAPI.prepareZXingModule({overrides: {locateFile: (p, pre) => p.endsWith(".wasm") ? "/zxing_reader.wasm" : pre + p}});
  let stop = null;
  const found = hit => {
    const fmt = hit.format == "pdf417" ? "pdf_417" : hit.format, known = [...f.format.options].some(o => o.value == fmt);
    f.number.value = hit.rawValue;
    f.format.value = known ? fmt : "none";
    f.format.dispatchEvent(new Event("change"));
    say.textContent = known ? "Read it. Check the number against the card, then Save loyalty card."
      : `Read the number, but this app can't draw a ${hit.format} barcode. It will show as the number only.`;
  };
  // a screenshot of the store's app or a Wallet pass: read on the phone, never uploaded
  const shot = document.getElementById("shot"), file = document.getElementById("shot-file");
  shot.hidden = false;
  shot.onclick = () => file.click();
  file.onchange = async () => {
    if (!file.files[0]) return;
    say.textContent = "Reading the picture…";
    const [hit] = await createImageBitmap(file.files[0]).then(b => new BarcodeDetectionAPI.BarcodeDetector().detect(b)).catch(() => []);
    file.value = "";
    if (hit) return found(hit);
    say.textContent = "No barcode found in that picture. Crop it close to the barcode, or type the number.";
    f.number.focus();
  };
  scan.hidden = false;
  scan.onclick = async () => {
    if (stop) return stop();  // a second tap stops the camera
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({video: {facingMode: "environment"}});
    } catch {
      say.textContent = "Can't use the camera here. Type the number under the barcode instead.";
      return f.number.focus();
    }
    const det = new BarcodeDetectionAPI.BarcodeDetector();
    let busy = false;
    const t = setInterval(async () => {
      if (busy) return;
      busy = true;
      const [hit] = await det.detect(video).catch(() => []);
      busy = false;
      if (!hit || !stop) return;
      stop();
      found(hit);
    }, 300);
    stop = () => { clearInterval(t); stream.getTracks().forEach(k => k.stop()); video.hidden = true; stop = null; };
    addEventListener("pagehide", () => stop?.(), {once: true});
    video.srcObject = stream; video.hidden = false; video.play();
    say.textContent = "Point the camera at the barcode. Tap Scan it again to stop.";
  };
}
</script>"""

RULE_JS = """<script>
const rows = document.getElementById("rule-rows"), tpl = document.getElementById("rule-row");
const sync = row => { const sel = row.querySelector("select"), nw = row.querySelector(".new-cat");
  nw.hidden = sel.value !== "__new__"; nw.required = !nw.hidden; if (!nw.hidden) nw.focus(); };
rows.addEventListener("change", ev => { if (ev.target.tagName === "SELECT") sync(ev.target.closest(".rule")); });
rows.addEventListener("click", ev => { if (ev.target.classList.contains("del")) {
  ev.target.closest(".rule").remove(); document.getElementById("add-rule").focus(); } });
document.getElementById("add-rule").onclick = () => {
  rows.append(tpl.content.cloneNode(true)); rows.lastElementChild.querySelector("select").focus(); };
</script>"""


def open_picker():
    """The pick list of opencard-db's US cards, grouped by bank."""
    cards = opencards()
    if not cards:
        return '<p class="muted">Couldn\'t reach the open card database. Try again in a few minutes.</p>'
    return ('<form method="post" action="/cards/open"><label>Card name <input name="card" list="open-cards" required autocomplete="off"'
            ' placeholder="type a name, e.g. sapphire, then pick"></label><datalist id="open-cards">'
            + "".join(f'<option value="{e(label)}">' for label in sorted(open_labels(), key=str.lower))
            + """</datalist><button>Read its page and fill the form</button>
<span class="muted">Takes up to a minute. The rates are read from the bank's own page (✓/⚠); if that can't be read, they come from
the database, unchecked. Where the database's rates differ from the page, the note above the form lists them.
Annual fee and welcome offer come from the database. Card not in the list? Use "From the card's web page". Nothing is saved until you press Save.
Card data: <a href="https://github.com/thedavidweng/opencard-db" rel="noopener noreferrer" target="_blank">opencard-db</a>, CC BY 4.0.</span></form>""")


def check_line(check):
    """(quote, found_on_page) -> one line under a field, or nothing."""
    if not check:
        return ""
    quote, ok = check
    if ok == 2 and ok is not True:
        return f'<p class="ok">✓ you checked this yourself{": “" + e(quote) + "”" if quote else ""}</p>'
    if ok is None:
        return f'<p class="muted">not checked against a page yet: “{e(quote)}”</p>' if quote else ""
    return (f'<p class="ok">✓ page says: “{e(quote)}”</p>' if ok else
            f'<p class="warn">⚠ couldn\'t find this on the page, check it: “{e(quote or "no quote given")}”</p>')


def ok_field(name, ok):
    """The ✓/⚠ a form row sends back. On a ⚠ (or one you cleared) it's a choice, so you can clear the warning yourself."""
    if ok is False or (ok == 2 and ok is not True):
        return (f'<select name="{name}" aria-label="Page check"><option value="0">⚠ Not found on the page</option>'
                f'<option value="2"{" selected" if ok == 2 else ""}>✓ I checked it myself</option></select>')
    return f'<input type="hidden" name="{name}" value="{"" if ok is None else int(ok)}">'


def rule_row(options, cat="", rate="", st="", en="", notes="", check=None):
    if cat and cat not in options:  # e.g. an imported category that isn't in the list yet
        options = [*options, cat]
    opts = '<option value="">category…</option>' + "".join(
        f'<option{" selected" if c == cat else ""}>{e(c)}</option>' for c in options)
    quote, ok = check or ("", None)
    return f'''<div class="rule"><select name="r_cat" aria-label="Category">{opts}<option value="__new__">＋ New category…</option></select>
<input class="new-cat" name="r_new" maxlength="40" placeholder="new category name" aria-label="New category name" hidden>
<input name="r_rate" inputmode="decimal" size="4" placeholder="rate" aria-label="Rate" value="{e(rate)}">
<input name="r_notes" maxlength="200" placeholder="notes: e.g. only via the bank's travel site, $6k cap"
 aria-label="Notes for this category" value="{e(notes or "")}">
<input type="hidden" name="r_quote" value="{e(quote or "")}">{ok_field("r_ok", ok)}
<details{" open" if st or en else ""}><summary>dates</summary>
<label>from <input type="date" name="r_starts" value="{e(st or "")}"></label>
<label>until <input type="date" name="r_ends" value="{e(en or "")}"></label></details>
<button type="button" class="del" aria-label="Remove this category">✕</button>{check_line(check)}</div>'''


def source_link(url):
    return (f'<a href="{e(url)}" rel="noopener noreferrer" target="_blank">{e(urllib.parse.urlsplit(url).hostname or url)}</a>'
            if url else "")


def cards_page(con, me, edit, note="", prefill=None):
    """Your cards and the ways to add one; or, when editing or checking a filled form, that one card on its own."""
    today = date.today().isoformat()
    cur = con.execute("select id, name, base_rate, point_value, doc_tag, rotating, source_url, base_quote, base_ok, checked, "
                      "news_term, facts from cards where id = ? and owner = ?", (edit, me)).fetchone() if edit else None
    rules_of = lambda cid: con.execute("select category, rate, starts, ends, notes, quote, ok from rules where card_id = ? "
                                       "order by category, starts", (cid,)).fetchall()
    seen = lambda quote, ok: (quote, None if ok is None else 2 if ok == 2 else bool(ok)) if quote or ok == 2 else None
    err = prefill and prefill.get("error")
    msg = f'<p class="{"err" if err else "note"}" role="{"alert" if err else "status"}">{e(note)}</p>' if note else ""
    options = all_categories(con, me)

    def card_form(heading):
        name, base, pv, tag, rot, url, base_check, checked, news = "", "1", "0.01", "", False, "", None, "", ""
        rules = []
        if cur:
            name, base, pv, tag, rot, url, checked, news = cur[1], f"{cur[2]:g}", f"{cur[3]:g}", cur[4], cur[5], cur[6], cur[9], cur[10]
            base_check = seen(cur[7], cur[8])
            rules = [(*r[:5], seen(r[5], r[6])) for r in rules_of(cur[0])]
        checked_url = url
        if prefill:
            name, base, pv, tag, rules = (prefill[k] for k in ("name", "base", "pv", "tag", "rules"))
            rot, url, base_check, checked, checked_url, news = (prefill.get(k, d) for k, d in (
                ("rotating", False), ("source_url", ""), ("base_check", None), ("checked", ""), ("checked_url", ""), ("news", "")))
        facts = prefill.get("facts", "") if prefill else cur[11] if cur else ""
        row_html = "".join(rule_row(options, r[0], f"{r[1]:g}" if isinstance(r[1], float) else r[1], *r[2:])
                           for r in rules) or rule_row(options)
        base_quote, base_ok = base_check or ("", None)
        hidden = {"source": prefill.get("source", "form") if prefill else "form", "doc_tag": tag,
                  "id": prefill.get("id", "") if prefill else cur[0] if cur else "", "base_quote": base_quote or "",
                  "checked": checked, "checked_url": checked_url}
        return f'''{heading}<form method="post" action="/cards">
{msg if prefill else ""}{"".join(f'<input type="hidden" name="{k}" value="{e(str(v))}">' for k, v in hidden.items())}
<label>Name <input name="name" required maxlength="80" value="{e(name)}"{" autofocus" if prefill else ""}></label>
<label>Base rate (points or % on everything else) <input name="base_rate" inputmode="decimal" required value="{e(base)}"></label>
{check_line(base_check)}{ok_field("base_ok", base_ok)}
<label>What one point is worth in $ (cash back cards: 0.01; points cards: what you get for a point when you spend it)
<input name="point_value" inputmode="decimal" required value="{e(pv)}"></label>
<fieldset><legend>Categories: rate in points per $ or % back; dates only for limited-time rates</legend>
<div id="rule-rows">{row_html}</div>
<button type="button" id="add-rule" class="quiet">＋ Add category</button></fieldset>
<template id="rule-row">{rule_row(options)}</template>
<label><input type="checkbox" name="rotating" value="1"{" checked" if rot else ""}> Rotating categories
<span class=muted>(they change every quarter and you activate each one; the quarterly check looks only at these cards)</span></label>
<label>The card's page address (the bank's own page; the rates are checked against it once a week)
<input name="source_url" type="url" maxlength="500" placeholder="https://" value="{e(url)}"></label>
<label>Words to search the deal blogs for (optional{f"; left empty, “{e(card_term(name))}” is used" if name else ""})
<input name="news_term" maxlength="60" value="{e(news)}"></label>
<label>Annual fee and welcome offer (optional note, shown on the card)
<input name="facts" maxlength="300" value="{e(facts)}"></label>
<button>Save card</button> <span class=muted>{"Changing the name renames this card." if cur or (prefill and prefill.get("id"))
 else "Saving a name you already have updates that card."}</span></form>{RULE_JS}'''

    if cur or prefill:  # one card on its own screen
        title = e(prefill.get("heading", "Check imported card")) if prefill else "Edit " + e(cur[1])
        b = ['<p><a href="/cards">← All cards</a></p>', "" if prefill else msg, card_form(f'<h1 id="card-form">{title}</h1>')]
        if cur and not prefill:
            b.append("<h2>Check this card</h2>" + (f'''<div class="actions"><form method="post" action="/cards/check">
<input type="hidden" name="id" value="{cur[0]}"><button class="quiet">Check the rates against its page</button></form>
<form method="post" action="/cards/import"><input type="hidden" name="id" value="{cur[0]}">
<button class="quiet">Read the page again with AI</button></form></div>
<p class="muted">Checking looks for each rate's saved words on {source_link(cur[6])}{f" (last checked {e(cur[9])})" if cur[9] else ""}.
Reading again asks the AI for the rates the page shows now and fills this form for you to compare; nothing is saved until you press Save.</p>'''
                     if cur[6] else "<p class=muted>Add the card's page address above and save, then its rates can be checked.</p>"))
            shared = [u for (u,) in con.execute("select username from shares where card_id = ? order by 1", (cur[0],))]
            b.append(f"<h2>Share {e(cur[1])}</h2><p class=muted>People you share with see this card, its rates and offers, "
                     "can add and remove its offers and get its reminders. Only you can edit or delete it.</p>"
                     + "".join(f'''<div class="actions"><span>{e(u)}</span><form class="inline" method="post" action="/shares/remove">
<input type="hidden" name="card_id" value="{cur[0]}"><input type="hidden" name="username" value="{e(u)}">
<button aria-label="Stop sharing with {e(u)}" class="quiet">Stop sharing</button></form></div>''' for u in shared)
                     + f'''<form method="post" action="/shares/add"><input type="hidden" name="card_id" value="{cur[0]}">
<label>Their login name <input name="username" required maxlength="100" autocomplete="off"></label>
<button>Share</button> <span class=muted>Your login name is <b>{e(me)}</b>.</span></form>''')
            hist = con.execute("select at, action, source, url, changes from card_history where card_id = ? "
                               "order by id desc limit 50", (cur[0],)).fetchall()
            b.append(f"<hr><details><summary>History of {e(cur[1])}</summary>" + ("<p class=muted>No changes recorded yet.</p>" if not hist else
                "<table><tr><th>When</th><th>What</th><th>Changes</th></tr>" + "".join(
                    f"<tr><td>{e(at)}</td><td>{e(action)}<br><span class=muted>{e(src)} {source_link(u)}</span></td><td>{e(ch) or '—'}</td></tr>"
                    for at, action, src, u, ch in hist) + "</table>") + "</details>")
        return "".join(b)

    rows = con.execute(f"select id, name, base_rate, point_value, owner, rotating, source_url, checked, base_quote, base_ok, facts "
                       f"from cards c where {VISIBLE} order by owner != :me, name", {"me": me}).fetchall()
    b = [BACK, msg]
    look = needs_look(con, me, today)
    if look:  # folded when long, so the cards stay near the top
        b.append(f'<article><details{" open" if len(look) <= 3 else ""}><summary><b>Needs a look ({len(look)})</b></summary><ul>' + "".join(
            f'<li><a href="/cards?edit={i}">{e(n)}</a>: {e(what)}' + (
                f' <form class="inline" method="post" action="/cards/looked"><input type="hidden" name="id" value="{i}">'
                f'<button class="quiet small">Still right</button></form>' if what.startswith(STALE) else "") + "</li>"
            for i, n, what in look) + "</ul></details></article>")
    props = con.execute("""select p.id, c.name, p.category, p.rate, p.starts, p.ends, p.post_title, p.post_link
        from proposals p join cards c on c.id = p.card_id where c.owner = ? order by p.post_link, c.name""", (me,)).fetchall()
    if props:
        b.append("<article><h2>New quarter: review</h2><table><tr><th>Card</th><th>Category</th><th></th></tr>" + "".join(
            f'''<tr><td>{e(n)}<br><a class="muted" href="{e(link)}" rel="noopener noreferrer" target="_blank">{e(t)}</a></td>
<td>{e(cat)} {rate:g}x<br><span class=muted>{e(s)} to {e(en)}</span></td><td><form class="inline" method="post" action="/proposals">
<input type="hidden" name="id" value="{i}"><button name="do" value="apply">Apply</button>
<button name="do" value="dismiss" class="quiet">Dismiss</button></form></td></tr>'''
            for i, n, cat, rate, s, en, t, link in props) + "</table></article>")

    def card(i, n, base, pv, own, rot, url, checked, base_quote, base_ok, facts):
        rules = rules_of(i)
        tags = "".join(f'<span class="tag{" old" if r[3] and r[3] < today else ""}">{e(rule_label(*r[:5]))}</span>' for r in rules)
        cls, words = card_status(url, checked, [base_ok] * bool(base_quote) + [r[6] for r in rules if r[5]])
        facts = " · ".join(x for x in (facts or "").split(" · ") if not x.startswith("Welcome offer"))  # you hold it: no sign-up noise
        # folded to its face: the name and its best rates; tap for every rate, status and actions
        live = sorted((r for r in rules if active(r[2], r[3], today)), key=lambda r: -r[1])
        best = " · ".join(f"{r[1]:g}x {e(r[0])}" for r in live[:3]) + (f" · +{len(live) - 3} more" if len(live) > 3 else "")
        return f'''<article class="card"><details><summary class="face face-{face(n)}"><h3>{e(n)}</h3>
<p>{best + "<br>" if best else ""}{base:g}x on everything else{f" · shared by {e(own)}" if own != me else ""}{" · 🔄 rotating" if rot else ""}</p></summary>
<div class="body"><p>{tags or '<span class=muted>No categories yet.</span>'}</p><p class="muted">${pv:g} a point</p>{f'<p class="muted">{e(facts)}</p>' if facts else ""}<p><span class="badge {cls}">{e(words)}</span></p>
<div class="actions">{f'<a href="/cards?edit={i}" role="button" class="quiet small">Edit</a>' if own == me else ""}
<a href="/offers?card={i}#add" aria-label="Add an offer on {e(n)}">＋ Offer</a></div>
<details class="more"><summary class="muted">More</summary><div class="actions">
<a href="/cards/json?id={i}" target="_blank" aria-label="Card details as JSON for {e(n)}">Card details (JSON)</a>
{f"""<form class="inline" method="post" action="/cards/delete" onsubmit="return confirm('Delete this card, its offers and its history? People you share it with lose it too.')">
<input type="hidden" name="id" value="{i}"><button class="small del" aria-label="Delete {e(n)}">Delete card</button></form>""" if own == me else ""}</div></details></div></details></article>'''

    b.append(f'<h1>Your cards{f" ({len(rows)})" if rows else ""}</h1><p><a href="#add" role="button">＋ Add a card</a></p>'
             + ("<p class=muted>None yet. Add the cards you carry below.</p>" if not rows else
                '<p class="muted">Tap a card for all its rates, Edit and more.</p><div class="cards">' + "".join(card(*r) for r in rows) + "</div>"))
    if any(r[4] == me and r[6] for r in rows):
        b.append('''<form method="post" action="/cards/check"><button class="quiet">Check all rates against their pages</button>
<span class="muted">Also runs by itself once a week per card.</span></form>''')

    b.append('<h2 id="add">Add a card</h2>')
    b.append(f'''<details name="add"{" open" if not rows else ""} class="lazy" data-src="/cards/open?part=1" data-wait="Getting the card list…">
<summary>Find a card (US cards)</summary><div><a href="/cards/open">Open the list</a></div></details>''')
    b.append('''<details name="add"><summary>From the card's web page</summary><form method="post" action="/cards/import">
<label>Card page address (the bank's own page is the most current; reviews can be years old)
<input name="url" type="url" required placeholder="https://"></label><button>Import</button>
<span class="muted">Fills the card form for you to check. Takes up to a minute.</span></form></details>''')
    b.append(f'''<details name="add"><summary>Paste card details (JSON)</summary><form method="post" action="/cards/paste">
<details><summary>Prompt to give any AI (Claude, ChatGPT…) to write it</summary>
<textarea id="card-prompt" rows="8" readonly>{e(card_prompt(options) + chr(10) + chr(10) + "Card page: <paste the bank's card page URL here>")}</textarea>
<button type="button" id="copy-prompt" class="quiet">Copy prompt</button></details>
<label>Card JSON <textarea name="card_json" rows="8" required placeholder='{{"name": "...", "source_url": "https://...", "categories": [...]}}'></textarea></label>
<button>Check and fill the form</button> <span class="muted">With a source_url every rate is checked against that page.
Nothing is saved until you press Save.</span></form>
<script>document.getElementById("copy-prompt").onclick = ev => {{ const t = document.getElementById("card-prompt");
  (navigator.clipboard ? navigator.clipboard.writeText(t.value) : Promise.reject()).then(
    () => ev.target.textContent = "Copied", () => {{ t.select(); document.execCommand("copy"); ev.target.textContent = "Copied"; }}); }};</script></details>''')
    b.append(f'<details name="add"><summary>Type it in</summary>{card_form("")}</details>')

    b.append('<p class="muted">Notifications on this phone, and when they come: <a href="/settings#reminders">Settings → Reminders</a>.</p>')
    return "".join(b)


RULE_FIELDS = ("r_cat", "r_new", "r_rate", "r_starts", "r_ends", "r_notes", "r_quote", "r_ok")  # one of each per form row


class Handler(BaseHTTPRequestHandler):
    def send(self, body, status=200, err="", fragment=False):
        data = (body if fragment else
                PAGE.format(css=CSS, js=PAGE_JS, tabs=tabs(self.path) if getattr(self, "me", None) else "", err=f'<p class="err" role="alert">{e(err)}</p>' if err else "", body=body,
                            who=f'<span class=muted>{e(self.me)} · <a href="/oauth2/sign_out">Log out</a></span>'
                            if getattr(self, "me", None) else "")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_bytes(self, data, ctype):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "max-age=86400")
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, to):
        self.send_response(303)
        self.send_header("Location", to)
        self.end_headers()

    def site(self):
        """https://<the name Traefik routed here>, from the Host header oauth2-proxy passes on; '' if odd."""
        host = self.headers.get("Host", "")
        return "https://" + host if re.fullmatch(r"[a-z0-9.-]+(:\d+)?", host) else ""

    def user(self):
        """The logged-in name oauth2-proxy passes on. Trusted only because the app has no port of its own:
        every request comes through oauth2-proxy, which sets these headers itself."""
        for header in ("X-Forwarded-Preferred-Username", "X-Forwarded-Email", "X-Forwarded-User"):
            name = (self.headers.get(header) or "").strip()
            if USERNAME.fullmatch(name):
                return name
        return None

    def login_needed(self):
        self.send("<p>Not logged in. Open the app through its https address to log in.</p>", 401)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        qs = urllib.parse.parse_qs(url.query)
        if url.path == "/sw.js":
            return self.send_bytes(SW_JS, "text/javascript")
        if url.path == "/manifest.json":
            return self.send_bytes(MANIFEST, "application/manifest+json")
        if url.path in STATIC:
            return self.send_bytes(*STATIC[url.path])
        if url.path in ("/icon-192.png", "/icon-512.png"):
            return self.send_bytes(ICONS[url.path], "image/png")
        me = self.me = self.user()
        if not me:
            return self.login_needed()
        with db() as con:
            if url.path == "/":
                q, at, a = qs.get("q", [""])[0][:80], qs.get("at", [""])[0][:80], qs.get("a", [""])[0][:20].strip()
                mine = bool(re.search(r"(?:^|;\s*)mine=1(?:;|$)", self.headers.get("Cookie", "")))
                if qs.get("part"):
                    return self.send(results(con, me, q, at, self.site(), mine, a), fragment=True)
                self.send(home(con, me, q, at, self.site(), mine, a))
            elif url.path == "/settings":
                self.send(settings_page(con, me, "Saved." if qs.get("saved") else ""))
            elif url.path == "/settings/backup.json":
                data = json.dumps(backup(con, me), indent=1, ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Disposition", f'attachment; filename="card-picker-backup-{date.today().isoformat()}.json"')
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            elif url.path == "/near":
                if not prefs(con, me)["places"]:
                    return self.send("<p>Place lookups are off in Settings.</p>", fragment=True)
                try:
                    lat, lon = number(qs["lat"][0], "lat", -90, 90), number(qs["lon"][0], "lon", -180, 180)
                except (KeyError, ValueError):
                    return self.send("<p>Bad location.</p>", 400, fragment=True)
                places = nearby(lat, lon)
                self.send(near_list(places), fragment=True)
            elif url.path == "/cards":
                saved = con.execute(f"select name from cards c where c.id = :id and {VISIBLE}",
                                    {"id": qs.get("saved", [""])[0], "me": me}).fetchone()
                self.send(cards_page(con, me, qs.get("edit", [""])[0], f"Saved {saved[0]}." if saved else ""))
            elif url.path == "/loyalty/preview":  # a fragment for PREVIEW_JS; nothing is saved
                self.send(loyalty_preview(qs.get("format", ["code_128"])[0], qs.get("number", [""])[0][:80]), fragment=True)
            elif url.path == "/stores":
                self.send(stores_page(con, me, qs.get("id", [""])[0], {k: qs.get(k, [""])[0][:80] for k in ("name", "category")}))
            elif url.path == "/offers":
                self.send(offers_page(con, me, {k: qs.get(k, [""])[0][:160] for k in ("card", "merchant", "deal", "ends", *OFFER_NUMS)}))
            elif url.path == "/posts":  # blog posts for a card or store, or one of Doctor of Credit's bank-offer tags
                term, tag = qs.get("q", [""])[0][:80].strip(), qs.get("tag", [""])[0]
                offer = {k: qs[k][0][:80] for k in ("card", "merchant") if qs.get(k)}
                p = prefs(con, me)
                months, tags = p["post_months"], {**offer_tags(p), **({t: (h, ()) for t, h in PORTAL_TAGS.items()} if p["portals"] else {})}
                if tag in tags:
                    got = feed(f"{DOC}tag/{tag}/feed/")
                    title, silent, hidden = tags[tag][0], [], 0
                    found = None if got is None else [(t, l, d, "Doctor of Credit") for t, l, _, d in got
                                                      if not NOT_DEAL.search(t) and not title_ended(t, d, date.today().isoformat())]
                elif term:
                    (got, silent), floor = posts(term, 40, blog_sources(p)), (date.today() - timedelta(days=30 * months)).isoformat()
                    found = [x for x in deal_posts(got, term, bool(offer.get("card")))
                             if x[2] >= floor and not title_ended(x[0], x[2], date.today().isoformat())][:8]
                    title, hidden = "Deals at or for " + term, len(got) - len(found)
                else:
                    return self.send("<p>Not found.</p>", 404)
                body = post_list(found, offer=offer) + (
                    f'<p class="muted">No answer from: {e(", ".join(silent))}.</p>' if silent and found is not None else "") + (
                    f'<p class="muted">{hidden} other post(s) hidden: discussions, roundups, reviews, ended deals'
                    f'{", sign-up bonuses" if offer.get("card") else ""}, or older than {months} months.</p>' if hidden else "") + (
                    '<p class="muted">Every blog is off in Settings.</p>' if not tag and not blog_sources(p) else "")
                self.send(body if qs.get("part") else f"<h1>{e(title)}</h1>{body}", fragment=bool(qs.get("part")))
            elif url.path == "/read":  # a blog post's text on our page, to select an offer in
                offer = {k: qs[k][0][:80] for k in ("card", "merchant") if qs.get(k)}
                try:
                    self.send(read_page(qs.get("url", [""])[0], blog_page(qs.get("url", [""])[0]), offer))
                except ValueError as ex:
                    self.send(f"<h1>Read the page</h1><p>Couldn't show it: {e(str(ex))}. A page behind a login (your bank's app) can't "
                              "be read here: add the offer by hand.</p><p><a href=\"/offers#add\">← Add an offer</a></p>", 400)
            elif url.path == "/cards/open":  # the opencard-db pick list; its panel on the Cards screen asks for it when opened
                self.send(open_picker() if qs.get("part") else "<h1>Add a card from the open card database</h1>" + open_picker(),
                          fragment=bool(qs.get("part")))
            elif url.path == "/cards/json":
                if not con.execute(f"select 1 from cards c where c.id = :id and {VISIBLE}",
                                   {"id": qs.get("id", [""])[0], "me": me}).fetchone():
                    return self.send("<p>No such card.</p>", 404)
                self.send_bytes(json.dumps(card_json(con, qs["id"][0]), indent=1).encode(), "application/json")
            elif url.path == "/data.json":  # offline-b: kept on the phone (localStorage), never in a shared cache
                data = json.dumps(offline_data(con, me)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send("<p>Not found.</p>", 404)

    def do_POST(self):
        origin = self.headers.get("Origin")
        if origin and urllib.parse.urlsplit(origin).netloc != self.headers.get("Host"):
            return self.send("<p>Blocked: form came from another site.</p>", 403)
        size = int(self.headers.get("Content-Length") or 0)
        if size > (5_000_000 if self.path == "/settings/restore" else 20000):  # a backup file is bigger than any form
            return self.send("<p>Too much data.</p>", 413)
        raw = self.rfile.read(size).decode()
        me = self.me = self.user()
        if not me:
            return self.login_needed()
        with db() as con:
            AI.on = prefs(con, me)["ai"]  # llm_json refuses while this request runs if it's off
        if self.path == "/settings/restore":
            try:
                data = json.loads(raw)
                with db() as con:
                    return self.send(restore(con, me, data), fragment=True)
            except ValueError as ex:  # also bad JSON; nothing was added (one transaction)
                return self.send(f"Restore failed: {ex}", 400, fragment=True)
        if self.path == "/push/subscribe":
            try:
                sub = json.loads(raw)
                ok = (sub["endpoint"].startswith("https://") and isinstance(sub["keys"]["p256dh"], str)
                      and isinstance(sub["keys"]["auth"], str))
            except (ValueError, KeyError, TypeError, AttributeError):
                ok = False
            if not ok:
                return self.send("bad subscription", 400, fragment=True)
            info = json.dumps({"endpoint": sub["endpoint"], "keys": {k: sub["keys"][k] for k in ("p256dh", "auth")}})
            with db() as con:
                con.execute("insert or replace into push_subs(endpoint, info, username) values (?, ?, ?)",
                            (sub["endpoint"], info, me))
            return self.send("ok", fragment=True)
        if self.path == "/push/test":
            n = push("Card picker", "Notifications work on this device.", "/", [me])
            with db() as con:
                return self.send(settings_page(con, me, f"Test sent to {n} device(s)." if n else
                                               "No device got it. Tap 'Turn on for this device' first."))
        f = {k: v[0].strip() for k, v in urllib.parse.parse_qs(raw).items()}
        if self.path == "/settings":
            with db() as con:
                try:
                    save_settings(con, me, f, urllib.parse.parse_qs(raw))
                except ValueError as ex:
                    return self.send(settings_page(con, me), 400, err=f"Not saved: {ex}")
            s = f.get("section", "")
            return self.redirect(f"/settings?saved=1#{ {'add_blog': 'blogs', 'del_blog': 'blogs', 'add_tag': 'tags', 'del_tag': 'tags'}.get(s, s)}")
        if self.path == "/cards/import":  # a new card from a page address, or (with id) a saved card's page read again
            with db() as con:
                cats = all_categories(con, me)
                old = con.execute("select id, source_url from cards where id = ? and owner = ?",
                                  (f.get("id"), me)).fetchone() if f.get("id") else None
                try:
                    prefill, note = import_card(old[1] if old else f.get("url", ""), cats)
                except Exception as ex:  # bad URL, page or model answer: show why, nothing saved
                    hint = " (the free plan's per-minute limit: wait a minute and try again)" if "429" in str(ex) else ""
                    return self.send(cards_page(con, me, old[0] if old else ""), 400, err=f"Import failed: {ex}{hint}")
                if old:
                    note = reread(con, old[0], prefill) + " " + note
                return self.send(cards_page(con, me, "", note, prefill))
        if self.path == "/cards/check":  # one of my cards (id) or all of them, against their own pages
            with db() as con:
                mine = con.execute("select id, name from cards where owner = ? and source_url != ''"
                                   + (" and id = ?" if f.get("id") else ""), (me, f["id"]) if f.get("id") else (me,)).fetchall()
            note = check_cards(mine)
            with db() as con:
                return self.send(cards_page(con, me, f.get("id", ""), note))
        if self.path == "/cards/open":  # a card picked from opencard-db: rates from the bank's page, the database's own as the fallback
            with db() as con:
                labels, typed = open_labels(), " ".join(f.get("card", "").split())
                hits = [typed] if typed in labels else [l for l in labels if typed and all(
                    w in norm(l).split() or any(x.startswith(w) for x in norm(l).split()) for w in norm(typed).split())]
                if len(hits) != 1:  # typed without picking a suggestion (some phones show none): let them tap the card
                    return self.send(open_matches(typed, sorted(hits, key=str.lower)), 200 if hits else 400)
                entry = labels[hits[0]]
                cats = all_categories(con, me)
                card, facts = open_card(entry, cats)
                try:
                    prefill, note = import_card(card["source_url"], cats)
                    note += open_diffs(prefill, card, cats)
                except Exception as ex:  # page or model unusable: the database's rates, marked unchecked
                    prefill, _ = card_prefill(card, card["source_url"], "", "catalog")
                    note = (f"Couldn't read the rates from the bank's page ({str(ex)[:150]}). These are from opencard-db (last verified "
                            f"{entry.get('last_verified') or 'unknown'}) and not checked against the page: check every value before saving.")
                prefill.update(name=card["name"], facts=facts)
                return self.send(cards_page(con, me, "", note, prefill))
        if self.path == "/offers/fill":  # selected text (or the whole post) -> offers read by the LLM, each opening the filled form
            offer = {k: f[k][:80] for k in ("card", "merchant") if f.get(k)}
            try:
                with db() as con:
                    card = con.execute(f"select name from cards c where c.id = :id and {VISIBLE}",
                                       {"id": offer.get("card", ""), "me": me}).fetchone()
                found = read_offers(f.get("text", "").strip() or blog_page(f.get("url", "")), card[0] if card else "")
            except ValueError as ex:
                return self.send(f"<h1>Fill offer</h1><p>Couldn't read the offer: {e(str(ex))}</p>", 400)
            m = offer.get("merchant", "").lower()  # from a store's post: that store's offer, not every store the post names
            found = [x for x in found if m and (m in x[0].lower() or x[0].lower() in m)] or found
            return self.send(offer_choices(found, offer))
        if self.path == "/cards/paste":
            with db() as con:
                try:
                    prefill, note = paste_card(f.get("card_json", ""))
                except ValueError as ex:
                    return self.send(cards_page(con, me, ""), 400, err=f"Paste failed: {ex}")
                return self.send(cards_page(con, me, "", note, prefill))
        if self.path == "/roundup":
            note = check_roundup()
            with db() as con:
                return self.send(cards_page(con, me, "", note))
        with db() as con:
            try:
                if self.path == "/offers":
                    try:
                        ends = iso(f["ends"]) if f.get("ends") else None
                    except ValueError:
                        raise ValueError("pick an end date, or leave it empty")
                    if ends and ends < date.today().isoformat():
                        raise ValueError("that offer has already ended")
                    merchant = " ".join(f.get("merchant", "").split())[:80]
                    if not f.get("deal"):
                        raise ValueError("type the deal")
                    if not merchant and not f.get("card_id"):
                        raise ValueError("pick a card, type a store, or both")
                    if not any(f.get(k) for k in OFFER_NUMS):  # a deal typed by hand ("Spend $50, get $10 back") still counts
                        f.update(deal_numbers(f["deal"]))
                    pct = int(f.get("back_pct") == "1")
                    spend, back, cap = (number(f[k], label, 0, 100 if k == "back" and pct else 100000) if f.get(k) else None
                                        for k, label in (("spend", "Spend at least"), ("back", "You get back"), ("cap", "Up to")))
                    cid = sid = None
                    if f.get("card_id"):
                        if not con.execute(f"select 1 from cards c where c.id = :id and {VISIBLE}",
                                           {"id": f["card_id"], "me": me}).fetchone():
                            raise ValueError("pick a card")
                        cid = f["card_id"]
                    else:  # the store's own deal: a store you see with that name (yours first), else a new one of yours
                        row = con.execute(f"select id, name from stores s where {STORE_VISIBLE} and lower(name) = lower(:n) "
                                          "order by owner != :me", {"me": me, "n": merchant}).fetchone()
                        sid, merchant = row or (con.execute("insert into stores(owner, name) values (?, ?)",
                                                            (me, merchant)).lastrowid, merchant)
                    con.execute("insert into offers(card_id, store_id, merchant, deal, ends, spend, back, back_pct, cap, added) "
                                "values (?,?,?,?,?,?,?,?,?,?)",
                                (cid, sid, merchant, f["deal"][:160], ends, spend, back, pct, cap, date.today().isoformat()))
                    return self.redirect("/offers")
                if self.path == "/offers/delete":
                    con.execute(f"delete from offers where id in (select o.id from offers o where o.id = :id and {OFFER_VISIBLE})",
                                {"id": f.get("id"), "me": me})
                    nxt = f.get("next", "")  # Remove offer on the answer goes back to it; only our own "/?" links
                    return self.redirect(nxt if nxt.startswith("/?") else "/offers")
                if self.path in ("/notes", "/notes/delete"):  # F4: one tap, undone by Remove note (no confirm)
                    store = " ".join(f.get("store", "").lower().split())[:80]
                    if self.path == "/notes":
                        if store and con.execute(f"select 1 from cards c where c.id = :id and {VISIBLE}",
                                                 {"id": f.get("card_id"), "me": me}).fetchone():
                            con.execute("insert or replace into notes values (?, ?, ?, ?, ?, ?)",
                                        (store, int(f["card_id"]), number(f.get("rate", ""), "rate", 0, 100),
                                         int(f.get("earned") == "1"), me, date.today().isoformat()))
                    else:  # the card's owner or the note's author
                        con.execute("delete from notes where store = ? and card_id = ? and (by = ? or card_id in "
                                    "(select id from cards where owner = ?))", (store, f.get("card_id"), me, me))
                    nxt = f.get("next", "")  # back to the answer or the store's page
                    return self.redirect(nxt if nxt.startswith(("/?", "/stores?id=")) else "/?" + urllib.parse.urlencode({"q": store}))
                if self.path == "/stores/forget":  # back to looking the store up (the picks are shared by everyone)
                    con.execute("delete from store_cats where store = ?", (f.get("store", "").lower(),))
                    return self.redirect("/?" + urllib.parse.urlencode({"q": f.get("store", "")}))
                if self.path == "/stores":
                    name = " ".join(f.get("name", "").split())[:80]
                    if not name:
                        raise ValueError("the store needs a name")
                    cat = canon(f.get("category", ""))
                    if cat and cat not in all_categories(con, me):
                        raise ValueError("pick a category from the list")
                    if f.get("id") and not con.execute("select 1 from stores where id = ? and owner = ?", (f["id"], me)).fetchone():
                        raise ValueError("only the store's owner can change it")
                    dup = con.execute("select name from stores where owner = ? and lower(name) = lower(?) and id is not ?",
                                      (me, name, f.get("id") or None)).fetchone()
                    if dup:
                        raise ValueError(f"You already have {dup[0]}. Open it to add another loyalty card.")
                    if not cat:  # blank = guess it now, as the answer would; '' when nothing knows it
                        cat = store_category(con, name.lower(), self.site(), prefs(con, me))[0] or ""
                    if f.get("id"):
                        sid = int(f["id"])
                        con.execute("update stores set name = ?, category = ? where id = ?", (name, cat, sid))
                    else:
                        sid = con.execute("insert into stores(owner, name, category) values (?, ?, ?)", (me, name, cat)).lastrowid
                    return self.redirect(f"/stores?id={sid}")
                if self.path == "/loyalty":  # the store's owner only
                    store = con.execute("select id from stores where id = ? and owner = ?", (f.get("store_id"), me)).fetchone()
                    if not store:
                        raise ValueError("only the store's owner can add loyalty cards")
                    fmt = f.get("format", "code_128")
                    row = (store[0], " ".join(f.get("holder", "").split())[:40] or me, loyalty_number(fmt, f.get("number", "")), fmt)
                    if f.get("id"):  # Edit: one of this store's cards
                        con.execute("update loyalty set store_id = ?, holder = ?, number = ?, format = ? where id = ? and store_id = ?",
                                    (*row, f["id"], store[0]))
                    else:
                        con.execute("insert into loyalty(store_id, holder, number, format) values (?, ?, ?, ?)", row)
                    return self.redirect(f"/stores?id={store[0]}")
                if self.path == "/loyalty/delete":
                    row = con.execute("select l.id, s.id from loyalty l join stores s on s.id = l.store_id where l.id = ? and s.owner = ?",
                                      (f.get("id"), me)).fetchone()
                    if row:
                        con.execute("delete from loyalty where id = ?", (row[0],))
                    return self.redirect(f"/stores?id={row[1]}" if row else "/stores")
                if self.path == "/stores/delete":  # cascades its shares, its own offers and its loyalty cards
                    con.execute("delete from stores where id = ? and owner = ?", (f.get("id"), me))
                    return self.redirect("/stores")
                if self.path == "/cards":
                    name = f.get("name", "")[:80]
                    if not name:
                        raise ValueError("the card needs a name")
                    base = number(f.get("base_rate", ""), "Base rate", 0, 100)
                    pv = number(f.get("point_value", ""), "Point value", 0.0001, 1)
                    tag = f.get("doc_tag", "").lower()
                    rotating = int(f.get("rotating") == "1")
                    if not re.fullmatch(r"[a-z0-9-]{0,60}", tag):
                        raise ValueError("the Doctor of Credit tag is lowercase letters, digits and dashes")
                    src_url = f.get("source_url", "")[:500]
                    if src_url and not src_url.startswith("https://"):
                        raise ValueError("the card's page address has to start with https://")
                    try:  # a ✓ or ⚠ sent back by the form counts only for the page it was checked against
                        checked = iso(f.get("checked", "")) if src_url and src_url == f.get("checked_url") else ""
                    except ValueError:
                        checked = ""
                    base_quote = f.get("base_quote", "")[:200]
                    base_ok = kept_ok(f.get("base_ok"), base_quote, base) if checked else None
                    lists = urllib.parse.parse_qs(raw, keep_blank_values=True)  # blanks keep the rows aligned
                    rules = parse_rule_rows(*(lists.get(k, []) for k in RULE_FIELDS))
                    if not checked:
                        rules = [(*r[:6], None) for r in rules]
                    news = " ".join(f.get("news_term", "").split())[:60]
                    facts = " ".join(f.get("facts", "").split())[:300]
                    source = f.get("source") if f.get("source") in ("form", "import", "paste", "catalog") else "form"
                    # the edit page sends the card's id, so a new name renames it; without one (add, import, paste)
                    # saving a name you already have updates that card
                    by_id = con.execute("select id, name from cards where id = ? and owner = ?",
                                        (f.get("id"), me)).fetchone() if f.get("id") else None
                    by_name = con.execute("select id, name from cards where owner = ? and name = ?", (me, name)).fetchone()
                    if by_id and by_name and by_id != by_name:
                        raise ValueError(f"you already have a card named {name}")
                    old = by_id or by_name
                    before = card_state(con, old[0]) if old else None
                    fields = (name, base, pv, tag, rotating, src_url, base_quote, base_ok, checked, news, facts)
                    if old:
                        cid = old[0]
                        con.execute("update cards set name = ?, base_rate = ?, point_value = ?, doc_tag = ?, rotating = ?, "
                                    "source_url = ?, base_quote = ?, base_ok = ?, checked = ?, news_term = ?, facts = ? where id = ?", (*fields, cid))
                    else:
                        cid = con.execute("insert into cards(owner, name, base_rate, point_value, doc_tag, rotating, source_url, "
                                          "base_quote, base_ok, checked, news_term, facts) values (?,?,?,?,?,?,?,?,?,?,?,?)", (me, *fields)).lastrowid
                    con.execute("delete from rules where card_id = ?", (cid,))
                    con.executemany("insert into rules(card_id, category, rate, starts, ends, notes, quote, ok) "
                                    "values (?,?,?,?,?,?,?,?)", [(cid, *r) for r in rules])
                    changes = ([f"name {old[1]} → {name}"] if old and old[1] != name else []) + card_changes(before, card_state(con, cid))
                    log_change(con, cid, name, "created" if before is None else "updated" if changes else "saved, no changes",
                               me, source, src_url, changes)
                    return self.redirect(f"/cards?saved={cid}")
                if self.path == "/cards/looked":  # "Still right": clears the stale line without faking a page check
                    con.execute("update cards set looked = ? where id = ? and owner = ?", (date.today().isoformat(), f.get("id"), me))
                    return self.redirect("/cards")
                if self.path == "/cards/delete":
                    gone = con.execute("select id, name from cards where id = ? and owner = ?", (f.get("id"), me)).fetchone()
                    if gone:  # history has no foreign key, so it survives the delete
                        log_change(con, gone[0], gone[1], "deleted", me, "form", "", card_state(con, gone[0])["rules"])
                        con.execute("delete from cards where id = ?", (gone[0],))
                    return self.redirect("/cards")
                if self.path in ("/shares/add", "/shares/remove") and f.get("store_id"):  # a store: no history row
                    store = con.execute("select id from stores where id = ? and owner = ?", (f["store_id"], me)).fetchone()
                    who = f.get("username", "")
                    if not store:
                        raise ValueError("you can only share your own stores")
                    if not USERNAME.fullmatch(who) or who == me:
                        raise ValueError("enter the other person's login name")
                    con.execute("insert or ignore into store_shares values (?, ?)" if self.path == "/shares/add"
                                else "delete from store_shares where store_id = ? and username = ?", (store[0], who))
                    return self.redirect(f"/stores?id={store[0]}")
                if self.path in ("/shares/add", "/shares/remove"):
                    card = con.execute("select id, name from cards where id = ? and owner = ?", (f.get("card_id"), me)).fetchone()
                    who = f.get("username", "")
                    if not card:
                        raise ValueError("you can only share your own cards")
                    if not USERNAME.fullmatch(who) or who == me:
                        raise ValueError("enter the other person's login name")
                    if self.path == "/shares/add":
                        con.execute("insert or ignore into shares values (?, ?)", (card[0], who))
                    else:
                        con.execute("delete from shares where card_id = ? and username = ?", (card[0], who))
                    log_change(con, card[0], card[1], "shared with " + who if self.path == "/shares/add"
                               else "stopped sharing with " + who, me, "form")
                    return self.redirect(f"/cards?edit={card[0]}#card-form")
                if self.path == "/proposals":
                    p = con.execute("""select p.card_id, p.category, p.rate, p.starts, p.ends from proposals p
                        join cards c on c.id = p.card_id where p.id = ? and c.owner = ?""", (f.get("id"), me)).fetchone()
                    if p and f.get("do") == "apply":
                        con.execute("insert into rules(card_id, category, rate, starts, ends) values (?,?,?,?,?)", p)
                        card, link = con.execute("""select c.name, p.post_link from proposals p join cards c
                            on c.id = p.card_id where p.id = ?""", (f.get("id"),)).fetchone()
                        log_change(con, p[0], card, "quarter applied", me, "quarterly", link, ["+ " + format_rule(*p[1:])])
                    if p:
                        con.execute("delete from proposals where id = ?", (f.get("id"),))
                    return self.redirect("/cards")
                self.send("<p>Not found.</p>", 404)
            except ValueError as ex:  # nothing was written: rolled back below
                con.rollback()
                if self.path == "/cards":  # show what was typed (or imported) again, not an empty form
                    lists = urllib.parse.parse_qs(raw, keep_blank_values=True)
                    flag = {"1": True, "0": False, "2": 2}.get
                    rows = [(new if cat == "__new__" else cat, rate, st, en, nt, (quote, flag(ok)))
                            for cat, new, rate, st, en, nt, quote, ok in zip(*(lists.get(k, []) for k in RULE_FIELDS))]
                    kept = {"name": f.get("name", ""), "base": f.get("base_rate", ""), "pv": f.get("point_value", ""),
                            "tag": f.get("doc_tag", ""), "rules": rows, "heading": "Fix and save", "id": f.get("id", ""),
                            "rotating": f.get("rotating") == "1", "error": True,
                            "source": f.get("source", "form"), "source_url": f.get("source_url", ""),
                            "base_check": (f["base_quote"], flag(f.get("base_ok"))) if f.get("base_quote") else None,
                            "checked": f.get("checked", ""), "checked_url": f.get("checked_url", ""), "news": f.get("news_term", ""), "facts": f.get("facts", "")}
                    return self.send(cards_page(con, me, "", f"Not saved: {ex}", prefill=kept), 400)
                if self.path.startswith("/stores") or f.get("store_id"):  # the form kept, the error above it
                    return self.send(stores_page(con, me, f.get("store_id") or f.get("id", ""), {
                        "name": f.get("name", ""), "category": f.get("category", ""), "error": str(ex),
                        **{k: f[k][:80] for k in ("number", "format", "holder") if k in f},
                        **({"lid": f["id"]} if self.path == "/loyalty" and f.get("id") else {})}), 400)
                page = (offers_page(con, me, {"card": f.get("card_id", ""), **{k: f.get(k, "")[:160] for k in ("merchant", "deal", "ends", *OFFER_NUMS)}})
                        if self.path.startswith("/offers") else cards_page(con, me, ""))
                self.send(page, 400, err=str(ex))


def node_js(js, data):
    """Runs RANK_JS and then `js` in node, `data` arriving as JSON in `data`; what it prints, as JSON. None without node."""
    if not shutil.which("node"):
        return None
    return json.loads(subprocess.run(["node", "-e", RANK_JS + "const data = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n" + js],
                                     input=json.dumps(data), capture_output=True, text=True, timeout=60, check=True).stdout)


def self_test():
    assert canon("  Grocery ") == "groceries" and canon("Online  Groceries") == "online groceries"
    assert deal_numbers("Spend $50, get $10 back") == {"spend": "50", "back": "10", "back_pct": "", "cap": ""}
    assert deal_numbers("Spend $100+, get 10% back, up to $20") == {"spend": "100", "back": "10", "back_pct": "1", "cap": "20"}
    assert deal_numbers("BOGO Big Mac") == {}
    rows = parse_rule_rows(["dining", "__new__", "", "gas", ""], ["", "Pet Stores", "", "", ""],
                           ["3", "2", "", "5", ""], ["", "", "", "2027-01-01", ""], ["", "", "", "2027-03-31", ""])
    assert rows == [("dining", 3.0, None, None, "", "", None), ("pet stores", 2.0, None, None, "", "", None),
                    ("gas", 5.0, "2027-01-01", "2027-03-31", "", "", None)], rows  # blank row 3 and 5 skipped
    noted = parse_rule_rows(["hotels"], [""], ["10"], [""], [""], ["  only via  Capital One Travel "])
    assert noted == [("hotels", 10.0, None, None, "only via Capital One Travel", "", None)]
    assert rule_label("hotels", 10.0, None, None, "only via portal") == "hotels 10 (only via portal)"
    r = rank([(1, "A", 1, 0.01), (2, "B", 2, 0.01)], [(1, "hotels", 10, None, None, "portal only"), (1, "hotels", 3, None, None, "")],
             "hotels", "2026-11-07")
    assert r[0][1:5] == ("A", 10, True, "portal only") and r[1][4] == "", r
    # F2: an offer counts only with an amount that meets its minimum spend; % offers stop at their cap
    two, spend50 = [(1, "Amex", 3, 0.01), (2, "Flat", 3, 0.01)], [(1, 50, 10, 0, None)]
    r = rank(two, [], "dining", "2026-11-14", 60, spend50)
    assert [x[1] for x in r] == ["Amex", "Flat"] and r[0][0] == 11.8 and r[0][6] == 10 and r[0][7] == spend50[0], r
    r = rank(two, [], "dining", "2026-11-14", 40, spend50)
    assert r[0][0] == r[1][0] == 1.2 and r[0][6] == r[1][6] == 0, r
    assert [(x[0], x[6]) for x in rank(two, [], "dining", "2026-11-14", None, spend50)] == [(3, 0), (3, 0)]
    r = rank(two, [], "dining", "2026-11-14", 100, [(2, None, 10, 1, 5)])  # 10% of $100, up to $5
    assert (r[0][1], r[0][6], r[0][0]) == ("Flat", 5, 8), r
    assert rank(two, [], "dining", "2026-11-14", 60, [(1, None, None, 0, None)])[0][6] == 0  # text-only offer never counts
    # F4: a "didn't earn 4x here" note puts the card on its base rate; a note about another rate changes nothing
    four = [(1, "dining", 4, None, None, "")]
    r = {x[5]: x for x in rank(two, four, "dining", "2026-11-14", noted={1: 4})}
    assert r[1][2:4] == (3, False) and r[1][8] == 4 and r[2][8] is None, r
    assert rank(two, four, "dining", "2026-11-14", noted={1: 5}) == rank(two, four, "dining", "2026-11-14")
    assert rank(two, four, "dining", "2026-11-14")[0][1:4] == ("Amex", 4, True)
    assert usd(60) == "$60" and usd(59.99) == "$59.99" and usd(1234.5) == "$1,234.50"
    assert "<number" in card_prompt(["dining"]) and "americanexpress" not in card_prompt(["dining"]).lower()
    assert json.loads(json.dumps(CARD_EXAMPLE))["categories"][1]["notes"]
    for bad in ((["dining"], [""], ["x"], [""], [""]), (["dining"], [""], ["-1"], [""], [""]),
                (["__new__"], [""], ["3"], [""], [""]), ([""], [""], ["3"], [""], [""]),
                (["gas"], [""], ["5"], ["2027-03-31"], ["2027-01-01"]), (["gas"], [""], ["5"], ["2027-13-01"], [""])):
        try:
            parse_rule_rows(*bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    assert loyalty_number("ean_13", "4006381333931") == "4006381333931" and loyalty_number("upc_a", "036000291452")
    assert loyalty_number("code_128", "4011 2345 6789") == "401123456789" and loyalty_number("qr_code", " a b ") == "a b"
    for fmt, raw, words in (("ean_13", "40123456789", "13 digits; this has 11"), ("ean_13", "4006381333932", "last digit"),
                            ("ean_8", "96385075", "last digit"), ("itf", "1234567", "even"), ("code_128", " ", "type the number"),
                            ("bogus", "1", "barcode type")):
        try:
            loyalty_number(fmt, raw)
            raise AssertionError(fmt, raw)
        except ValueError as ex:
            assert words in str(ex), ex
    # barcode-b: every type draws one inline <svg> made of rects and bar paths only; anything it can't draw = number only
    samples = {"code_128": "401123456789", "ean_13": "4006381333931", "upc_a": "036000291452", "upc_e": "01234565",
               "ean_8": "96385074", "code_39": "ABC123", "code_93": "ABC123", "itf": "12345678", "codabar": "40112345",
               "qr_code": "Sam <&\"> 1", "pdf_417": "hello", "data_matrix": "hello", "aztec": "hello"}
    assert samples.keys() == BARCODES.keys()
    for fmt, n in samples.items():
        svg = barcode_svg(fmt, n)
        assert svg.startswith("<svg viewBox=") and svg.endswith("</svg>") and svg.count("<svg") == 1, (fmt, svg[:80])
        assert set(re.findall(r"<(\w+)", svg)) == {"svg", "rect", "path"} and not re.search(r"script|on\w+=|href", svg), fmt
    assert barcode_svg("none", "4401") == barcode_svg("ean_13", "4006381333932") == barcode_svg("ean_13", "abc") == ""
    assert '<div class="code"></div>' in loyalty_button(1, "S", "P", "4401", "none")
    assert '<div class="code"><svg' in loyalty_button(1, "S", "P", "4006381333931", "ean_13")
    assert pick_category([("safeway", "supermarket")] * 9 + [("safeway pharmacy", "pharmacy")], "safeway") == "groceries"
    assert pick_category([("target", "department_store")] * 8 + [("target", "supermarket")] * 2, "target") == "department stores"
    assert pick_category([("amazon locker", "parcel_locker")] * 6, "amazon") is None  # not a type we know
    assert pick_category([("x", "supermarket"), ("x", "restaurant"), ("x", "fuel")], "x") is None  # no clear winner
    assert pick_category([("other", "supermarket")] * 5, "safeway") is None  # results not about this chain
    assert 'value="__new__"' in rule_row(["dining"]) and "<option selected>dining" in rule_row(["dining"], "dining", "3")
    assert format_rule("gas", 5.0, "2027-01-01", "2027-03-31") == "gas 5 2027-01-01..2027-03-31"

    cards = [(1, "Cash", 1.5, 0.01), (2, "Points", 1, 0.015)]
    rules = [(2, "dining", 3, None, None), (1, "dining", 5, "2027-01-01", "2027-03-31")]
    r = rank(cards, rules, "dining", "2026-11-06")  # Cash's quarterly rate hasn't started
    assert [(x[1], x[0], x[3]) for x in r] == [("Points", 4.5, True), ("Cash", 1.5, False)], r
    assert rank(cards, rules, "dining", "2027-02-01")[0][1] == "Cash"
    assert rank(cards, rules, "dining", "2027-04-01")[0][1] == "Points"  # quarter over
    assert rank(cards, rules + [(2, "dining", 4, None, "2027-12-31")], "dining", "2026-11-06")[0][2] == 4  # best active wins
    # offline-b: the JS rank() (RANK_JS) gives what rank() gives: base rates, dated rules, notes, amount + offers
    cases = [(two, [], "dining", "2026-11-14", amt, offs, None) for amt in (None, 40, 60, 100, 33.33)
             for offs in (spend50, [(2, None, 10, 1, 5)], [(1, None, None, 0, None)], spend50 + [(1, 20, 12, 0, None)])]
    cases += [(two, four, "dining", "2026-11-14", amt, spend50, n) for n in ({1: 4}, {1: 5}, None) for amt in (None, 60)]
    cases += [(cards, rules + [(2, "dining", 4, None, "2027-12-31", "online")], "dining", t, amt, [], None)
              for t in ("2026-11-06", "2027-02-01", "2027-04-01", "2028-01-01") for amt in (None, 12.34)]
    cases += [([(1, "A", 1, 0.01), (2, "B", 2, 0.01)], [(1, "hotels", 10, None, None, "portal only"), (1, "hotels", 3, None, None, "")],
               "hotels", "2026-11-07", None, [], None)]
    js = node_js("console.log(JSON.stringify(data.map(c => rank(c[0], c[1], c[2], c[3], c[4], c[5], c[6] || {}))))", cases)
    if js is None:
        print("JS checks skipped: no node here (docs/working-notes.md says how to mount one)")
    else:
        assert js == json.loads(json.dumps([rank(*c[:5], c[5], c[6]) for c in cases])), js

    assert quarter_bounds(1, 2027) == ("2027-01-01", "2027-03-31")
    assert quarter_bounds(4, 2026) == ("2026-10-01", "2026-12-31")
    assert ROUNDUP_TITLE.search("Q4 2026 5% Quarterly Categories: Activate, Offers & Suggestions")[1] == "4"

    answer = {"rules": [
        {"card": "chase freedom flex", "category": "Groceries", "rate": 5, "starts": "2027-01-01", "ends": "2027-03-31"},
        {"card": "Unknown Card", "category": "gas", "rate": 5},
        {"card": "Chase Freedom Flex", "category": "streaming", "rate": "lots"},
        {"card": "Chase Freedom Flex", "category": "dining", "rate": 5, "starts": "2026-01-01", "ends": "2099-01-01"}]}
    got = check_proposals(answer, {"chase freedom flex": [7]}, "2027-01-01", "2027-03-31")
    assert len(check_proposals({"rules": [answer["rules"][0]]}, {"chase freedom flex": [7, 9]}, "2027-01-01", "2027-03-31")) == 2
    assert got == [(7, "groceries", 5.0, "2027-01-01", "2027-03-31"),
                   (7, "dining", 5.0, "2027-01-01", "2027-03-31")], got  # dates clamped to the quarter
    assert check_proposals("not a dict", {}, "2027-01-01", "2027-03-31") == []
    assert "q=groceries&amp;at=Safe+Way" in near_list([("Safe Way", "groceries")])
    assert "q=%3Cb%3E" in near_list([("<b>", None)]) and "<b>" not in near_list([("<b>", None)])
    for bad in ("http://example.com", "https://127.0.0.1/x", "https://10.0.0.1/", "file:///etc/passwd"):
        try:
            public_https(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    page = "How you earn 4X POINTS at Restaurants worldwide. Earn 1X point on other eligible purchases."
    pre, note = card_prefill({"name": "Gold", "base_rate": 1, "point_value": None,
                              "base_quote": "Earn 1X point on other eligible purchases",
                              "rules": [{"category": "Dining", "rate": 4, "quote": "4X POINTS at Restaurants worldwide"},
                                        {"category": "groceries", "rate": 4, "quote": "4X points at U.S. supermarkets"},
                                        {"category": "flights", "rate": 3, "quote": "4X POINTS at Restaurants"},
                                        {"category": "groceries", "rate": "?"}]}, "https://www.americanexpress.com/x", page)
    assert [r[:2] for r in pre["rules"]] == [("dining", 4.0), ("groceries", 4.0), ("flights", 3.0)], pre
    assert [r[5][1] for r in pre["rules"]] == [True, False, False]  # made-up quote; quote without the rate
    assert pre["base_check"][1] and "2 value(s) couldn't be matched" in note
    assert evidence("4x points at restaurants worldwide", 4.0, page)[1]  # case/spacing don't matter
    assert evidence("4X POINTS at Restaurants worldwide. Earn 1X point on all purchases", 4.0, page)[1]  # reworded tail
    assert not evidence("5X POINTS at Restaurants worldwide. Earn 1X point on all purchases", 5.0, page)[1]  # wrong rate
    assert norm("Earn 1.5% back. Then") == "earn 1.5% back then"
    assert not evidence("Restaurants", 4.0, page)[1] and not evidence("", 4.0, page)[1]
    try:
        paste_card('{"name": "X",\n "base_rate": 1\n "categories": []}')
        raise AssertionError("bad json accepted")
    except ValueError as ex:
        assert "line 3, column 2" in str(ex), ex
    for bad in ("[]", "[{}, {}]", '"text"'):
        try:
            paste_card(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    pasted, pnote = paste_card(json.dumps([{"name": "Freedom Flex", "base_rate": 1, "point_value": 0.01, "doc_tag": "Chase-Freedom",
                                        "categories": [{"category": "Restaurants", "rate": 3, "quote": "3% on dining"},
                                                       {"category": "gas", "rate": 5, "starts": "2027-01-01", "ends": "2027-03-31",
                                                        "notes": "activate   each quarter"},
                                                       {"category": "x", "rate": 2, "ends": "someday"}]}]))
    assert [r[:4] for r in pasted["rules"]] == [("dining", 3.0, None, None), ("gas", 5.0, "2027-01-01", "2027-03-31")], pasted
    assert pasted["rules"][1][4] == "activate each quarter"
    assert pasted["rules"][0][5] == ("3% on dining", None) and pasted["source"] == "paste" and pasted["tag"] == "chase-freedom"
    assert "No source_url" in pnote and "skipped an unreadable category" in pnote
    assert "not checked against a page yet" in check_line(("3% on dining", None)) and check_line(("", None)) == ""
    before = {"base": 1.0, "pv": 0.01, "tag": "", "rules": ["dining 3", "gas 5"]}
    after = {"base": 1.5, "pv": 0.01, "tag": "", "rules": ["dining 3", "groceries 4"]}
    assert card_changes(before, after) == ["base 1 → 1.5", "− gas 5", "+ groceries 4"]
    assert card_changes(None, after) == ["created: base 1.5x", "+ dining 3", "+ groceries 4"]
    assert card_changes(after, after) == []
    assert card_changes({**before, "rules": ["groceries 6"]}, {**before, "rules": ["groceries 3"]}) == [
        f"groceries 6x → 3x (old rate ended {date.today().isoformat()})"]
    assert card_changes({**before, "rules": ["gas 5 2027-01-01..2027-03-31"]}, {**before, "rules": ["gas 3"]}) == [
        "− gas 5 2027-01-01..2027-03-31", "+ gas 3"]  # a dated rate isn't a replaced one
    assert USERNAME.fullmatch("alex") and USERNAME.fullmatch("a.b+c@example.com") and not USERNAME.fullmatch("x y")
    assert not USERNAME.fullmatch("") and not USERNAME.fullmatch("<script>")
    assert RATE_TEXT.search("earn 2% cash back") and not RATE_TEXT.search("Apply now. 0 annual fee? See terms")
    assert "<option selected>travel portal" in rule_row(["dining"], "travel portal", "5")  # off-list category kept
    assert "✓ page says" in rule_row(["dining"], "dining", "4", check=("4X at restaurants", True))
    assert "⚠" in rule_row(["dining"], "dining", "4", check=("x", False))
    assert "point value not on the page" in note and "americanexpress.com" in note
    assert json_in('Sure!\n```json\n{"rules": []}\n```') == {"rules": []}
    png = icon_png(192)
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(zlib.decompress(png[33 + 8:-12])) == 192 * (1 + 192 * 3)
    # a ✓ from the form survives only while its quote names the rate
    assert evidence("5X miles per dollar spent on Capital One Entertainment purchases", 5.0,
                    "Venture X cardholders will earn 5 miles per dollar spent on Capital One Entertainment purchases.") == \
        ("5X miles per dollar spent on Capital One Entertainment purchases", True)  # 5X and 5 are the same rate
    assert norm("Venture X, 2X miles, 1.5x, 10xs") == "venture x 2 miles 1.5 10xs"
    assert kept_ok("2", "3% on dining", 4.0) == 2 and "yourself" in check_line(("q", 2)) and "✓ page says" in check_line(("q", True))
    assert 'value="2"' in rule_row(["dining"], "dining", "4", check=("x", False)) and 'type="hidden" name="r_ok" value="1"' in \
        rule_row(["dining"], "dining", "4", check=("x", True)) and card_status("https://x", "2026-11-13", [1, 2])[0] == "ok"
    assert kept_ok("1", "3% on dining", 3.0) == 1 and kept_ok("1", "3% on dining", 4.0) == 0 and kept_ok("", "x", 1.0) is None
    assert card_term("Chase Sapphire Preferred Card") == "sapphire preferred" and face("Chase Freedom") == "chase" and face("X") == "plain"
    xml = (b"<rss><channel><item><title>A</title><link>https://b.example/a</link><pubDate>Thu, 12 Nov 2026 10:00:00 +0000</pubDate></item>"
           b"<item><title>Elsewhere</title><link>https://other.example/</link></item></channel></rss>")
    assert rss_items(xml, "https://b.example/") == [("A", "https://b.example/a", "", "2026-11-12")]
    picked = pick_posts([("Old sapphire preferred", "l1", "2025-01-01", "B"), ("Other news", "l2", "2026-11-10", "B"),
                         ("Sapphire Preferred bonus", "l3", "2026-10-01", "B")], "sapphire preferred", "2026-11-12")
    assert [x[1] for x in picked] == ["l3", "l2"], picked  # over a year old dropped, title match first
    # white text on every card face: 4.5:1 on both ends of its gradient
    lum = lambda h: sum(w * (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
                        for w, c in zip((0.2126, 0.7152, 0.0722), (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))))
    assert all(1.05 / (lum(c) + 0.05) >= 4.5 for _, a, b in FACES.values() for c in (a, b))
    # a database from before the page checks is upgraded in place and keeps its rows; a second run changes nothing
    old = sqlite3.connect(":memory:")
    old.executescript("""create table cards(id integer primary key, owner text not null, name text not null, base_rate real not null,
        point_value real not null, doc_tag text not null default '', rotating integer not null default 0, unique(owner, name));
      create table rules(card_id integer not null, category text not null, rate real not null, starts text, ends text, notes text not null default '');
      create table card_history(id integer primary key, card_id integer, card_name text not null, at text not null,
        action text not null, source text not null, url text not null default '', changes text not null default '');
      insert into cards(id, owner, name, base_rate, point_value) values (1, 'a', 'Mine', 1, 0.01);
      insert into rules(card_id, category, rate) values (1, 'dining', 3);
      insert into card_history(card_id, card_name, at, action, source, url) values (1, 'Mine', 'now', 'saved', 'import', 'https://bank.example/card');""")
    upgrade(old)
    upgrade(old)
    assert old.execute("select name, source_url, base_ok, checked from cards").fetchall() == [("Mine", "https://bank.example/card", None, "")]
    assert old.execute("select category, rate, quote, ok from rules").fetchall() == [("dining", 3.0, "", None)]
    # an offers table from before store offers (card and end date required) is rebuilt once, keeping rows and cascade
    tmp = tempfile.mkdtemp()
    for name, orphan in (("old.db", False), ("orphan.db", True)):
        old = sqlite3.connect(os.path.join(tmp, name))
        upgrade(old)
        old.executescript("""drop table offers; create table offers(id integer primary key,
            card_id integer not null references cards(id) on delete cascade, merchant text not null, deal text not null, ends text not null);
          insert into cards(id, owner, name, base_rate, point_value) values (1, 'a', 'Mine', 1, 0.01);
          insert into offers values (7, 1, 'Safeway', '$10 off', '2027-01-31');""")
        if orphan:  # a row the new table refuses: upgrade fails and the old table is left as it was
            old.execute("insert into offers values (8, 99, 'X', 'y', '2027-01-31')")
            old.commit()
        old.execute("pragma foreign_keys = on")
        before = old.execute("select sql from sqlite_master where name = 'offers'").fetchone()
        try:
            upgrade(old)
        except sqlite3.IntegrityError:
            assert orphan and old.execute("select sql from sqlite_master where name = 'offers'").fetchone() == before
            assert old.execute("select count(*) from offers").fetchone() == (2,) and not old.in_transaction
            continue
        assert not orphan
        rows = old.execute("select id, card_id, merchant, deal, ends from offers").fetchall()
        assert rows == [(7, 1, "Safeway", "$10 off", "2027-01-31")], rows
        assert old.execute("select \"notnull\" from pragma_table_info('offers') where name = 'card_id'").fetchone() == (0,)
        shape = old.execute("select sql from sqlite_master where name = 'offers'").fetchone()
        upgrade(old)  # a third run changes nothing
        assert old.execute("select sql from sqlite_master where name = 'offers'").fetchone() == shape
        assert old.execute("select id, card_id, merchant, deal, ends from offers").fetchall() == rows
        old.execute("delete from cards where id = 1")
        assert not old.execute("select 1 from offers").fetchone()  # deleting the card still takes its offers
    # an opencard-db entry in the app's shape: bank added to the name, labels mapped to known categories, cap in the notes
    oc, facts = open_card({"name": "Blue Cash Preferred® Card", "issuer": "American Express", "official_url": "https://x.example/",
        "rewards": {"rate_type": "cashback_percent", "base_rate": {"points_per_dollar": 1}, "categories": [
            {"label": "U.S. supermarkets", "points_per_dollar": 6, "cap": {"amount": 6000, "period": "calendar_year"}},
            {"label": "Travel booked through Chase Travel", "points_per_dollar": 5}, {"label": "Pet shops", "points_per_dollar": 2},
            {"label": "Online grocery (excluding wholesale clubs)", "points_per_dollar": 3}]},
        "annual_fee": {"amount": 95, "first_year": 0}, "signup_bonus": {"description": "Earn $250", "as_of": "2026-07-24"}},
        ["groceries", "travel", "chase travel", "wholesale clubs"])
    assert oc["name"] == "American Express Blue Cash Preferred Card" and oc["point_value"] == 0.01 and oc["base_rate"] == 1
    assert [(r["category"], r["rate"]) for r in oc["categories"]] == [("groceries", 6), ("chase travel", 5), ("Pet shops", 2), ("groceries", 3)], oc
    assert oc["categories"][0]["notes"] == "U.S. supermarkets; up to $6,000 a calendar year", oc
    assert facts == "Annual fee $95 ($0 the first year) · Welcome offer as of 2026-07-24: Earn $250", facts
    assert open_card({"name": "Bare", "official_url": "https://x.example/"}, [])[1] == ""  # a thin entry doesn't break it
    page = {"base": "1.25", "rules": [("groceries", 6.0, None, None, "", None), ("travel", 2.0, None, None, "", None)]}
    assert open_diffs(page, {**oc, "base_rate": 1.5}, ["groceries", "chase travel"]) == \
        " opencard-db differs, check these: base 1.5x (page 1.25x); chase travel 5x (not on the page)."
    assert open_diffs({"base": "1", "rules": page["rules"]}, oc, ["groceries"]) == ""  # Pet shops: not a known category
    access_test()
    print("self-test ok")


def access_test():
    """Only a card's owner can edit, rename, delete, share it or apply its proposals; sharing lets others see it.
    Runs the real handler on a throwaway database."""
    global DB, VAPID_FILE
    DB, VAPID_FILE = (os.path.join(tempfile.mkdtemp(), f) for f in ("cards.db", "vapid.pem"))
    with db() as con:
        upgrade(con)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.RequestHandlerClass.log_message = lambda *a: None
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def page(user, path, cookie="", **form):
        c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
        c.request("POST" if form else "GET", path, urllib.parse.urlencode(form),
                  {"X-Forwarded-User": user, "Content-Type": "application/x-www-form-urlencoded", "Cookie": cookie})
        r = c.getresponse()
        got = r.status, r.read().decode()
        c.close()
        return got

    def call(user, path, **form):
        return page(user, path, **form)[0]

    def card(cid):
        with db() as con:
            return con.execute("select owner, name, base_rate from cards where id = ?", (cid,)).fetchone()

    assert call("alex", "/cards", name="Venture X", base_rate="2", point_value="0.01") == 303
    with db() as con:
        cid = con.execute("select id from cards").fetchone()[0]
    assert call("friend", "/cards", id=cid, name="Venture X", base_rate="9", point_value="0.01") == 303
    assert card(cid) == ("alex", "Venture X", 2.0)  # friend got a card of their own instead
    assert call("friend", "/cards/delete", id=cid) == 303 and card(cid)
    assert call("friend", "/shares/add", card_id=cid, username="friend") == 400
    assert call("friend", "/cards/json?id=%d" % cid) == 404
    with db() as con:
        pid = con.execute("insert into proposals(card_id, category, rate, starts, ends, post_title, post_link) "
                          "values (?, 'gas', 5, '2027-01-01', '2027-03-31', 't', 'l')", (cid,)).lastrowid
    assert call("friend", "/proposals", id=pid, do="apply") == 303
    with db() as con:
        assert not con.execute("select 1 from rules where card_id = ?", (cid,)).fetchone()
        assert con.execute("select 1 from proposals where id = ?", (pid,)).fetchone()
    assert call("alex", "/cards", id=cid, name="Capital One Venture X", base_rate="2", point_value="0.01") == 303
    assert card(cid) == ("alex", "Capital One Venture X", 2.0)  # renamed in place, not copied
    assert call("alex", "/shares/add", card_id=cid, username="friend") == 303
    assert call("friend", "/cards/json?id=%d" % cid) == 200 and call("stranger", "/cards/json?id=%d" % cid) == 404
    assert call("friend", "/cards", id=cid, name="Mine now", base_rate="9", point_value="0.01") == 303
    assert card(cid) == ("alex", "Capital One Venture X", 2.0)  # shared is read-only
    # F5: the tick box shows for a shared card; cookie mine=1 leaves it out of the ranking
    body = page("friend", "/?q=dining&part=1")[1]
    assert 'id="shared" checked' in body and "Capital One Venture X (alex’s)" in body
    body = page("friend", "/?q=dining&part=1", cookie="theme=x; mine=1")[1]
    assert 'id="shared">' in body and "Capital One Venture X" not in body
    assert 'id="shared"' not in page("alex", "/?q=dining&part=1")[1]
    pct = lambda v: f"{v:g}%"
    gold, citi = (3, "Gold (sam’s)", 3, True, "", 7), (2, "Citi", 2, False, "", 8)
    assert mine_line([gold, citi], {8}, pct) == "<p>Not in your wallet? Your own best: Citi, 2%</p>"
    assert mine_line([citi], {8}, pct) == "" and mine_line([gold], set(), pct) == ""
    assert call("alex", "/cards", id=cid, name="Capital One Venture X", base_rate="2", point_value="0.01", rotating="1") == 303
    with db() as con:
        assert con.execute("select rotating from cards where id = ?", (cid,)).fetchone() == (1,)
    # stores: only the owner renames, deletes or shares one; sharing makes a partial name ("saf") find it
    assert call("alex", "/stores", name="Safeway", category="groceries") == 303
    # a store saved without a category (no map guess offline) asks what kind it is, not "Which store?" with one name
    assert call("alex", "/stores", name="Zzq Electronics", category="") == 303
    assert "What kind of store is" in page("alex", "/?q=zzq+electronics&part=1")[1]
    status, body = page("alex", "/stores", name="safeway")
    assert status == 400 and "You already have Safeway" in body
    with db() as con:
        sid = con.execute("select id from stores").fetchone()[0]
        store = lambda: con.execute("select owner, name, category from stores where id = ?", (sid,)).fetchone()
        con.execute("insert into store_cats values ('sa', 'dining')")  # so "sa" needs no map lookup
    assert call("friend", "/stores", id=sid, name="Mine", category="") == 400 and call("friend", "/stores/delete", id=sid) == 303
    assert call("friend", "/shares/add", store_id=sid, username="friend") == 400
    with db() as con:
        assert store() == ("alex", "Safeway", "groceries") and not con.execute("select 1 from store_shares").fetchone()
    assert "Safeway" not in page("friend", "/?q=saf&part=1")[1]
    assert call("alex", "/shares/add", store_id=sid, username="friend") == 303
    assert "Safeway" in page("friend", "/?q=saf&part=1")[1] and "Safeway" not in page("stranger", "/?q=saf&part=1")[1]
    assert "Safeway · groceries" in page("alex", "/?q=saf&part=1")[1] and "Safeway" not in page("alex", "/?q=sa&part=1")[1]
    assert all(call(u, "/stores") == 200 for u in ("alex", "friend", "stranger")) and call("friend", f"/stores?id={sid}") == 200
    assert call("alex", f"/stores?id={sid}") == 200
    # loyalty cards: only the store's owner adds or deletes one; a shared friend sees it in the answer; a bad EAN saves nothing
    loyalty_rows = lambda: db().execute("select count(*) from loyalty").fetchone()[0]
    assert call("friend", "/loyalty", store_id=sid, number="123", format="code_128") == 400 and loyalty_rows() == 0
    status, body = page("alex", "/loyalty", store_id=sid, number="40123456789", format="ean_13")
    assert status == 400 and "13 digits" in body and 'value="40123456789"' in body and loyalty_rows() == 0
    assert call("alex", "/loyalty", store_id=sid, number="4401-2345-67", format="code_128") == 303 and loyalty_rows() == 1
    with db() as con:
        assert con.execute("select holder, number, format from loyalty").fetchone() == ("alex", "4401234567", "code_128")
        lid = con.execute("select id from loyalty").fetchone()[0]
    assert 'data-show="L%d"' % lid in page("friend", "/?q=safeway&part=1")[1] and "data-show=" not in page("stranger", "/?q=safeway&part=1")[1]
    assert "barcode-detector.js" in page("alex", f"/stores?id={sid}")[1] and "barcode-detector.js" not in page("friend", f"/stores?id={sid}")[1]
    assert call("friend", "/loyalty/delete", id=lid) == 303 and loyalty_rows() == 1
    # Edit: a wrong type is fixed in place; a bad number shows in that card's Edit form, not the add form
    assert call("friend", "/loyalty", store_id=sid, id=lid, number="4006381333931", format="ean_13") == 400
    status, body = page("alex", "/loyalty", store_id=str(sid), id=str(lid), number="123", format="ean_13")
    assert status == 400 and "13 digits" in body and body.count(" open>") >= 1 and loyalty_rows() == 1
    assert call("alex", "/loyalty", store_id=sid, id=lid, number="4006381333931", format="ean_13") == 303 and loyalty_rows() == 1
    with db() as con:
        assert con.execute("select number, format from loyalty where id = ?", (lid,)).fetchone() == ("4006381333931", "ean_13")
    assert "<svg" in page("alex", "/loyalty/preview?format=ean_13&number=4006381333931")[1]
    assert "13 digits" in page("alex", "/loyalty/preview?format=ean_13&number=123")[1]
    assert call("alex", "/loyalty/delete", id=lid) == 303 and loyalty_rows() == 0
    # store offers: no card needed; a new store name makes the store; whoever sees the store may delete its offers
    assert call("stranger", "/offers") == 200  # no cards, still a page with the form
    assert call("alex", "/offers", card_id="", merchant="McDonald’s", deal="BOGO Big Mac") == 303
    with db() as con:
        mid, oid = con.execute("select s.id, o.id from offers o join stores s on s.id = o.store_id where s.name = 'McDonald’s' "
                               "and s.owner = 'alex' and o.card_id is null and o.ends is null").fetchone()
    assert call("friend", "/offers/delete", id=oid) == 303
    with db() as con:
        assert con.execute("select 1 from offers where id = ?", (oid,)).fetchone()  # not shared: still there
    assert call("alex", "/shares/add", store_id=mid, username="friend") == 303 and call("friend", "/offers/delete", id=oid) == 303
    with db() as con:
        assert not con.execute("select 1 from offers where id = ?", (oid,)).fetchone()
        n = con.execute("select count(*) from stores").fetchone()[0]
    assert call("friend", "/offers", card_id="", merchant="safeway", deal="$5 off $40", back="5", spend="40") == 303
    with db() as con:  # shared Safeway reused (its spelling), not a second store
        assert con.execute("select count(*) from stores").fetchone()[0] == n
        assert con.execute("select merchant, store_id, spend, back, back_pct from offers where deal = '$5 off $40'").fetchone() == ("Safeway", sid, 40.0, 5.0, 0)
        con.execute("insert into offers(store_id, merchant, deal, ends) values (?, 'Safeway', 'Gone deal', '2000-01-01')", (sid,))
    body = page("alex", "/?q=safeway&part=1")[1]
    assert "$5 off $40" in body and "own deal" in body and "no end date" in body and "Gone deal" not in body, body
    assert "$5 off $40" in page("alex", f"/stores?id={sid}")[1] and "Gone deal" not in page("alex", "/offers")[1]
    assert call("alex", "/offers", card_id="", merchant="Safeway", deal="x", ends="2000-01-01") == 400
    # F3: the service worker loads without a login; Which card names its login for the data copy (offline-b)
    status, body = page("", "/sw.js")
    assert status == 200 and b'"pages"' in SW_JS and '"pages"' in body and 'addEventListener("push"' in body
    body = page("alex", "/")[1]
    assert 'data-me="alex"' in body and "data-warm" not in body, body
    # offline-b: /data.json holds only what that login sees; alex's own card, store, loyalty card and offer stay his
    assert call("alex", "/cards", name="Hidden Card", base_rate="5", point_value="0.01") == 303
    assert call("alex", "/stores", name="Secret Shop", category="dining") == 303
    with db() as con:
        secret = con.execute("select id from stores where name = 'Secret Shop'").fetchone()[0]
        hid = con.execute("select id from cards where name = 'Hidden Card'").fetchone()[0]
    assert call("alex", "/loyalty", store_id=secret, number="777888999", format="code_128") == 303
    assert call("alex", "/offers", card_id=hid, merchant="Secret Shop", deal="Spend $50 get $10", spend="50", back="10") == 303
    with db() as con:  # a 6x dining rate alex noted didn't pay at Secret Shop, and one that ended
        con.executemany("insert into rules(card_id, category, rate, starts, ends, notes) values (?, 'dining', ?, ?, ?, '')",
                        [(hid, 6, None, None), (hid, 9, "2020-01-01", "2020-03-31")])
        con.execute("insert into notes values ('secret shop', ?, 6, 0, 'alex', '2026-11-01')", (hid,))
    c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    c.request("GET", "/data.json", headers={"X-Forwarded-User": "friend"})
    r = c.getresponse()
    assert r.status == 200 and r.getheader("Cache-Control") == "no-store" and r.getheader("Content-Type") == "application/json"
    friend = json.loads(r.read())
    c.close()
    mine = json.loads(page("alex", "/data.json")[1])
    assert all(w in json.dumps(mine) for w in ("Hidden Card", "Secret Shop", "777888999", "Spend $50 get $10"))
    assert '<div class="code"><svg' in dict(mine["loyalty"])["secret shop"]  # B3: the server-drawn barcode travels in the copy
    assert not any(w in json.dumps(friend) for w in ("Hidden Card", "Secret Shop", "777888999", "Spend $50 get $10")), friend
    assert friend["me"] == "friend" and "Capital One Venture X (alex’s)" in [x[1] for x in friend["cards"]]
    assert "Safeway" in [x[0] for x in friend["stores"]] and "4401234567" not in json.dumps(friend)  # its loyalty card was deleted
    stranger = json.loads(page("stranger", "/data.json")[1])
    assert stranger["cards"] == stranger["stores"] == stranger["offers"] == stranger["loyalty"] == stranger["notes"] == []
    assert page("", "/data.json")[0] == 401
    # offline-b: the JS answer from the copy picks the same card and value as the server, and matches stores the same way
    hero = re.compile(r'<h2 tabindex="-1">Use (.*?)</h2><p class="big">(.*?) back|<h2 tabindex="-1">(Which store\?|What kind)')
    asks = [("alex", u) for u in ("/?q=secret+shop&a=60", "/?q=Secret+Shop", "/?q=secret&a=40", "/?q=dining&at=Secret+Shop&a=60",
                                     "/?q=saf", "/?q=restaurants", "/?q=Safeway&a=abc")] + [("friend", "/?q=saf&a=60"), ("alex", "/?q=zzunsaved")]
    js = node_js("console.log(JSON.stringify(data.map(([d, u]) => offlineAnswer(u, d, false))))",
                 [({**(mine if u == "alex" else friend), "at": 0}, url) for u, url in asks])
    if js is not None:
        assert "What kind of store is zzunsaved?" in js.pop()  # offline there is no map or Wikidata to guess with
        assert "noted on 1 Nov" in js[1] and "$13.00 back" in js[0] and "Spend $50 get $10" in js[0], js[:2]
        for (u, url), got in zip(asks, js):
            want = page(u, url + "&part=1")[1]
            assert hero.search(want).groups() == hero.search(got).groups(), (url, hero.search(want), got)
            assert all((w in want) == (w in got) for w in ("Type an amount", "777888999", "<div class=\"code\"><svg", "noted on 1 Nov", "Spend $50 get $10")), url
        with db() as con:
            typed = ("saf", "Safeway", "sa", "secret", "shop", "safeway store", "x")
            assert node_js("console.log(JSON.stringify(data[1].map(t => storeMatch(data[0], t))))", [mine["stores"], typed]) == \
                [[list(x) for x in store_match(con, "alex", t)] for t in typed]
    with db() as con:
        con.execute("delete from notes")  # the notes checks below start from none
    with db() as con:
        con.execute("delete from store_cats")
    # a category tapped for a store is remembered; ?part=1 sends only the answer, which the chips swap in
    assert call("alex", "/?q=dining&at=Grubhub") == 200
    c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    c.request("GET", "/?q=grubhub&part=1", headers={"X-Forwarded-User": "alex", "Host": "cards.example"})
    answer = c.getresponse().read().decode()
    c.close()
    assert "(picked before)" in answer and " aria-current=true><span" in answer and "<main>" not in answer
    # one form for a card, a store or both: neither is refused; a card-only offer ("any store") is listed but joins no answer
    assert call("alex", "/offers", card_id="", merchant="", deal="x") == 400
    assert call("alex", "/offers", card_id=str(cid), merchant="", deal="Use Apple Pay 3 times, get $10", back="10") == 303
    assert "Any store" in page("alex", "/offers")[1] and "Apple Pay" not in page("alex", "/?q=grubhub&a=60&part=1")[1]
    with db() as con:
        con.execute("delete from offers where merchant = ''")
    # F2: an amount makes a card offer count (or says why not); Remove offer deletes it and goes back to the answer
    assert call("alex", "/offers", card_id=str(cid), merchant="Grubhub", deal="Spend $50 get $10") == 303  # numbers read from the deal text
    with db() as con:
        gid = con.execute("select id from offers where merchant = 'Grubhub'").fetchone()[0]
    status, body = page("alex", "/?q=grubhub&a=abc&part=1")
    assert status == 200 and "Type an amount" in body and "% back" in body, body
    body = page("alex", "/?q=grubhub&a=60&part=1")[1]
    assert "$11.20 back <small>on $60" in body and "+ $10 Grubhub offer (spend $50+, no end date" in body and "Remove offer" in body, body
    assert "&amp;a=60" in body  # chips keep the amount
    body = page("alex", "/?q=grubhub&a=40&part=1")[1]
    assert "needs $50+; you said $40" in body and "Remove offer" not in body, body
    c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    c.request("POST", "/offers/delete", urllib.parse.urlencode({"id": gid, "next": "/?q=grubhub&a=60"}),
              {"X-Forwarded-User": "alex", "Content-Type": "application/x-www-form-urlencoded"})
    r = c.getresponse()
    assert r.status == 303 and r.getheader("Location").endswith("/?q=grubhub&a=60"), r.getheader("Location")
    c.close()
    with db() as con:
        assert not con.execute("select 1 from offers where id = ?", (gid,)).fetchone()
    # F4: a stranger can't note alex's card; friend (shared) can, and it flips the answer; the card's owner removes it
    with db() as con:
        con.execute("insert into rules(card_id, category, rate) values (?, 'dining', 4)", (cid,))
    assert "Didn’t get 4x here?" in page("alex", "/?q=grubhub&part=1")[1]
    def notes():
        with db() as con:
            return con.execute("select store, card_id, rate, earned, by from notes").fetchall()
    assert call("stranger", "/notes", store="grubhub", card_id=cid, rate="4", earned="0") == 303 and notes() == []
    assert call("friend", "/notes", store="grubhub", card_id=cid, rate="4", earned="0", next="/?q=grubhub") == 303
    assert notes() == [("grubhub", cid, 4.0, 0, "friend")]
    body = page("alex", "/?q=grubhub&part=1")[1]
    assert "4x on dining" not in body and "2x here: friend noted on" in body and "it didn't earn 4x" in body and "Remove note" in body, body
    assert call("stranger", "/notes/delete", store="grubhub", card_id=cid) == 303 and notes()
    assert call("alex", "/notes/delete", store="grubhub", card_id=cid) == 303 and notes() == []
    assert call("friend", "/notes", store="safeway", card_id=cid, rate="4", earned="1") == 303
    assert "earned 4x here" in page("friend", f"/stores?id={sid}")[1]
    with db() as con:
        con.execute("delete from notes")
        con.execute("delete from rules where card_id = ? and category = 'dining'", (cid,))
    # vendored files: the right type (the browser refuses to compile wasm served as anything else) and the whole file
    for path, (data, ctype) in STATIC.items():
        c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
        c.request("GET", path, headers={"X-Forwarded-User": "alex"})
        r = c.getresponse()
        assert (r.status, r.getheader("Content-Type"), r.read()) == (200, ctype, data), path
        c.close()
    assert STATIC["/zxing_reader.wasm"][1] == "application/wasm" and STATIC["/zxing_reader.wasm"][0][:4] == b"\0asm"
    # the Offers screen, the posts panel's address, forgetting a store pick
    assert call("alex", "/offers") == 200 and call("alex", "/posts") == 404 and call("alex", "/cards") == 200
    assert call("alex", f"/cards?edit={cid}") == 200
    assert call("alex", "/stores/forget", store="grubhub") == 303
    with db() as con:
        assert not con.execute("select 1 from store_cats").fetchone()
    # checking a card against its page: a rate whose words are gone is reported once and listed under "Needs a look"
    global page_text, llm_json
    real, page_text = page_text, lambda url, limit=20000: "Earn 2X miles on every purchase"
    with db() as con:
        con.execute("update cards set source_url = 'https://x.example/', base_quote = '2X miles on every purchase' where id = ?", (cid,))
        con.execute("delete from rules where card_id = ?", (cid,))
        con.execute("insert into rules(card_id, category, rate, quote) values (?, 'hotels', 10, '10X miles on hotels')", (cid,))
    assert verify_card(cid) == (2, 1, ["hotels 10"]) and verify_card(cid) == (2, 1, [])
    with db() as con:  # "I checked it myself": the page check leaves it alone and it no longer needs a look
        con.execute("update rules set ok = 2 where card_id = ?", (cid,))
    assert verify_card(cid) == (1, 0, [])
    with db() as con:
        assert not [x for x in needs_look(con, "alex", "2026-11-12") if x[0] == cid and "not found" in x[2]]
        con.execute("update rules set ok = 0 where card_id = ?", (cid,))
    with db() as con:
        assert (cid, "Capital One Venture X", "1 rate(s) not found on its page") in needs_look(con, "alex", "2026-11-12")
    assert call("alex", "/cards") == 200 and call("alex", f"/cards?edit={cid}") == 200
    # rates not checked for 90 days: a stale line until the owner taps "Still right"; a friend's tap changes nothing
    today = date.today().isoformat()
    with db() as con:
        con.execute("update cards set checked = ? where id = ?", ((date.today() - timedelta(days=91)).isoformat(), cid))
    def stale_line():
        with db() as con:
            return [w for i, _, w in needs_look(con, "alex", today) if i == cid and w.startswith(STALE)]
    assert stale_line() and call("alex", "/cards") == 200
    assert call("friend", "/cards/looked", id=cid) == 303 and stale_line()
    assert call("alex", "/cards/looked", id=cid) == 303 and not stale_line()
    # a card picked from opencard-db whose page can't be read: the form is filled from the database; the fee note is saved
    def no_page(*a, **k):
        raise ValueError("no page")
    page_text = no_page
    _open[:] = time.time(), {"us-x": {"id": "us-x", "name": "X Card", "issuer": "Bank", "official_url": "https://x.example/",
                                      "rewards": {"base_rate": {"points_per_dollar": 1}, "categories": [{"label": "Dining", "points_per_dollar": 3}]}}}
    assert call("alex", "/cards/open") == 200 and call("alex", "/cards/open", card="nope") == 400
    _open[1]["us-y"] = {**_open[1]["us-x"], "id": "us-y", "name": "X Card Plus"}
    assert call("alex", "/cards/open", card="x card") == 200  # two match: a page to tap one on
    assert open_matches("x", ["X Card · Bank", "X Card Plus · Bank"]).count("<button") == 2
    del _open[1]["us-y"]
    assert call("alex", "/cards/open", card="X Card · Bank") == 200 and call("alex", "/cards/open", card="x ca") == 200
    page_text = real
    # an offer read from selected text: quote checked against it, past or bad end dates left empty; other sites refused
    real_llm, llm_json = llm_json, lambda prompt: {"offers": [
        {"merchant": "Walmart", "deal": "Spend $50, get $10 back", "ends": "2099-12-31", "quote": "spend $50 or more, get $10 back"},
        {"merchant": "Old", "deal": "5% back", "ends": "2001-01-01", "quote": "made up"}, {"merchant": "", "deal": "x"}, "junk",
        {"merchant": "walmart", "deal": "older round", "ends": "2099-01-01"}, {"merchant": "Target", "deal": "5% back", "ends": "soon"}]}
    sel = "Amex Offer: Walmart, spend $50 or more, get $10 back. Ends 12/31."
    assert read_offers(sel) == [("Walmart", "Spend $50, get $10 back", "2099-12-31", ("spend $50 or more, get $10 back", True)),
                                ("Target", "5% back", "", ("", False))]
    assert call("alex", "/offers/fill", text=sel, card="1") == 200
    one = page("alex", "/offers/fill", text=sel, merchant="target")[1]  # from Target's page: Target's offer only
    assert "Target" in one and "Walmart" not in one and "Walmart" in page("alex", "/offers/fill", text=sel, merchant="Costco")[1]
    assert 'name="spend" type="number" inputmode="decimal" min="0" step="0.01" value="50"' in page(
        "alex", "/offers?" + urllib.parse.urlencode({"deal": "Spend $50, get $10 back"}))[1]
    assert 'href="/offers?card=1#add"' in page("alex", "/cards")[1]
    assert [bool(BONUS_POST.search(t)) for t in ("Chase Sapphire Preferred 100k Sign-Up Bonus", "Elevated 90,000 points offer",
            "Amex Offer: Spend $50 at Walmart, get $10", "Sapphire Preferred: 10% back at DoorDash", "Get a 5% bonus at Amazon",
            "Morgan Stanley Blue Cash Preferred, $350 Bonus and Waived Fee", "Spend $50, get $10 offer")] \
        == [True, True, False, False, False, True, False]
    hits = [(t, "l", "2026-11-01", "B") for t in ("Best Posts Last Week: 100% Off UberEats & Safeway $20 Off",
            "[Expired] Safeway: $10 off $50", "Safeway/Vons: $40 Off $75+ Online Orders", "Capital One Shopping: 7% Back at Apple",
            "New Amex Offers for Alaska Airlines and Safeway", "Safeway Pharmacy Review")]
    assert [x[0] for x in deal_posts(hits, "safeway")] == [hits[2][0], hits[4][0]]
    assert [title_ended(t, "2026-11-01", "2026-11-15") for t in ("Get 10x (11/1 – 11/7)", "7% Back (11/14 Only)",
            "Deal (11/1 - 11/30)", "Spend $50")] == [True, True, False, False] and not title_ended("X (1/5)", "2026-12-20", "2026-12-28")
    assert [x[0] for x in deal_posts([("Rakuten: $175 Bonus For Citi Strata Premier Signup", "l", "", "B"), ("Rakuten: Get $100 For Chase INK Cash or $25 For Freedom Unlimited", "l", "", "B"),
            ("Rakuten Offers 10,000 Bilt Points ($100) Bonus For Chase Freedom Unlimited", "l", "", "B"),
            ("Chase Freedom Unlimited: 10x With Paze", "l", "", "B")], "freedom unlimited", card=True)] == ["Chase Freedom Unlimited: 10x With Paze"]
    assert call("alex", "/read?url=https://evil.example/x") == 400 and call("alex", "/offers/fill", url="https://evil.example/x") == 400
    llm_json = real_llm
    assert call("alex", "/cards", name="Fee card", base_rate="1", point_value="0.01", facts="Annual  fee $95") == 303
    with db() as con:
        assert con.execute("select facts from cards where name = 'Fee card'").fetchone() == ("Annual fee $95",)
    assert call("alex", "/cards") == 200
    # Settings: each login's own, checked, and used by the screens, the AI switch and the reminder jobs
    assert 'href="https://www.cashbackmonitor.com/search.php?q=Safeway"' in page("alex", "/?q=safeway&part=1")[1]
    assert "tag=shopping-portals" in page("alex", "/offers")[1]
    assert call("alex", "/settings") == 200 and call("alex", "/settings", section="lookups", roundup="1") == 303
    with db() as con:
        assert [prefs(con, "alex")[k] for k in ("roundup", "places", "wikidata", "ai", "portals")] == [True, False, False, False, False]
        assert prefs(con, "friend")["ai"] is True
    assert "cashbackmonitor" not in page("alex", "/?q=safeway&part=1")[1] and "Shopping portals" not in page("alex", "/offers")[1]
    assert call("alex", "/posts?tag=rakuten") == 404
    assert "AI is off in Settings" in page("alex", "/offers/fill", text=sel)[1]
    assert "off in Settings" in page("alex", "/near?lat=1&lon=1")[1] and '<p hidden><button type="button" id="near"' in page("alex", "/")[1]
    assert call("alex", "/settings", section="reminders", hour="25") == 400
    assert call("alex", "/settings", section="reminders", hour="7", remind="news") == 303
    with db() as con:
        assert prefs(con, "alex")["remind_off"] == [k for k in REMINDERS if k != "news"]
        due = due_users(con, datetime(2026, 11, 20, 8), {})
        assert "alex" in due and "friend" not in due and not due_users(con, datetime(2026, 11, 20, 8), {"alex": "2026-11-20"}).get("alex")
        assert wanted(due, ["alex", "friend"], "news") == ["alex"] and wanted(due, ["alex"], "stale") == []
    assert call("alex", "/settings", section="blogs", blog="Doctor of Credit") == 303
    assert call("alex", "/settings", section="add_blog", name="Mine", url="https://127.0.0.1/") == 400  # not a public site
    assert call("alex", "/settings", section="tags") == 303 and call("alex", "/settings", section="nope") == 400
    with db() as con:
        assert blog_sources(prefs(con, "alex")) == {"Doctor of Credit": DOC} and offer_tags(prefs(con, "alex")) == {}
        assert len(blog_sources(prefs(con, "friend"))) == len(SOURCES)
    assert TAG.fullmatch("https://www.doctorofcredit.com/tag/citi-merchant-offers/")[1] == "citi-merchant-offers" and not TAG.fullmatch("../x")
    assert call("alex", "/settings", section="tiles", listed="dining") == 303  # listed and not ticked: hidden
    assert json.loads(page("alex", "/data.json")[1])["tiles_off"] == ["dining"]
    assert call("alex", "/settings", section="offers", soon_days="3", post_months="2") == 303
    assert "from the last 2 months" in page("alex", "/offers")[1]
    with db() as con:
        vx = con.execute("select id from cards where owner = 'alex' and name like '%Venture X'").fetchone()[0]
    assert call("alex", "/settings", section="nicks", **{f"nick_{vx}": "  VX  "}) == 303
    with db() as con:
        assert (vx, "VX") in [r[:2] for r in card_rows(con, "alex")[0]] and (vx, "VX") not in [r[:2] for r in card_rows(con, "friend")[0]]
    saved = json.loads(page("alex", "/settings/backup.json")[1])
    assert saved["settings"]["nicks"] == {"Capital One Venture X": "VX"} and saved["cards"] and saved["login"] == "alex"

    def restore_as(user, body):
        c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
        c.request("POST", "/settings/restore", body, {"X-Forwarded-User": user, "Content-Type": "application/json"})
        r = c.getresponse()
        got = r.status, r.read().decode()
        c.close()
        return got
    assert restore_as("newbie", "{}")[0] == 400 and restore_as("newbie", "not json")[0] == 400
    got = restore_as("newbie", json.dumps(saved))
    assert got[0] == 200 and got[1].startswith(f"Restored: {len(saved['cards'])} cards, {len(saved['stores'])} stores"), got
    assert restore_as("newbie", json.dumps(saved))[1].startswith("Restored: 0 cards, 0 stores, 0 loyalty cards, 0 offers"), "added twice"
    again = json.loads(page("newbie", "/settings/backup.json")[1])
    assert [c["name"] for c in again["cards"]] == [c["name"] for c in saved["cards"]] and len(again["offers"]) == len(saved["offers"])
    assert again["settings"] == {**saved["settings"]} and again["stores"] == saved["stores"]
    assert call("", "/") == 401
    server.shutdown()


if __name__ == "__main__":
    if sys.argv[1:] == ["test"]:
        self_test()
        sys.exit()
    with db() as con:
        upgrade(con)
    ICONS.update({f"/icon-{n}.png": icon_png(n) for n in (192, 512)})
    vapid()
    threading.Thread(target=daily_loop, daemon=True).start()
    print("card-picker on :8000", flush=True)
    ThreadingHTTPServer(("", 8000), Handler).serve_forever()
