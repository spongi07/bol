import csv
import gzip
import urllib.robotparser
from urllib.parse import parse_qs, urlsplit

import pytest

from dealradar.config import HttpConfig
from dealradar.fetch import Fetcher, _wildcard_allowed
from dealradar.nuxt import encode, revive
from dealradar.sources import bol, lidl
from tests.helpers import grid_item, lidl_category_page


def test_nuxt_roundtrip_and_wrappers():
    data = {"a": [1, 2, {"b": "x"}], "n": None, "t": True}
    assert revive(encode(data)) == data
    # Reactive wrapper and shared references, as Nuxt emits them
    payload = [["Reactive", 1], {"x": 2, "y": 2}, {"v": 3}, 7]
    assert revive(payload) == {"x": {"v": 7}, "y": {"v": 7}}


def test_lidl_parse_category_page():
    page = lidl_category_page([grid_item(), grid_item(erpNumber="2", fullTitle="Zonder korting",
                                                     price={"price": 9.99})])
    deals = lidl.parse_category_page(page)
    assert [d.product_id for d in deals] == ["100407011", "2"]
    d = deals[0]
    assert d.url == "https://www.lidl.nl/p/philips-airfryer-4-2-l-na229-00/p100407011"
    assert d.price == 49.99 and d.old_price == 83.99  # previous price wins over adviesprijs
    assert d.discount_pct == 40 and not d.old_price_is_recommended
    assert d.recommended_price == 94.99
    assert d.brand == "PHILIPS" and d.online and not d.in_store
    assert d.keyfacts == ["Tot 90% minder vet", "4,2 l mand"]
    assert d.end.year == 2030
    assert deals[1].old_price is None and deals[1].discount_pct is None


def test_lidl_recommended_price_only_is_flagged():
    item = grid_item(price={"price": 10.0, "recommendedPrice": 20.0})
    d = lidl.parse_grid_item(item)
    assert d.old_price == 20.0 and d.old_price_is_recommended and d.discount_pct == 50


def test_lidl_discover_categories():
    assert lidl.discover_categories(lidl_category_page([])) == ["/h/keukenapparatuur/h10067522"]


@pytest.mark.parametrize(
    "url,allowed",
    [
        ("https://www.lidl.nl/h/keukenapparatuur/h10067522", True),
        ("https://www.lidl.nl/h/keukenapparatuur/h10067522?offset=48", False),
        ("https://www.lidl.nl/q/search?q=airfryer", False),
        ("https://nl.pepper.com/aanbiedingen?sortBy=new", False),
    ],
)
def test_robots_wildcards(url, allowed):
    parser = urllib.robotparser.RobotFileParser()
    parser.parse(["User-agent: *", "Disallow: *search?q=*", "Disallow: *?offset=*", "Disallow: /*?sortBy=*"])
    assert _wildcard_allowed(parser, url) is allowed


def test_fetcher_refuses_disallowed(monkeypatch):
    f = Fetcher(HttpConfig(min_interval={"default": 0}))
    parser = urllib.robotparser.RobotFileParser()
    parser.parse(["User-agent: *", "Disallow: /search"])
    f._robots["https://nl.pepper.com"] = parser
    assert not f.allowed("https://nl.pepper.com/search?q=x")
    assert f.allowed("https://nl.pepper.com/rss/nieuw")


def test_bol_tracking_url():
    url = bol.tracking_url("1234", "https://www.bol.com/nl/nl/p/x/9200000/", name="gids", subid="home")
    q = parse_qs(urlsplit(url).query)
    assert url.startswith("https://partner.bol.com/click/click?")
    assert q == {"p": ["1"], "t": ["url"], "s": ["1234"], "url": ["https://www.bol.com/nl/nl/p/x/9200000/"],
                 "f": ["txl"], "name": ["gids"], "subid": ["home"]}
    with pytest.raises(ValueError):
        bol.tracking_url("", "https://www.bol.com/")


def test_bol_feed_to_deals(tmp_path):
    path = tmp_path / "product-feed_sda-v2.csv.gz"
    with gzip.open(path, "wt", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="|")
        w.writerow(["EAN", "title", "url", "imageUrl", "OfferNL.sellingPrice", "OfferNL.listPrice"])
        w.writerow(["8710103000001", "Airfryer XL", "https://www.bol.com/p/1/", "https://img/1.jpg", "60", "100"])
        w.writerow(["8710103000002", "Waterkoker", "https://www.bol.com/p/2/", "", "20", "21"])
    assert bol.feed_header(path)[0] == "EAN"
    deals = list(bol.deals_from_feed(bol.read_feed(path), min_discount_pct=20))
    assert len(deals) == 1
    assert deals[0].discount_pct == 40 and deals[0].old_price == 100 and deals[0].ean == ["8710103000001"]


def test_bol_api_to_deal():
    product = {"ean": "0842776106209", "bolProductId": 9200000099487092, "title": "Led-strip",
               "url": "https://www.bol.com/nl/nl/p/led/9200000099487092/",
               "image": {"url": "https://img"}, "offer": {"price": 6.99, "strikethroughPrice": 9.45},
               "gpc": [{"name": "Verlichting"}, {"name": "Led-strip"}]}
    d = bol.MarketingApi.to_deal(product)
    assert d.product_id == "9200000099487092" and d.discount_pct == 26
    assert d.category_path == "Verlichting/Led-strip"
