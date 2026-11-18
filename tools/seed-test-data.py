# Seed card-picker with test data: 20 more cards (opencard-db), 25 stores, real offers (Doctor of Credit, 2026-11-15)
# and 4 made-up loyalty cards. Safe to rerun (skips what exists). Back up first, then: docker compose exec -T app python - < tools/seed-test-data.py
import os
import sys
sys.path.insert(0, "/app")
import app as A

ME = os.environ.get("OWNER", "alex")  # the login to seed for
CARDS = ["us-amex-gold", "us-amex-platinum", "us-amex-blue-cash-everyday", "us-amex-delta-skymiles-gold",
         "us-chase-freedom-flex", "us-chase-sapphire-reserve", "us-chase-united-explorer", "us-capital-one-savor",
         "us-capital-one-quicksilver", "us-citi-double-cash", "us-citi-custom-cash", "us-citi-strata-premier",
         "us-citi-costco-anywhere-visa-card-by-citi", "us-discover-it-cash-back", "us-wells-fargo-active-cash",
         "us-wells-fargo-autograph", "us-bank-of-america-customized-cash-rewards", "us-us-bank-cash-plus", "us-amex-blue-cash-preferred", "us-chase-freedom-unlimited",
         "us-chase-sapphire-preferred", "us-capital-one-venture-x", "us-chase-amazon-prime",
         "us-column-bilt-blue", "us-apple-card"]
ROTATING = {"us-chase-freedom-flex", "us-discover-it-cash-back"}
STORES = {"Safeway": "groceries", "Chipotle": "dining", "Albertsons": "groceries", "Costco": "wholesale clubs",
          "Target": "department stores", "Walmart": "department stores", "Amazon": "amazon", "Whole Foods": "whole foods",
          "Trader Joe's": "groceries", "Kroger": "groceries", "CVS": "drugstores", "Walgreens": "drugstores",
          "Home Depot": "home improvement", "Lowe's": "home improvement", "Best Buy": "", "Starbucks": "dining",
          "McDonald's": "dining", "DoorDash": "dining", "Uber Eats": "dining", "Shell": "gas", "Chevron": "gas",
          "Netflix": "streaming", "Marriott": "hotels", "Instacart": "online groceries", "Macy's": "department stores"}
# (card name word(s) to find the card, or None for the store's own deal; merchant; deal; ends; spend; back; back_pct; cap)
OFFERS = [
    ("Gold Card", "Shell", "10% back on Shell gas, up to $10", "2026-11-30", None, 10, 1, 10),
    ("Gold Card", "Avis", "Spend $350, get $75 back", "2026-12-31", 350, 75, 0, None),
    ("Gold Card", "Amazon", "Spend $150, get 1,200 points (about $12), up to 3 times", None, 150, 12, 0, None),
    ("Platinum Card", "Southwest Airlines", "Spend $300, get $60 back", None, 300, 60, 0, None),
    ("Platinum Card", "IHG", "Spend $250 on rooms, get $50 back", None, 250, 50, 0, None),
    ("Platinum Card", "Marriott", "Luxury brands: spend $1,000, get $200 back", "2026-11-30", 1000, 200, 0, None),
    ("Blue Cash Everyday", "Best Buy", "Spend $250, get $25 back", None, 250, 25, 0, None),
    ("Blue Cash Preferred", "Tim Hortons", "Spend $10, get $5 back (2 times)", None, 10, 5, 0, None),
    ("Blue Cash Preferred", "YouTube TV", "Spend $39.99, get $20 back", "2026-12-31", 39.99, 20, 0, None),
    ("Blue Cash Preferred", "Kroger", "15% back, up to $15 (targeted)", None, None, 15, 1, 15),
    ("Delta SkyMiles", "", "Use Apple Pay 3 times, get $10 back", None, None, 10, 0, None),
    ("Freedom Unlimited", "Lowe's", "10% back, up to $50", None, None, 10, 1, 50),
    ("Sapphire Preferred", "Marriott", "10% back, up to $85", None, None, 10, 1, 85),
    ("Sapphire Reserve", "Lyft", "10% back, up to $10", None, None, 10, 1, 10),
    ("Freedom Flex", "eBay", "5% back, up to $10", None, None, 5, 1, 10),
    ("Prime Visa", "Giftcards.com", "5% back, up to $40", None, None, 5, 1, 40),
    ("Venture X", "Home Depot", "Spend $20+, get 1,000 miles ($10)", None, 20, 10, 0, None),
    ("Quicksilver", "eBay", "Spend $100+, get $50 back (YMMV)", None, 100, 50, 0, None),
    ("Double Cash", "CVS", "Spend $15, get $5 off", None, 15, 5, 0, None),
    ("Custom Cash", "Starbucks", "$5 off a $25 Starbucks eGift card (3 times)", None, 25, 5, 0, None),
    ("Strata Premier", "Home Depot", "$5 off $50 (3 times)", None, 50, 5, 0, None),
    ("Autograph", "British Airways", "10% off a $250+ fare", "2026-11-27", 250, 10, 1, None),
    (None, "Walmart", "$10 off $35+ delivery or pickup, code SAVE3X (next 3 orders)", None, 35, 10, 0, None),
    (None, "Instacart", "Free turkey up to $40 with $10 of other items (11/18–11/22)", "2026-11-22", 10, 40, 0, None),
    (None, "Kroger", "4x fuel points on Visa/Mastercard gift cards", "2026-12-01", None, None, 0, None),
    (None, "Costco", "$100 Grubhub gift card for $79.99", None, 79.99, 20.01, 0, None),
    (None, "Uber Eats", "Prime members: $20 off two orders + 5% back", "2026-12-05", None, 20, 0, None),
    (None, "Walgreens", "Free 8x10 photo print, code XLFREE", None, None, None, 0, None),
]
# made-up numbers (valid check digits where the type has one): test data, not real accounts
LOYALTY = [("Safeway", "upc_a", "012345678905"), ("CVS", "code_128", "TEST-EXTRACARE-0042"),
           ("Costco", "code_128", "111222333444"), ("Target", "qr_code", "TARGET-CIRCLE-TEST-7731")]

db = A.opencards()
assert db, "opencard-db unreachable"
with A.db() as con:
    cats = A.all_categories(con, ME)
    added = 0
    for oid in CARDS:
        card, facts = A.open_card(db[oid], cats)
        if con.execute("select 1 from cards where owner = ? and name = ?", (ME, card["name"])).fetchone():
            continue
        base = card["base_rate"] if isinstance(card["base_rate"], (int, float)) else 1
        cid = con.execute("insert into cards(owner, name, base_rate, point_value, doc_tag, rotating, source_url, base_quote, "
                          "base_ok, checked, news_term, facts) values (?,?,?,?,?,?,?,?,?,?,?,?)",
                          (ME, card["name"], base, card["point_value"] or 0.01, "", int(oid in ROTATING), card["source_url"],
                           "", None, "", "", facts)).lastrowid
        rules = [(cid, r["category"], r["rate"], None, None, r["notes"][:200], "", None)
                 for r in card["categories"] if isinstance(r["rate"], (int, float))]
        con.executemany("insert into rules(card_id, category, rate, starts, ends, notes, quote, ok) values (?,?,?,?,?,?,?,?)", rules)
        A.log_change(con, cid, card["name"], "created", ME, "catalog", card["source_url"], [f"{len(rules)} rates from opencard-db (seed)"])
        added += 1
    for name, cat in STORES.items():
        row = con.execute("select id from stores where owner = ? and lower(name) = lower(?)", (ME, name)).fetchone()
        if row:
            con.execute("update stores set name = ?, category = case when category = '' then ? else category end where id = ?", (name, cat, row[0]))
        else:
            con.execute("insert into stores(owner, name, category) values (?,?,?)", (ME, name, cat))
    # opencard-db labels the importer maps loosely (open_card's shortcut): fix by hand.
    # (card name part, category, new category or None = delete). Rates stay opencard-db's.
    FIX = [("Double Cash", "hotels", "citi travel"), ("Strata Premier", "hotels", "citi travel"),
           ("Platinum Card", "hotels", "amex travel"), ("Costco", "gas", "costco gas"), ("Costco", "ev charging", "gas"),
           ("Costco", "All other Costco and Costco.com purchases", "wholesale clubs"), ("Strata Premier", "ev charging", "gas"),
           ("Autograph", "transit", "gas"), ("Autograph", "Phone plans", "phone & internet"),
           ("Blue Cash Everyday", "U.S. online retail purchases", "online shopping"),
           ("Customized Cash", "Choice category for the first year", None), ("Customized Cash", "Choice category after the first year", "gas"),
           ("Freedom Flex", "Quarterly bonus categories after activation", None), ("Freedom Flex", "Lyft purchases through September 30, 2027", None),
           ("Discover it", "Rotating quarterly categories (activation required)", None),
           ("United Explorer", "All other eligible United purchases", None), ("United Explorer", "Hotel stays booked with the hotel", "hotels"),
           ("Delta SkyMiles", "Delta purchases made directly with Delta", None), ("Custom Cash", "Top eligible spend category each billing cycle", None),
           ("Apple Card", "Apple and select merchants (Ace Hardware, Booking.com, ChargePoint, Exxon Mobil, Nike, T-Mobile, Uber, Walgreens & more)", None),
           ("Apple Card", "Any purchase using Apple Card with Apple Pay", None), ("Bilt", "dining", None), ("Bilt", "Lyft (linked account, total)", None),
           ("Bilt", "Rent & mortgage (housing-only rewards selected)", None), ("Bilt", "travel", None),
           ("Bilt", "hotels", "bilt travel"), ("Bilt", "flights", "bilt travel"),
           ("Cash+", "5% cash back on two categories you choose each quarter (first $2,000 in combined eligible purchases)", None),
           ("Cash+", "travel", "u.s. bank travel")]
    for part, cat, to in FIX:
        ids = [i for (i,) in con.execute("select id from cards where owner = ? and name like ?", (ME, f"%{part}%"))]
        where = "where card_id = ? and (category = ? or category = substr(?, 1, 40))"  # labels were cut to 40
        for i in ids:
            if to:
                con.execute(f"update rules set category = ? {where}", (to, i, cat, cat))
            else:
                con.execute(f"delete from rules {where}", (i, cat, cat))
    savor = con.execute("select id from cards where owner = ? and name like '%Savor%'", (ME,)).fetchone()[0]
    if not con.execute("select 1 from rules where card_id = ? and category = 'dining'", (savor,)).fetchone():
        con.executemany("insert into rules(card_id, category, rate, notes) values (?,?,3,?)",
                        [(savor, c, "from Capital One's page (missing in opencard-db)") for c in ("dining", "entertainment", "streaming")])
    left = con.execute("select c.name, r.category from rules r join cards c on c.id = r.card_id where c.owner = ? and "
                       "r.category not in (" + ",".join("?" * len(cats)) + ") and r.category not like '% travel' and r.category != 'costco gas'",
                       (ME, *cats)).fetchall()
    print("rules left with a label, not a category:", left)
    cards = con.execute("select id, name from cards where owner = ?", (ME,)).fetchall()
    n_off = 0
    for words, merchant, deal, ends, spend, back, pct, cap in OFFERS:
        cid = sid = None
        if words:
            hit = [i for i, n in cards if words.lower() in n.lower()]
            assert len(hit) >= 1, words
            cid = hit[0]
        else:
            sid = con.execute("select id from stores where owner = ? and name = ?", (ME, merchant)).fetchone()[0]
        if con.execute("select 1 from offers where merchant = ? and deal = ?", (merchant, deal)).fetchone():
            continue
        con.execute("insert into offers(card_id, store_id, merchant, deal, ends, spend, back, back_pct, cap, added) "
                    "values (?,?,?,?,?,?,?,?,?,?)", (cid, sid, merchant, deal, ends, spend, back, pct, cap, "2026-11-15"))
        n_off += 1
    for store, fmt, num in LOYALTY:
        sid = con.execute("select id from stores where owner = ? and name = ?", (ME, store)).fetchone()[0]
        if not con.execute("select 1 from loyalty where store_id = ?", (sid,)).fetchone():
            con.execute("insert into loyalty(store_id, holder, number, format) values (?,?,?,?)",
                        (sid, ME, A.loyalty_number(fmt, num), fmt))
    print("cards added", added, "| offers added", n_off)
    print({t: con.execute(f"select count(*) from {t}").fetchone()[0] for t in ("cards", "rules", "stores", "offers", "loyalty")})
