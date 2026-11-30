"""Static affiliate site: your own guides (content/*.md) with live product boxes.

bol only approves sites with real content of your own (reviews, comparisons,
buying guides); a page with only links or a product feed is rejected. So the
generator builds pages from the guides you write and keeps the product boxes in
them up to date. An automatic "current deals" block is added to the homepage.

Guide format (content/<slug>.md)::

    ---
    title: Beste airfryers onder €60
    description: Welke airfryer koop je als je weinig wilt uitgeven?
    ---
    Your own text. ## Headings, - lists, **bold** and [links](https://...) work.

    [[product lidl:100407011]]
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from html import escape
from pathlib import Path
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

from dealradar.config import Config
from dealradar.models import Deal
from dealradar.pepper.draft import euro
from dealradar.sources.bol import tracking_url
from dealradar.store import Store

AMS = ZoneInfo("Europe/Amsterdam")
SHORTCODE = re.compile(r"\[\[product\s+([a-z]+:[A-Za-z0-9_-]+)\]\]")
DISCLOSURE = (
    "Deze site bevat affiliatelinks. Koop je iets via zo'n link, dan krijgen wij een kleine "
    "commissie van de winkel. Jij betaalt niets extra."
)


@dataclass
class Guide:
    slug: str
    title: str
    description: str
    body: str
    product_keys: list[str] = field(default_factory=list)


def parse_guide(path: Path) -> Guide:
    text = path.read_text(encoding="utf-8")
    meta: dict[str, str] = {}
    if text.startswith("---"):
        _, header, text = text.split("---", 2)
        for line in header.strip().splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip().lower()] = v.strip()
    body = text.strip()
    return Guide(
        slug=path.stem,
        title=meta.get("title", path.stem.replace("-", " ").capitalize()),
        description=meta.get("description", ""),
        body=body,
        product_keys=SHORTCODE.findall(body),
    )


def _inline(text: str) -> str:
    text = escape(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        r'<a href="\2" rel="noopener">\1</a>',
        text,
    )
    return text


def markdown(body: str, product_html) -> str:
    """Very small Markdown subset: headings, paragraphs, lists, bold, links, product shortcodes."""
    out: list[str] = []
    para: list[str] = []
    items: list[str] = []

    def flush() -> None:
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()
        if items:
            out.append("<ul>" + "".join(f"<li>{_inline(i)}</li>" for i in items) + "</ul>")
            items.clear()

    for line in body.splitlines():
        s = line.strip()
        m = SHORTCODE.fullmatch(s)
        if m:
            flush()
            out.append(product_html(m.group(1)))
        elif not s:
            flush()
        elif s.startswith("### "):
            flush()
            out.append(f"<h3>{_inline(s[4:])}</h3>")
        elif s.startswith("## "):
            flush()
            out.append(f"<h2>{_inline(s[3:])}</h2>")
        elif s.startswith(("- ", "* ")):
            if para:
                flush()
            items.append(s[2:])
        else:
            if items:
                flush()
            para.append(s)
    flush()
    return "\n".join(out)


def affiliate_link(deal: Deal, cfg: Config, name: str | None = None) -> str | None:
    if deal.source == "bol":
        if not cfg.bol.site_id:
            return None
        return tracking_url(cfg.bol.site_id, deal.url, name=name, subid=name)
    if deal.source == "lidl":
        template = cfg.site.lidl_deeplink_template
        if not template:
            return deal.url
        parts = urlsplit(deal.url)
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        return template.format(url=quote(deal.url, safe=""), path=quote(path, safe=""), subid=name or "")
    return deal.url


CSS = """
:root{--bg:#fafafa;--card:#fff;--text:#1b1f24;--muted:#5b6470;--line:#e3e6ea;--accent:#0b63ce;--btn:#0b63ce;--btntext:#fff}
@media (prefers-color-scheme:dark){:root{--bg:#121417;--card:#1b1f24;--text:#e9ecef;--muted:#a3acb6;--line:#2c3138;
--accent:#74b3ff;--btn:#3d8bfd;--btntext:#0b1220}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:17px/1.65 Georgia,serif}
header,main,footer{max-width:760px;margin:0 auto;padding:0 16px}header{padding-top:24px}
header a{color:var(--text);text-decoration:none;font:700 20px system-ui,sans-serif}
h1,h2,h3{font-family:system-ui,sans-serif;line-height:1.25}a{color:var(--accent)}
.disclosure{font:13px system-ui,sans-serif;color:var(--muted);border-left:3px solid var(--line);padding-left:10px}
.product{display:flex;gap:16px;align-items:center;background:var(--card);border:1px solid var(--line);
border-radius:12px;padding:14px;margin:20px 0;font-family:system-ui,sans-serif}
.product img{width:110px;height:110px;object-fit:contain;background:#fff;border-radius:8px;flex:none}
.product h3{margin:0 0 4px;font-size:16px}.product .price{font-weight:700;font-size:18px}
.product .was{color:var(--muted);font-size:14px;margin-left:6px}.product small{color:var(--muted);display:block}
.button{display:inline-block;margin-top:8px;background:var(--btn);color:var(--btntext);padding:8px 14px;
border-radius:8px;text-decoration:none;font-weight:600}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px}
.grid .product{flex-direction:column;align-items:flex-start;margin:0}
footer{color:var(--muted);font:13px system-ui,sans-serif;padding:32px 16px}
@media (max-width:560px){.product{flex-direction:column;align-items:flex-start}}
"""


def _page(title: str, body: str, cfg: Config, description: str = "") -> str:
    return f"""<!doctype html><html lang="nl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(title)}</title>
<meta name="description" content="{escape(description, quote=True)}"><style>{CSS}</style></head><body>
<header><a href="index.html">{escape(cfg.site.title)}</a></header>
<main><p class="disclosure">{DISCLOSURE}</p>{body}</main>
<footer>{DISCLOSURE} Prijzen kunnen veranderen; de winkel is leidend.</footer></body></html>"""


def product_box(deal: Deal | None, cfg: Config, checked: str, name: str | None = None) -> str:
    if deal is None:
        return ""
    link = affiliate_link(deal, cfg, name)
    if not link:
        return ""
    img = f'<img src="{escape(deal.images[0])}" alt="" loading="lazy">' if deal.images else ""
    shop = "bol" if deal.source == "bol" else deal.merchant
    if deal.end and deal.end < datetime.now(AMS):
        # The promotion is over; the stored price is no longer true.
        price_html = f"<small>Deze actie is afgelopen. Bekijk de actuele prijs bij {escape(shop)}.</small>"
    else:
        was = ""
        if deal.old_price:
            label = "adviesprijs" if deal.old_price_is_recommended else "was"
            was = f'<span class="was">{label} €{euro(deal.old_price)}</span>'
        price_html = (
            f'<div class="price">€{euro(deal.price)}{was}</div><small>Prijs gecontroleerd op {checked}</small>'
        )
    return f"""<div class="product">{img}<div><h3>{escape(deal.title)}</h3>
{price_html}
<a class="button" href="{escape(link)}" rel="sponsored nofollow noopener" target="_blank">Bekijk op {escape(shop)}</a>
</div></div>"""


def build(cfg: Config, store: Store, top_deals: int = 12) -> Path:
    out = Path(cfg.site.output_dir)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    checked = datetime.now(AMS).strftime("%d-%m-%Y %H:%M")
    guides = [parse_guide(p) for p in sorted(Path(cfg.site.content_dir).glob("*.md"))]

    for g in guides:
        body = f"<h1>{escape(g.title)}</h1>" + markdown(
            g.body, lambda key, slug=g.slug: product_box(store.get_deal(key), cfg, checked, slug)
        )
        (out / f"{g.slug}.html").write_text(_page(g.title, body, cfg, g.description), encoding="utf-8")

    now = datetime.now(AMS)
    live = [
        d
        for d in store.deals()
        if d.discount_pct and not d.old_price_is_recommended and (d.end is None or d.end > now)
    ]
    live.sort(key=lambda d: d.discount_pct or 0, reverse=True)
    boxes = [product_box(d, cfg, checked, "home") for d in live]
    boxes = [b for b in boxes if b][:top_deals]
    guide_list = "".join(
        f'<li><a href="{g.slug}.html">{escape(g.title)}</a>'
        + (f" · {escape(g.description)}" if g.description else "")
        + "</li>"
        for g in guides
    )
    home = f"<h1>{escape(cfg.site.title)}</h1>"
    if guide_list:
        home += f"<h2>Koopgidsen</h2><ul>{guide_list}</ul>"
    if boxes:
        home += f'<h2>Actuele prijsdalingen</h2><div class="grid">{"".join(boxes)}</div>'
    (out / "index.html").write_text(_page(cfg.site.title, home, cfg), encoding="utf-8")
    return out
