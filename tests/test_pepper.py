from datetime import datetime, timedelta, timezone

from dealradar.models import Deal, PepperThread
from dealradar.pepper import feeds
from dealradar.pepper.draft import PEPPER_CATEGORIES, euro, make_draft, make_title, pepper_category
from dealradar.pepper.match import Weights, find_duplicates, model_tokens, score, tokens
from dealradar.store import Store
from tests.helpers import RSS, thread_card

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def deal(title, price=49.99, brand=None, source="lidl", **kw):
    return Deal(source=source, product_id=title[:8], title=title, url="https://www.lidl.nl/p/x", price=price,
                brand=brand, **kw)


def thread(title, merchant="Lidl", price=None, days_ago=1, tid="1", expired=False):
    return PepperThread(thread_id=tid, title=title, url=f"https://nl.pepper.com/aanbiedingen/x-{tid}",
                        merchant=merchant, price=price, published_at=NOW - timedelta(days=days_ago),
                        expired=expired)


# -- feeds ----------------------------------------------------------------------

def test_parse_price():
    assert feeds.parse_price("€1.439,10") == 1439.10
    assert feeds.parse_price("€359") == 359.0
    assert feeds.parse_price("GRATIS") == 0.0
    assert feeds.parse_price(None) is None


def test_parse_rss():
    items = feeds.parse_rss(RSS)
    assert [t.thread_id for t in items] == ["430500", "430409"]
    assert items[0].merchant == "Lidl" and items[0].price == 49.99
    assert items[1].price == 1439.10
    assert items[0].published_at.tzinfo is not None


def test_parse_thread_list_and_merchant_page():
    page = thread_card() + thread_card(threadId="1", type="Voucher", titleSlug="code", isExpired=True)
    items = feeds.parse_thread_list(page)
    assert items[0].url == "https://nl.pepper.com/aanbiedingen/parkside-accu-klopboormachine-428895"
    assert items[0].merchant == "Lidl" and items[0].price == 59.99
    assert items[1].url.endswith("/kortingscode/code-1") and items[1].expired
    merchant = feeds.parse_merchant_page(
        '<a href="https://nl.pepper.com/aanbiedingen/lidl-afwasmiddel-425000?itm=1">x</a>', "Lidl"
    )
    assert merchant[0].title == "lidl afwasmiddel" and merchant[0].thread_id == "425000"


def test_store_keeps_real_title_over_merchant_slug():
    store = Store(":memory:")
    store.upsert_threads(feeds.parse_thread_list(thread_card()))
    store.upsert_threads([PepperThread(thread_id="428895", title="slug only", url="u", merchant="Lidl",
                                       origin="merchant")])
    (t,) = list(store.threads())
    assert t.title.startswith("Parkside Performance accu klopboormachine") and t.price == 59.99


# -- matching -------------------------------------------------------------------

def test_tokens_drop_noise():
    assert tokens("PARKSIDE® 20 V Accu's met lader - 2x 2 Ah voor €19,99 @ Lidl") == ["parkside", "accu", "lader"]
    assert model_tokens(tokens("Philips Airfryer NA229/00")) == {"na229"}


def test_same_product_is_strong_duplicate():
    d = deal("PHILIPS Airfryer 4,2 L NA229/00", brand="PHILIPS")
    t = thread("Philips Airfryer NA229/00 4,2L voor €49,99 @ Lidl", price=49.99)
    m = score(d, t)
    assert m.strong and any("modelnummer" in r for r in m.reasons)


def test_other_shop_and_price_lower_score():
    d = deal("Dyson V8 Cyclone steelstofzuiger", price=199)
    same = score(d, thread("Dyson V8 Cyclone draadloze stofzuiger", merchant="Lidl", price=199)).score
    other = score(d, thread("Dyson V8 Cyclone draadloze stofzuiger", merchant="MediaMarkt", price=399)).score
    assert other < same - 0.3


def test_house_brand_alone_is_not_a_duplicate():
    corpus = [
        "PARKSIDE 20 V Accu - 4 Ah",
        "PARKSIDE 20 V Accu-schroefboormachine 45 Nm",
        "PARKSIDE Accu-mini-kettingzaag 12 V",
        "PARKSIDE Accu-heggenschaar",
        "PARKSIDE Accu-grasmaaier",
        "Parkside performance accu klopboormachine 20v 64nm incl koffer accu lader ratel",
    ]
    w = Weights(corpus)
    d = deal("PARKSIDE PERFORMANCE 20 V Accu-schroefboormachine - 60 Nm (Excl. accu en lader)", price=29.99)
    t = thread(corpus[-1], price=59.99)
    assert not score(d, t, w).strong


def test_find_duplicates_respects_lookback():
    d = deal("Silvercrest melkopschuimer RVS", price=19.99)
    old = thread("SilverCrest RVS melkopschuimer @ Lidl", price=19.99, days_ago=90, tid="9")
    new = thread("SilverCrest RVS melkopschuimer @ Lidl", price=19.99, days_ago=2, tid="10")
    found = find_duplicates(d, [old, new], now=NOW)
    assert [m.thread.thread_id for m in found] == ["10"]


# -- drafts ---------------------------------------------------------------------

def test_make_title_and_limits():
    d = deal("PARKSIDE PERFORMANCE® 20 V Accu-gereedschapsset - 7-delig", price=199.0,
             brand="PARKSIDE PERFORMANCE")
    assert make_title(d) == "Parkside Performance 20 V Accu-gereedschapsset - 7-delig voor €199 @ Lidl"
    long = deal("X " * 120, price=1.5)
    assert len(make_title(long)) <= 140 and make_title(long).endswith("voor €1,50 @ Lidl")


def test_euro_format():
    assert euro(1439.1) == "1.439,10" and euro(49.0) == "49" and euro(0.48) == "0,48"


def test_draft_fields():
    d = deal("Paprika chips 200 g", price=0.48, old_price=1.92, discount_pct=75,
             category_path="Eten & drinken/Snoep & snacks", online=False, in_store=True,
             start=datetime(2026, 11, 30, 23, 0, tzinfo=timezone.utc),
             end=datetime(2030, 12, 6, 22, 59, tzinfo=timezone.utc))
    dr = make_draft(d)
    assert dr.category == "Boodschappen" and dr.category in PEPPER_CATEGORIES
    assert dr.availability == "Offline" and dr.locations == "Landelijk"
    assert dr.start_date == "01-12-2026" and dr.end_date == "06-12-2030"  # Amsterdam time
    assert "eigen woorden" in dr.description and "was €1,92, -75%" in dr.description
    assert dr.price == "0,48" and dr.lowest_price_elsewhere == ""


def test_draft_warns_about_recommended_price():
    d = deal("LOL Surprise! Pop", price=9.99, old_price=26.99, discount_pct=63, old_price_is_recommended=True)
    assert any("adviesprijs" in w for w in make_draft(d).warnings)


def test_category_mapping():
    cases = {
        "Assortiment/Keuken & Huishouden/Keukenapparatuur/Koffie/Koffie toebehoren/Melkopschuimers": "Home & Living",
        "Assortiment/Sport en hobby/Autotoebehoren/Overige autoaccessoires": "Auto & Motor",
        "Assortiment/Tuin & Klussen/Garage/Machines & Apparatuur/Compressoren": "Tuin & Doe-het-zelf",
        "Assortiment/Sport en hobby/Outdoor/Kampeeruitrusting/Thermoskannen": "Sport & Outdoor",
        "Assortiment/Wonen en slapen/Beddengoed en matrassen/Hoeslakens": "Home & Living",
        "Assortiment/Wonen en slapen/Tuinmeubelen": "Tuin & Doe-het-zelf",
        "Assortiment/Mode/Kindermode": "Mode & Accessoires",
        "Assortiment/Kinderwereld/Speelgoed": "Familie & Kinderen",
        "Assortiment/Levensmiddelen & drogisterij/Cosmetica voor baby & kind": "Beauty & Gezondheid",
        "Assortiment/Multimedia/ Telecom & navigatie": "Telecom & Internet",
        "Assortiment/Multimedia/TV en audio": "Elektronica",
        "Assortiment/Boeken & media/Kinder- en jeugdboeken": "Cultuur & Vrije Tijd",
        "Eten & drinken/Snoep & snacks": "Boodschappen",
    }
    for path, expected in cases.items():
        assert pepper_category(deal("Product", category_path=path)) == expected, path
    # "automatische" is not "auto"; without a path the title decides
    assert pepper_category(deal("Volautomatische koffiemachine")) == "Home & Living"
    assert pepper_category(deal("Iets onbekends")) == "Home & Living"
