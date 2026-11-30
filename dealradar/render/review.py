"""HTML review page: one card per deal, fields in the order of Pepper's form."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from dealradar.models import Deal
from dealradar.pepper.draft import PepperDraft, euro
from dealradar.pepper.match import Match

AMS = ZoneInfo("Europe/Amsterdam")


@dataclass
class ReviewItem:
    deal: Deal
    draft: PepperDraft
    matches: list[Match]

    @property
    def duplicate(self) -> bool:
        return any(m.strong for m in self.matches)


CSS = """
:root{--bg:#f6f7f9;--card:#fff;--text:#1b1f24;--muted:#5b6470;--line:#e3e6ea;--accent:#e8590c;
--ok:#2b8a3e;--okbg:#ebfbee;--warn:#b35c00;--warnbg:#fff4e6;--bad:#c92a2a;--badbg:#fff5f5;--field:#f1f3f5}
@media (prefers-color-scheme:dark){:root{--bg:#121417;--card:#1b1f24;--text:#e9ecef;--muted:#a3acb6;
--line:#2c3138;--accent:#ff8a3d;--ok:#69db7c;--okbg:#1d2b21;--warn:#ffc078;--warnbg:#2e2416;--bad:#ff8787;
--badbg:#2e1b1b;--field:#23282f}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);
font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
main{max-width:980px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:24px;margin:0 0 4px}h2{font-size:18px;margin:32px 0 12px}
.meta{color:var(--muted);margin:0 0 16px}
.toolbar{display:flex;gap:12px;flex-wrap:wrap;align-items:center;margin:12px 0 20px}
.toolbar input[type=search]{flex:1;min-width:200px;padding:8px 10px;border:1px solid var(--line);
border-radius:8px;background:var(--card);color:var(--text)}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin:0 0 16px}
.head{display:flex;gap:16px;align-items:flex-start}
.head img{width:96px;height:96px;object-fit:contain;border-radius:8px;background:#fff;flex:none}
.head h3{margin:0 0 4px;font-size:17px}.price{font-weight:700;font-size:18px}
.old{color:var(--muted);text-decoration:line-through;margin-left:6px;font-weight:400}
.pct{color:var(--accent);margin-left:6px}
.badges{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
.badge{font-size:12px;padding:2px 8px;border-radius:999px;background:var(--field);color:var(--muted)}
.status{margin:12px 0;padding:10px 12px;border-radius:8px;font-size:14px}
.status.ok{background:var(--okbg);color:var(--ok)}.status.bad{background:var(--badbg);color:var(--bad)}
.status.maybe{background:var(--warnbg);color:var(--warn)}
.status ul{margin:6px 0 0;padding-left:18px}.status a{color:inherit}
.warn{background:var(--warnbg);color:var(--warn);padding:8px 12px;border-radius:8px;margin:8px 0;font-size:14px}
dl{display:grid;grid-template-columns:170px 1fr;gap:8px 12px;margin:12px 0 0}
dt{color:var(--muted);font-size:13px;padding-top:6px}
dd{margin:0;display:flex;gap:8px;align-items:flex-start;min-width:0}
.val{flex:1;min-width:0;background:var(--field);border-radius:6px;padding:6px 8px;overflow-wrap:anywhere;
font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:13px}
.val.empty{color:var(--muted);font-family:inherit;font-style:italic}
textarea.val{min-height:150px;resize:vertical;border:0;color:var(--text)}
button.copy{flex:none;border:1px solid var(--line);background:var(--card);color:var(--text);border-radius:6px;
padding:5px 10px;cursor:pointer;font-size:13px}button.copy.done{border-color:var(--ok);color:var(--ok)}
.imgs{display:flex;gap:6px;flex-wrap:wrap}.imgs figure{margin:0;display:flex;flex-direction:column;gap:4px;
align-items:center}.imgs img{width:64px;height:64px;object-fit:contain;background:#fff;border-radius:6px}
.links a{margin-right:12px;color:var(--accent)}.facts{margin:4px 0 0;padding-left:18px;color:var(--muted);font-size:13px}
.count{color:var(--muted);font-size:12px;flex:none;padding-top:6px}
details>summary{cursor:pointer;font-weight:600;margin:24px 0 12px}
@media (max-width:640px){dl{grid-template-columns:1fr}dt{padding-top:0}.head img{width:72px;height:72px}}
"""

JS = """
function copyText(btn, text){
  const done=()=>{btn.classList.add('done');btn.textContent='Gekopieerd';
    setTimeout(()=>{btn.classList.remove('done');btn.textContent='Kopieer'},1500)};
  if(navigator.clipboard){navigator.clipboard.writeText(text).then(done,()=>fallback(text,done))}
  else fallback(text,done);
}
function fallback(text,done){const t=document.createElement('textarea');t.value=text;document.body.appendChild(t);
  t.select();try{document.execCommand('copy');done()}finally{t.remove()}}
document.addEventListener('click',e=>{
  const b=e.target.closest('button.copy'); if(!b) return;
  const src=b.dataset.from?document.getElementById(b.dataset.from).value:b.dataset.text;
  copyText(b,src);
});
const q=document.getElementById('q');
q&&q.addEventListener('input',()=>{const v=q.value.toLowerCase();
  document.querySelectorAll('.card').forEach(c=>{c.style.display=c.dataset.search.includes(v)?'':'none'})});
"""


def _field(label: str, value: str, *, count: int | None = None, max_len: int | None = None) -> str:
    if value:
        counter = f'<span class="count">{count}/{max_len}</span>' if count is not None else ""
        return (
            f"<dt>{escape(label)}</dt><dd><div class=\"val\">{escape(value)}</div>{counter}"
            f'<button class="copy" data-text="{escape(value, quote=True)}">Kopieer</button></dd>'
        )
    return f'<dt>{escape(label)}</dt><dd><div class="val empty">leeg laten</div></dd>'


def _card(item: ReviewItem, idx: int) -> str:
    d, draft = item.deal, item.draft
    img = f'<img src="{escape(d.images[0])}" alt="" loading="lazy">' if d.images else ""
    old = f'<span class="old">€{euro(d.old_price)}</span>' if d.old_price else ""
    pct = f'<span class="pct">-{d.discount_pct:.0f}%</span>' if d.discount_pct else ""
    badges = [d.merchant]
    if d.online:
        badges.append("online")
    if d.in_store:
        badges.append("in de winkel")
    if draft.end_date:
        badges.append(f"t/m {draft.end_date}")
    badges.append(draft.category)
    badge_html = "".join(f'<span class="badge">{escape(b)}</span>' for b in badges)

    if item.matches:
        rows = "".join(
            f'<li><a href="{escape(m.thread.url)}" target="_blank" rel="noopener">{escape(m.thread.title)}</a>'
            f" ({m.score:.0%}: {escape('; '.join(m.reasons))})</li>"
            for m in item.matches
        )
        if item.duplicate:
            status = f'<div class="status bad">Waarschijnlijk al op Pepper:<ul>{rows}</ul></div>'
        else:
            status = (
                '<div class="status maybe">Lijkt op een deal die al op Pepper staat. '
                f"Controleer even of het hetzelfde product is:<ul>{rows}</ul></div>"
            )
    else:
        status = '<div class="status ok">Niet gevonden in de Pepper-index.</div>'

    warnings = "".join(f'<div class="warn">{escape(w)}</div>' for w in draft.warnings)
    desc_id = f"desc-{idx}"
    images = "".join(
        f'<figure><img src="{escape(u)}" alt="" loading="lazy">'
        f'<button class="copy" data-text="{escape(u, quote=True)}">Kopieer</button></figure>'
        for u in draft.images
    )
    links = " ".join(
        f'<a href="{escape(u)}" target="_blank" rel="noopener">{escape(n)}</a>'
        for n, u in draft.price_check_links.items()
    )
    facts = (
        "<ul class=\"facts\">" + "".join(f"<li>{escape(f)}</li>" for f in draft.facts) + "</ul>"
        if draft.facts
        else ""
    )
    availability = draft.availability + (f" · locatie: {draft.locations}" if draft.locations else "")
    mark = f"dealradar mark {d.key} posted --url <pepper-link>"
    search = escape(f"{d.title} {d.brand or ''} {draft.category}".lower(), quote=True)
    return f"""
<article class="card" data-search="{search}">
  <div class="head">{img}<div>
    <h3>{escape(d.title)}</h3>
    <div class="price">€{euro(d.price)}{old}{pct}</div>
    <div class="badges">{badge_html}</div>
  </div></div>
  {status}{warnings}
  <dl>
    {_field("1. Link", draft.link)}
    {_field("2. Titel", draft.title, count=len(draft.title), max_len=140)}
    {_field("3. Prijs aanbieding (€)", draft.price)}
    <dt>4. Laagste prijs elders</dt><dd><div class="val empty">zelf opzoeken:
      <span class="links">{links}</span></div></dd>
    {_field("5. Kortingscode", draft.discount_code)}
    <dt>6. Beschikbaarheid</dt><dd><div class="val">{escape(availability)}</div></dd>
    <dt>7. Afbeeldingen (via URL)</dt><dd><div class="imgs">{images or '<span class="val empty">geen</span>'}</div></dd>
    <dt>8. Waarom delen?</dt><dd><textarea class="val" id="{desc_id}">{escape(draft.description)}</textarea>
      <button class="copy" data-from="{desc_id}">Kopieer</button></dd>
    <dt>Kenmerken (niet letterlijk kopiëren)</dt><dd><div>{facts or '<span class="val empty">geen</span>'}</div></dd>
    {_field("9. Startdag", draft.start_date)}
    {_field("10. Einddatum", draft.end_date)}
    {_field("11. Categorie", draft.category)}
    {_field("Na plaatsen", mark)}
  </dl>
</article>"""


def render(items: list[ReviewItem], *, index_size: int, generated: datetime | None = None) -> str:
    generated = generated or datetime.now(AMS)
    fresh = [i for i in items if not i.duplicate]
    dupes = [i for i in items if i.duplicate]
    cards_fresh = "".join(_card(i, n) for n, i in enumerate(fresh))
    cards_dupes = "".join(_card(i, n + len(fresh)) for n, i in enumerate(dupes))
    empty = '<p class="meta">Geen nieuwe deals die aan je filters voldoen.</p>'
    return f"""<!doctype html>
<html lang="nl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Deal-review</title><style>{CSS}</style></head><body><main>
<h1>Deal-review</h1>
<p class="meta">Gemaakt op {generated.astimezone(AMS):%d-%m-%Y %H:%M} · {len(fresh)} te bekijken, {len(dupes)} waarschijnlijk dubbel ·
Pepper-index: {index_size} deals. Plaats handmatig, met de gewone winkellink en in je eigen woorden.</p>
<div class="toolbar"><input type="search" id="q" placeholder="Zoek op product, merk of categorie"></div>
<h2>Klaar om te bekijken ({len(fresh)})</h2>
{cards_fresh or empty}
<details><summary>Waarschijnlijk al op Pepper ({len(dupes)})</summary>{cards_dupes or empty}</details>
</main><script>{JS}</script></body></html>"""
