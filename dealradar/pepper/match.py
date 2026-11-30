"""Decide whether a deal is probably already on Pepper."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterable

from dealradar.models import Deal, PepperThread

STOPWORDS = {
    "de", "het", "een", "en", "of", "voor", "met", "van", "bij", "op", "in", "nu", "aan", "tot",
    "incl", "inclusief", "excl", "per", "stuks", "stuk", "st", "x", "deal", "aanbieding", "korting",
    "actie", "prijs", "prijzen", "prijzenfeest", "prijzenoorlog", "online", "winkel", "gratis",
    "lidl", "bol", "bolcom", "nl", "be", "eur", "euro", "the", "and", "for", "with", "new", "nieuw",
    "set", "delig", "pack", "pak", "ca", "max", "mini", "xl", "xxl",
}
# Units and spec words: shared "20 V" or "2 Ah" says little about being the same product.
UNITS = {"v", "w", "l", "a", "ah", "mah", "nm", "kg", "g", "ml", "cl", "cm", "mm", "m", "gb", "tb",
         "mb", "hz", "kwh", "inch", "liter", "watt", "volt", "rollen"}
SPEC_RE = re.compile(r"^[\d.,]+[a-z]{0,3}$")

MERCHANT_ALIASES = {
    "lidl": {"lidl", "lidl.nl", "www.lidl.nl", "lidl shop"},
    "bol": {"bol", "bol.com", "www.bol.com", "bol.com plaza"},
}


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.lower()


def tokens(text: str) -> list[str]:
    text = _fold(text)
    text = re.sub(r"@\s*\S+.*$", " ", text)  # "... @ Lidl" suffix
    text = re.sub(r"€\s*[\d.,]+|[\d.,]+\s*(euro|eur|€)", " ", text)  # prices
    text = re.sub(r"(\w)['’]s\b", r"\1s", text)  # accu's -> accus
    text = re.sub(r"[®™©«»\"'’()\[\]{}|:;!?,+/\-]", " ", text)
    out = []
    for raw in re.split(r"\s+", text):
        tok = raw.strip(".")
        if len(tok) < 2 or tok in STOPWORDS or tok in UNITS or SPEC_RE.match(tok):
            continue
        if len(tok) >= 5 and tok.endswith("s") and not tok.endswith("ss") and not re.search(r"\d", tok):
            tok = tok[:-1]  # accus -> accu, airfryers -> airfryer
        out.append(tok)
    return out


def model_tokens(toks: Iterable[str]) -> set[str]:
    """Tokens that look like model numbers (letters and digits mixed): na229, mm20p, ea8160."""
    return {t for t in toks if len(t) >= 4 and re.search(r"[a-z]", t) and re.search(r"\d", t)}


def _merchant_key(name: str | None) -> str | None:
    if not name:
        return None
    n = name.strip().lower()
    for key, aliases in MERCHANT_ALIASES.items():
        if n in aliases or any(n.endswith(a) for a in aliases if "." in a):
            return key
    return n


STRONG = 0.85  # at or above: treat as a duplicate; below (but >= threshold): "check yourself"


@dataclass
class Match:
    thread: PepperThread
    score: float
    reasons: list[str] = field(default_factory=list)

    @property
    def strong(self) -> bool:
        return self.score >= STRONG


class Weights:
    """Inverse document frequency: rare words (a product type, a model) count more
    than words that occur everywhere (a house brand like Parkside, "accu")."""

    def __init__(self, titles: Iterable[str] = ()):
        docs = [set(tokens(t)) for t in titles]
        self.n = len(docs)
        self.df: Counter[str] = Counter(tok for d in docs for tok in d)

    def __call__(self, tok: str) -> float:
        if not self.n:
            return 1.0
        return math.log((self.n + 1) / (self.df.get(tok, 0) + 1)) + 1.0


def score(deal: Deal, thread: PepperThread, weights: Weights | None = None) -> Match:
    w = weights or Weights()
    reasons: list[str] = []
    a = tokens(f"{deal.brand or ''} {deal.title}")
    b = tokens(thread.title)
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return Match(thread, 0.0, ["geen vergelijkbare woorden"])
    common = sa & sb
    # Cosine similarity over squared IDF weights: a shared rare word (the product
    # type, a model) counts far more than a shared brand or "accu".
    wa, wb, wc = (sum(w(t) ** 2 for t in s) for s in (sa, sb, common))
    value = wc / math.sqrt(wa * wb)
    if common:
        reasons.append("woorden: " + ", ".join(sorted(common, key=w, reverse=True)[:6]))

    shared_models = model_tokens(a) & model_tokens(b)
    if shared_models:
        value += 0.35
        reasons.append("modelnummer: " + ", ".join(sorted(shared_models)))

    dm, tm = _merchant_key(deal.merchant), _merchant_key(thread.merchant or thread.link_host)
    if tm:
        if dm == tm:
            value += 0.1
            reasons.append(f"zelfde winkel ({thread.merchant or thread.link_host})")
        else:
            value -= 0.2
            reasons.append(f"andere winkel ({thread.merchant or thread.link_host})")

    if thread.price and deal.price:
        diff = abs(thread.price - deal.price) / max(deal.price, 0.01)
        if diff <= 0.1:
            value += 0.1
            reasons.append(f"prijs vergelijkbaar (€{thread.price:.2f})")
        elif diff > 0.35:
            value -= 0.15
            reasons.append(f"andere prijs (€{thread.price:.2f})")

    if thread.expired:
        reasons.append("deal op Pepper is verlopen")
    return Match(thread, max(0.0, min(1.0, value)), reasons)


def find_duplicates(
    deal: Deal,
    threads: Iterable[PepperThread],
    threshold: float = 0.55,
    lookback_days: int = 60,
    now: datetime | None = None,
    limit: int = 3,
    weights: Weights | None = None,
) -> list[Match]:
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=lookback_days)
    threads = list(threads)
    weights = weights or Weights([t.title for t in threads])
    matches = []
    for t in threads:
        if t.published_at and t.published_at < cutoff:
            continue
        m = score(deal, t, weights)
        if m.score >= threshold:
            matches.append(m)
    matches.sort(key=lambda m: m.score, reverse=True)
    return matches[:limit]
