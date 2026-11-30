"""Lidl.nl: read products and prices from category pages.

Lidl renders its pages with Nuxt; every category page (``/h/<slug>/h<id>``)
embeds the first 48 products, including price, previous price, recommended
retail price and the promotion window, in ``__NUXT_DATA__``. robots.txt
forbids ``?offset=`` (pagination) and ``search?q=``, so only the first page of
each category is read.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from html import unescape
from typing import Any, Iterable

from bs4 import BeautifulSoup

from dealradar.fetch import Fetcher, RobotsDisallowed
from dealradar.models import Deal
from dealradar.nuxt import extract_from_html

log = logging.getLogger(__name__)

BASE = "https://www.lidl.nl"
CATEGORY_RE = re.compile(r"^/h/[a-z0-9-]+/h\d+$")


def discover_categories(html: str) -> list[str]:
    """Return the /h/ category paths linked from a Lidl page (usually the homepage)."""
    soup = BeautifulSoup(html, "html.parser")
    seen: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].split("?")[0].split("#")[0]
        if href.startswith(BASE):
            href = href[len(BASE) :]
        if CATEGORY_RE.match(href) and href not in seen:
            seen.append(href)
    return seen


def _ts(value: Any) -> datetime | None:
    if value in (None, "", 0):
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    text = str(value).replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _keyfacts(raw: Any) -> list[str]:
    if not isinstance(raw, dict):
        return []
    desc = raw.get("description") or ""
    soup = BeautifulSoup(unescape(desc), "html.parser")
    facts = [" ".join(li.get_text(" ", strip=True).split()) for li in soup.find_all("li")]
    return [f for f in facts if f][:8]


def parse_grid_item(g: dict[str, Any]) -> Deal | None:
    price_info = g.get("price") or {}
    price = price_info.get("price")
    if not isinstance(price, (int, float)) or not g.get("canonicalUrl"):
        return None
    old = price_info.get("oldPrice")
    recommended = price_info.get("recommendedPrice")
    discount = price_info.get("discount") or {}
    reference = old if isinstance(old, (int, float)) and old > price else None
    old_is_recommended = False
    if reference is None and isinstance(recommended, (int, float)) and recommended > price:
        reference = recommended
        old_is_recommended = True
    pct = discount.get("percentageDiscount")
    if reference and not pct:
        pct = round((1 - price / reference) * 100)
    images = g.get("imageList") or ([g["image"]] if g.get("image") else [])
    stock = g.get("stockAvailability") or {}
    brand = (g.get("brand") or {}).get("name")
    url = g["canonicalUrl"]
    if url.startswith("/"):
        url = BASE + url
    return Deal(
        source="lidl",
        product_id=str(g.get("erpNumber") or g.get("productId")),
        title=" ".join(str(g.get("fullTitle") or g.get("title") or "").split()),
        url=url,
        price=float(price),
        old_price=float(reference) if reference else None,
        recommended_price=float(recommended) if isinstance(recommended, (int, float)) else None,
        discount_pct=float(pct) if pct else None,
        brand=brand,
        category_path=str(g.get("category") or ""),
        images=[str(i) for i in images if i][:8],
        start=_ts(price_info.get("startDate")),
        end=_ts(price_info.get("endDate")),
        online=bool(stock.get("onlineAvailable", g.get("online"))),
        in_store=g.get("store") is True,
        keyfacts=_keyfacts(g.get("keyfacts")),
        old_price_is_recommended=old_is_recommended,
    )


def parse_category_page(html: str) -> list[Deal]:
    data = extract_from_html(html)
    if not data:
        return []
    products = (((data.get("pinia") or {}).get("useProductStore") or {}).get("products")) or {}
    groups: Iterable[Any] = products.values() if isinstance(products, dict) else products
    deals: list[Deal] = []
    seen: set[str] = set()
    for group in groups:
        if not isinstance(group, list):
            continue
        for item in group:
            if not isinstance(item, dict):
                continue
            grid = (item.get("gridBox") or {}).get("gridBoxData")
            if not isinstance(grid, dict):
                continue
            deal = parse_grid_item(grid)
            if deal and deal.product_id not in seen:
                seen.add(deal.product_id)
                deals.append(deal)
    return deals


def scan(fetcher: Fetcher, categories: list[str] | None = None, max_categories: int = 40) -> list[Deal]:
    if not categories:
        categories = discover_categories(fetcher.get_text(BASE + "/"))
        log.info("Lidl: %d categorieën gevonden", len(categories))
    deals: dict[str, Deal] = {}
    for path in categories[:max_categories]:
        url = path if path.startswith("http") else BASE + path
        try:
            page = parse_category_page(fetcher.get_text(url))
        except RobotsDisallowed:
            log.warning("robots.txt staat %s niet toe, overgeslagen", url)
            continue
        except Exception as exc:  # keep scanning the other categories
            log.warning("Lidl %s mislukt: %s", url, exc)
            continue
        log.info("Lidl %s: %d producten", path, len(page))
        for d in page:
            deals.setdefault(d.product_id, d)
    return list(deals.values())
