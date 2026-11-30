"""bol: affiliate tracking links, the product feed and the Marketing Catalog API.

Everything here needs an approved bol affiliate account:

* ``BOL_SITE_ID``                       -> tracking links
* ``BOL_FTP_USER`` / ``BOL_FTP_PASSWORD`` -> product feed (FTPS, every 2 hours)
* ``BOL_CLIENT_ID`` / ``BOL_CLIENT_SECRET`` -> Marketing Catalog API v1

Use the data only on channels registered in your affiliate account (your own
site), as the bol terms require.
"""

from __future__ import annotations

import csv
import gzip
import logging
import time
from ftplib import FTP_TLS
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlencode

import requests

from dealradar.config import BolConfig
from dealradar.models import Deal

log = logging.getLogger(__name__)

TRACKING_BASE = "https://partner.bol.com/click/click"
TOKEN_URL = "https://login.bol.com/token?grant_type=client_credentials"
API_BASE = "https://api.bol.com/marketing/catalog/v1"


def tracking_url(site_id: str, product_url: str, *, name: str | None = None,
                 subid: str | None = None, link_type: str = "txl") -> str:
    """Affiliate link in the format from bol's 'tracking URL' manual.

    ``link_type`` is the ``f`` parameter: ``txl`` (text link), ``pf`` (product
    feed) or ``api`` (Marketing API).
    """
    if not site_id:
        raise ValueError("BOL_SITE_ID ontbreekt: vraag eerst een bol affiliate-account aan.")
    params = {"p": "1", "t": "url", "s": site_id, "url": product_url, "f": link_type}
    if name:
        params["name"] = name
    if subid:
        params["subid"] = subid
    return f"{TRACKING_BASE}?{urlencode(params)}"


# -- product feed --------------------------------------------------------------

# Column names differ per feed version; the first one present is used.
# Run `dealradar bol-feed --inspect` to see the real header and adjust.
COLUMN_CANDIDATES: dict[str, list[str]] = {
    "id": ["bolProductId", "productId", "id", "EAN", "ean"],
    "ean": ["EAN", "ean", "gtin"],
    "title": ["title", "Title", "productTitle", "name"],
    "url": ["url", "productPageUrlNL", "productUrl", "OfferNL.url", "link"],
    "image": ["imageUrl", "image", "mediumImageUrl", "largeImageUrl"],
    "price": ["OfferNL.sellingPrice", "OfferNL.price", "sellingPrice", "price"],
    "list_price": ["OfferNL.listPrice", "listPrice", "strikethroughPrice"],
    "brand": ["brand", "Brand"],
    "category": ["category", "categories", "productGroup"],
}


def _pick(row: dict[str, str], field: str) -> str:
    for name in COLUMN_CANDIDATES[field]:
        if row.get(name):
            return row[name]
    return ""


def _num(text: str) -> float | None:
    if not text:
        return None
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return None


def download_feed(cfg: BolConfig, group: str, dest_dir: str | Path) -> Path:
    if not (cfg.ftp_user and cfg.ftp_password):
        raise ValueError("BOL_FTP_USER/BOL_FTP_PASSWORD ontbreken (productfeed-gebruiker in je account).")
    dest = Path(dest_dir) / f"product-feed_{group}-v2.csv.gz"
    dest.parent.mkdir(parents=True, exist_ok=True)
    ftp = FTP_TLS(cfg.ftp_host, timeout=120)
    try:
        ftp.login(cfg.ftp_user, cfg.ftp_password)
        ftp.prot_p()
        with dest.open("wb") as fh:
            ftp.retrbinary(f"RETR {dest.name}", fh.write)
    finally:
        try:
            ftp.quit()
        except Exception:
            ftp.close()
    return dest


def read_feed(path: str | Path) -> Iterator[dict[str, str]]:
    path = Path(path)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", newline="") as fh:
        yield from csv.DictReader(fh, delimiter="|")


def feed_header(path: str | Path) -> list[str]:
    path = Path(path)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", newline="") as fh:
        return next(csv.reader(fh, delimiter="|"))


def deals_from_feed(rows: Iterator[dict[str, str]], min_discount_pct: float = 0) -> Iterator[Deal]:
    for row in rows:
        price = _num(_pick(row, "price"))
        list_price = _num(_pick(row, "list_price"))
        url = _pick(row, "url")
        if price is None or not url:
            continue
        pct = round((1 - price / list_price) * 100) if list_price and list_price > price else None
        if min_discount_pct and (pct or 0) < min_discount_pct:
            continue
        image = _pick(row, "image")
        ean = _pick(row, "ean")
        yield Deal(
            source="bol",
            product_id=_pick(row, "id") or ean,
            title=_pick(row, "title"),
            url=url,
            price=price,
            old_price=list_price if pct else None,
            discount_pct=float(pct) if pct else None,
            brand=_pick(row, "brand") or None,
            category_path=_pick(row, "category"),
            images=[image] if image else [],
            ean=[ean] if ean else [],
        )


# -- Marketing Catalog API -----------------------------------------------------

class MarketingApi:
    """Minimal client for https://api.bol.com/marketing/catalog/v1."""

    def __init__(self, client_id: str, client_secret: str, session: requests.Session | None = None,
                 min_interval: float = 3.0):
        if not (client_id and client_secret):
            raise ValueError("BOL_CLIENT_ID/BOL_CLIENT_SECRET ontbreken (Open API-sectie in je account).")
        self.client_id = client_id
        self.client_secret = client_secret
        self.session = session or requests.Session()
        self._token: str | None = None
        self._token_expires = 0.0
        self._min_interval = min_interval  # bol allows max 1200 requests/hour
        self._last = 0.0

    def _auth(self) -> str:
        if self._token and time.time() < self._token_expires - 30:
            return self._token
        resp = self.session.post(
            TOKEN_URL,
            auth=(self.client_id, self.client_secret),
            headers={"Accept": "application/json", "Content-Length": "0"},
            timeout=30,
        )
        resp.raise_for_status()
        body = resp.json()
        self._token = body["access_token"]
        self._token_expires = time.time() + int(body.get("expires_in", 299))
        return self._token

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        wait = self._min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()
        resp = self.session.get(
            f"{API_BASE}{path}",
            params=params,
            headers={"Authorization": f"Bearer {self._auth()}", "Accept-Language": "nl",
                     "Accept": "application/json"},
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()

    def product(self, ean: str, country: str = "NL") -> dict[str, Any]:
        return self._get(f"/products/{ean}", {"country-code": country, "include-offer": "true",
                                              "include-image": "true"})

    def search(self, term: str, country: str = "NL", page_size: int = 20) -> list[dict[str, Any]]:
        body = self._get("/products/search", {"search-term": term, "country-code": country,
                                              "page-size": page_size, "include-offer": "true",
                                              "include-image": "true"})
        return body.get("results") or []

    @staticmethod
    def to_deal(product: dict[str, Any]) -> Deal | None:
        offer = product.get("offer") or {}
        price = offer.get("price")
        if price is None or not product.get("url"):
            return None
        strike = offer.get("strikethroughPrice")
        pct = round((1 - price / strike) * 100) if strike and strike > price else None
        image = (product.get("image") or {}).get("url")
        gpc = product.get("gpc") or []
        return Deal(
            source="bol",
            product_id=str(product.get("bolProductId") or product.get("ean")),
            title=product.get("title") or "",
            url=product["url"],
            price=float(price),
            old_price=float(strike) if pct else None,
            discount_pct=float(pct) if pct else None,
            category_path="/".join(g.get("name", "") for g in gpc),
            images=[image] if image else [],
            ean=[product["ean"]] if product.get("ean") else [],
        )
