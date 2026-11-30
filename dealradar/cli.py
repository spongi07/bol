"""Command line interface: ``dealradar <command>`` (or ``python -m dealradar``)."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

from dealradar import config as config_mod
from dealradar.fetch import Fetcher
from dealradar.models import Deal
from dealradar.pepper import feeds
from dealradar.pepper.draft import make_draft
from dealradar.pepper.match import Weights, find_duplicates
from dealradar.render import review, site
from dealradar.sources import bol, lidl
from dealradar.store import Store

log = logging.getLogger("dealradar")


def _setup(args: argparse.Namespace):
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    cfg = config_mod.load(args.config)
    return cfg, Store(cfg.db_path)


# -- commands -------------------------------------------------------------------

def cmd_scan(args, cfg, store) -> int:
    fetcher = Fetcher(cfg.http)
    total: list[Deal] = []
    if args.source in ("lidl", "all") and cfg.lidl.enabled:
        total += lidl.scan(fetcher, cfg.lidl.categories, cfg.lidl.max_categories)
    if args.source in ("bol", "all"):
        if cfg.bol.ftp_user and cfg.bol.ftp_password:
            for group in cfg.bol.feed_groups:
                path = bol.download_feed(cfg.bol, group, Path(cfg.data_dir) / "feeds")
                total += list(bol.deals_from_feed(bol.read_feed(path), cfg.filters.min_discount_pct))
        elif args.source == "bol":
            log.error("Geen bol-productfeedgegevens (BOL_FTP_USER/BOL_FTP_PASSWORD). Zie README.")
            return 1
        else:
            log.info("bol overgeslagen: nog geen productfeedgegevens ingesteld.")
    new, updated = store.upsert_deals(total)
    print(f"{len(total)} producten gelezen: {new} nieuw, {updated} bijgewerkt.")
    return 0


def cmd_pepper_sync(args, cfg, store) -> int:
    seen = feeds.sync(Fetcher(cfg.http), store, cfg.pepper, include_groups=not args.rss_only)
    print(f"Pepper: {seen} deals gelezen, index bevat er nu {store.thread_count()}.")
    return 0


def _candidates(cfg, store, min_discount: float, include_done: bool) -> list[Deal]:
    now = datetime.now(timezone.utc)
    out = []
    for d in store.deals():
        if not include_done and store.status(d.key) in ("posted", "skipped"):
            continue
        if (d.discount_pct or 0) < min_discount or d.price < cfg.filters.min_price:
            continue
        if cfg.filters.skip_recommended_price_only and d.old_price_is_recommended:
            continue
        if d.end and d.end < now:
            continue
        out.append(d)
    # Real price drops first; discounts against a recommended retail price last.
    out.sort(key=lambda d: (not d.old_price_is_recommended, d.discount_pct or 0), reverse=True)
    return out


def _weights(store, threads) -> Weights:
    """Word weights from everything we know, so house brands (Parkside, Silvercrest) count little."""
    return Weights([t.title for t in threads] + [f"{d.brand or ''} {d.title}" for d in store.deals()])


def cmd_drafts(args, cfg, store) -> int:
    min_discount = args.min_discount if args.min_discount is not None else cfg.filters.min_discount_pct
    deals = _candidates(cfg, store, min_discount, args.all)[: args.limit]
    threads = list(store.threads())
    weights = _weights(store, threads)
    items = [
        review.ReviewItem(
            deal=d,
            draft=make_draft(d),
            matches=find_duplicates(
                d, threads, cfg.pepper.duplicate_threshold, cfg.pepper.lookback_days, weights=weights
            ),
        )
        for d in deals
    ]
    out = Path(args.out or Path(cfg.out_dir) / "review.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(review.render(items, index_size=len(threads)), encoding="utf-8")
    dupes = sum(1 for i in items if i.duplicate)
    maybe = sum(1 for i in items if i.matches and not i.duplicate)
    print(f"{len(items)} concepten: {dupes} waarschijnlijk al op Pepper, {maybe} om te controleren -> {out}")
    if not threads:
        print("Let op: de Pepper-index is leeg. Draai eerst `dealradar pepper-sync`.")
    return 0


def cmd_check(args, cfg, store) -> int:
    deal = None
    for d in store.deals():
        if args.query in (d.url, d.key, d.product_id):
            deal = d
            break
    if deal is None:
        deal = Deal(source=args.merchant.lower(), product_id="?", title=args.query, url="", price=args.price or 0)
    threads = list(store.threads())
    matches = find_duplicates(deal, threads, args.threshold or cfg.pepper.duplicate_threshold,
                              cfg.pepper.lookback_days, weights=_weights(store, threads))
    print(f"Gezocht: {deal.title} ({len(threads)} deals in de index)")
    if not matches:
        print("Niet gevonden op Pepper.")
        return 0
    for m in matches:
        label = "DUBBEL" if m.strong else "lijkt op"
        print(f"- {label} {m.score:.0%}  {m.thread.title}\n        {m.thread.url}\n        {'; '.join(m.reasons)}")
    return 2  # non-zero so scripts can detect a probable duplicate


def cmd_mark(args, cfg, store) -> int:
    if store.get_deal(args.key) is None:
        print(f"Onbekende deal: {args.key}")
        return 1
    store.set_status(args.key, args.status, args.url, args.note)
    print(f"{args.key} gemarkeerd als {args.status}.")
    return 0


def cmd_site(args, cfg, store) -> int:
    out = site.build(cfg, store)
    print(f"Site gebouwd in {out}/")
    return 0


def cmd_run(args, cfg, store) -> int:
    args.source = "all"
    cmd_scan(args, cfg, store)
    args.rss_only = False
    cmd_pepper_sync(args, cfg, store)
    args.min_discount, args.limit, args.all, args.out = None, 200, False, None
    cmd_drafts(args, cfg, store)
    if Path(cfg.site.content_dir).exists():
        cmd_site(args, cfg, store)
    return 0


def cmd_bol_link(args, cfg, store) -> int:
    print(bol.tracking_url(args.site_id or cfg.bol.site_id, args.url, name=args.name, subid=args.subid))
    return 0


def cmd_bol_feed(args, cfg, store) -> int:
    header = bol.feed_header(args.path)
    print(f"{len(header)} kolommen:\n" + "\n".join(f"  {h}" for h in header))
    return 0


# -- parser ---------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dealradar", description="Deals vinden, Pepper-dubbels voorkomen, site bouwen.")
    p.add_argument("-c", "--config", help="pad naar config.toml (standaard ./config.toml)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("scan", help="producten en prijzen ophalen")
    s.add_argument("--source", choices=["lidl", "bol", "all"], default="all")
    s.set_defaults(func=cmd_scan)

    s = sub.add_parser("pepper-sync", help="Pepper-index bijwerken (RSS, groeps- en winkelpagina's)")
    s.add_argument("--rss-only", action="store_true", help="alleen RSS (snel, voor elke 15-30 min)")
    s.set_defaults(func=cmd_pepper_sync)

    s = sub.add_parser("drafts", help="reviewpagina met Pepper-concepten maken")
    s.add_argument("--min-discount", type=float)
    s.add_argument("--limit", type=int, default=200)
    s.add_argument("--all", action="store_true", help="ook al geplaatste/overgeslagen deals tonen")
    s.add_argument("--out")
    s.set_defaults(func=cmd_drafts)

    s = sub.add_parser("check", help="staat dit product al op Pepper?")
    s.add_argument("query", help="producttitel, productlink of deal-sleutel (lidl:123)")
    s.add_argument("--merchant", default="Lidl")
    s.add_argument("--price", type=float)
    s.add_argument("--threshold", type=float)
    s.set_defaults(func=cmd_check)

    s = sub.add_parser("mark", help="deal markeren als geplaatst of overgeslagen")
    s.add_argument("key", help="bijv. lidl:100407011")
    s.add_argument("status", choices=["posted", "skipped"])
    s.add_argument("--url", help="link naar je Pepper-post")
    s.add_argument("--note")
    s.set_defaults(func=cmd_mark)

    s = sub.add_parser("site", help="statische affiliate-site bouwen")
    s.set_defaults(func=cmd_site)

    s = sub.add_parser("run", help="alles: scan, pepper-sync, drafts, site")
    s.set_defaults(func=cmd_run)

    s = sub.add_parser("bol-link", help="bol-affiliatelink maken")
    s.add_argument("url")
    s.add_argument("--site-id")
    s.add_argument("--name")
    s.add_argument("--subid")
    s.set_defaults(func=cmd_bol_link)

    s = sub.add_parser("bol-feed", help="kolommen van een gedownloade bol-productfeed tonen")
    s.add_argument("path")
    s.set_defaults(func=cmd_bol_feed)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg, store = _setup(args)
    try:
        return args.func(args, cfg, store)
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())
