"""Build a local index of Pepper deals, used to spot duplicates.

Pepper's robots.txt forbids ``/search`` for crawlers, so instead of searching
we keep our own index from pages that crawlers may read:

* RSS feeds (``/rss/nieuw``, ``/rss/heet``): the newest ~30 deals each, with
  merchant and price. Run the sync regularly (every 15-30 min) so no new deal
  is missed.
* Group pages (``/groep/<slug>``): ~30 popular deals per group, including
  older ones, with merchant, price and an "expired" flag.
* Merchant pages (``/kortingscode/<shop>``): a handful of recent deals per shop.
"""

from __future__ import annotations

import html as htmllib
import json
import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from bs4 import BeautifulSoup

from dealradar.config import PepperConfig
from dealradar.fetch import Fetcher, RobotsDisallowed
from dealradar.models import PepperThread
from dealradar.store import Store

log = logging.getLogger(__name__)

PEPPER_NS = "{http://www.pepper.com/rss}"
THREAD_ID_RE = re.compile(r"-(\d+)/?(?:[?#].*)?$")
MERCHANT_NAMES = {"lidl.nl": "Lidl", "bol.com": "Bol"}


def parse_price(text: str | None) -> float | None:
    """'€1.439,10' -> 1439.10, '€359' -> 359.0, 'GRATIS' -> 0.0."""
    if not text:
        return None
    t = text.strip().lower()
    if t in {"gratis", "free"}:
        return 0.0
    t = re.sub(r"[^\d,.]", "", t)
    if not t:
        return None
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def thread_id_from_url(url: str) -> str | None:
    m = THREAD_ID_RE.search(url)
    return m.group(1) if m else None


def parse_rss(xml_text: str) -> list[PepperThread]:
    root = ET.fromstring(xml_text)
    channel = root.find("channel")
    if channel is None:
        return []
    out: list[PepperThread] = []
    for item in channel.findall("item"):
        link = (item.findtext("link") or "").strip()
        tid = thread_id_from_url(link)
        if not tid:
            continue
        merchant_el = item.find(f"{PEPPER_NS}merchant")
        merchant = merchant_el.get("name") if merchant_el is not None else None
        price = parse_price(merchant_el.get("price")) if merchant_el is not None else None
        published = None
        if item.findtext("pubDate"):
            try:
                published = parsedate_to_datetime(item.findtext("pubDate"))
            except (TypeError, ValueError):
                published = None
        out.append(
            PepperThread(
                thread_id=tid,
                title=_clean_title(item.findtext("title") or ""),
                url=link,
                merchant=merchant,
                price=price,
                published_at=published,
                origin="rss",
            )
        )
    return out


def parse_thread_list(page_html: str, base_url: str = "https://nl.pepper.com") -> list[PepperThread]:
    """Parse the deal cards on group/listing pages (embedded as ``data-vue3`` JSON)."""
    out: list[PepperThread] = []
    for raw in re.findall(r"data-vue3='([^']+)'", page_html):
        try:
            data = json.loads(htmllib.unescape(raw))
        except json.JSONDecodeError:
            continue
        thread = (data.get("props") or {}).get("thread")
        if not isinstance(thread, dict) or not thread.get("threadId"):
            continue
        kind = (thread.get("type") or "Deal").lower()
        prefix = "kortingscode" if kind == "voucher" else "aanbiedingen"
        slug = thread.get("titleSlug") or "deal"
        published = thread.get("publishedAt")
        out.append(
            PepperThread(
                thread_id=str(thread["threadId"]),
                title=_clean_title(thread.get("title") or ""),
                url=f"{base_url}/{prefix}/{slug}-{thread['threadId']}",
                merchant=(thread.get("merchant") or {}).get("merchantName"),
                price=float(thread["price"]) if isinstance(thread.get("price"), (int, float)) else None,
                published_at=datetime.fromtimestamp(published, tz=timezone.utc) if published else None,
                expired=bool(thread.get("isExpired")),
                link_host=thread.get("linkHost"),
                origin="group",
            )
        )
    return out


def parse_merchant_page(page_html: str, merchant: str | None) -> list[PepperThread]:
    """Merchant pages only link to deals; the slug is used as the title."""
    soup = BeautifulSoup(page_html, "html.parser")
    out: dict[str, PepperThread] = {}
    for a in soup.find_all("a", href=True):
        m = re.search(r"(https://nl\.pepper\.com)?/aanbiedingen/([a-z0-9-]+)-(\d+)", a["href"])
        if not m:
            continue
        tid = m.group(3)
        if tid in out:
            continue
        out[tid] = PepperThread(
            thread_id=tid,
            title=m.group(2).replace("-", " "),
            url=f"https://nl.pepper.com/aanbiedingen/{m.group(2)}-{tid}",
            merchant=merchant,
            origin="merchant",
        )
    return list(out.values())


def _clean_title(title: str) -> str:
    return " ".join(htmllib.unescape(title).split())


def sync(fetcher: Fetcher, store: Store, cfg: PepperConfig, include_groups: bool = True) -> int:
    """Fetch the configured feeds/pages and store the threads. Returns how many were seen."""
    seen = 0
    base = cfg.base_url.rstrip("/")

    def _run(url: str, parse) -> None:
        nonlocal seen
        try:
            threads = parse(fetcher.get_text(url))
        except RobotsDisallowed:
            log.warning("robots.txt staat %s niet toe, overgeslagen", url)
            return
        except Exception as exc:
            log.warning("Pepper %s mislukt: %s", url, exc)
            return
        store.upsert_threads(threads)
        seen += len(threads)
        log.info("Pepper %s: %d deals", url, len(threads))

    for feed in cfg.rss_feeds:
        _run(base + feed, parse_rss)
    if include_groups:
        for group in cfg.groups:
            for page in range(1, cfg.group_pages + 1):
                url = f"{base}/groep/{group}" + (f"?page={page}" if page > 1 else "")
                _run(url, lambda h: parse_thread_list(h, base))
        for merchant in cfg.merchants:
            name = MERCHANT_NAMES.get(merchant, merchant)
            _run(f"{base}/kortingscode/{merchant}", lambda h, n=name: parse_merchant_page(h, n))
    return seen
