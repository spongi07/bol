"""Builders for small, synthetic pages that mimic the structure of Lidl and Pepper."""

from __future__ import annotations

import html
import json

from dealradar.nuxt import encode


def grid_item(**over):
    item = {
        "erpNumber": "100407011",
        "productId": 100407011,
        "fullTitle": "PHILIPS Airfryer 4,2 L NA229/00",
        "canonicalUrl": "/p/philips-airfryer-4-2-l-na229-00/p100407011",
        "brand": {"name": "PHILIPS"},
        "category": "Assortiment/Keuken & Huishouden/Keukenapparatuur/Friteuses",
        "image": "https://www.lidl.nl/assets/a.jpg",
        "imageList": ["https://www.lidl.nl/assets/a.jpg", "https://www.lidl.nl/assets/b.jpg"],
        "price": {
            "price": 49.99,
            "oldPrice": 83.99,
            "recommendedPrice": 94.99,
            "discount": {"deletedPrice": 94.99, "fromRecommendedPrice": True},
            "startDate": "2026-11-25T23:00Z",
            "endDate": "2030-11-30T22:59:59Z",
        },
        "stockAvailability": {"onlineAvailable": True},
        "online": True,
        "store": False,
        "keyfacts": {"description": "<ul><li>Tot 90% minder vet</li><li>4,2 l mand</li></ul>"},
    }
    item.update(over)
    return item


def lidl_category_page(items) -> str:
    data = {
        "data": {},
        "pinia": {"useProductStore": {"products": {"0": [{"gridBox": {"gridBoxData": i}} for i in items]}}},
    }
    payload = json.dumps(encode(data))
    links = '<a href="/h/keukenapparatuur/h10067522">Keuken</a><a href="/p/x/p1">x</a>'
    return f'<html><body>{links}<script type="application/json" id="__NUXT_DATA__">{payload}</script></body></html>'


RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:pepper="http://www.pepper.com/rss" xmlns:media="http://search.yahoo.com/mrss/">
<channel><title>Pepper</title>
<item>
  <title>Philips Airfryer NA229/00 4,2L voor €49,99 @ Lidl</title>
  <link>https://nl.pepper.com/aanbiedingen/philips-airfryer-na22900-at-lidl-430500</link>
  <pubDate>Tue, 01 Dec 2026 00:02:16 +0100</pubDate>
  <pepper:merchant name="Lidl" price="€49,99"/>
</item>
<item>
  <title>Dyson V8 Cyclone draadloze stofzuiger</title>
  <link>https://nl.pepper.com/aanbiedingen/dyson-v8-cyclone-draadloze-stofzuiger-430409</link>
  <pubDate>Mon, 30 Nov 2026 22:44:18 +0100</pubDate>
  <pepper:merchant name="MediaMarkt" price="€1.439,10"/>
</item>
</channel></rss>"""


def thread_card(**over) -> str:
    thread = {
        "threadId": "428895",
        "titleSlug": "parkside-accu-klopboormachine",
        "title": "Parkside Performance accu klopboormachine 20V 64Nm incl koffer",
        "price": 59.99,
        "merchant": {"merchantName": "Lidl"},
        "linkHost": "lidl.nl",
        "isExpired": False,
        "publishedAt": 1795000000,
        "type": "Deal",
    }
    thread.update(over)
    props = html.escape(json.dumps({"name": "ThreadMainListItemNormalizer", "props": {"thread": thread}}), quote=False)
    return f"<div class=\"js-vue3\" data-vue3='{props}'></div>"
