from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class Deal:
    source: str  # "lidl" or "bol"
    product_id: str
    title: str
    url: str
    price: float
    old_price: float | None = None
    recommended_price: float | None = None  # adviesprijs
    discount_pct: float | None = None
    brand: str | None = None
    category_path: str = ""
    images: list[str] = field(default_factory=list)
    start: datetime | None = None
    end: datetime | None = None
    online: bool = True
    in_store: bool = False
    ean: list[str] = field(default_factory=list)
    keyfacts: list[str] = field(default_factory=list)
    old_price_is_recommended: bool = False

    @property
    def key(self) -> str:
        return f"{self.source}:{self.product_id}"

    @property
    def merchant(self) -> str:
        return {"lidl": "Lidl", "bol": "bol"}.get(self.source, self.source)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for k in ("start", "end"):
            d[k] = d[k].isoformat() if d[k] else None
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Deal":
        d = dict(d)
        for k in ("start", "end"):
            if d.get(k):
                d[k] = datetime.fromisoformat(d[k])
        return cls(**d)


@dataclass
class PepperThread:
    thread_id: str
    title: str
    url: str
    merchant: str | None = None
    price: float | None = None
    published_at: datetime | None = None
    expired: bool = False
    link_host: str | None = None
    origin: str = "rss"  # rss / group / merchant / deal
