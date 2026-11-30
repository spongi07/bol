"""Configuration: defaults, overridable from ``config.toml`` and environment variables.

Secrets (bol client secret, FTP password, TradeTracker ids) are read only from
environment variables, never from files in the repository.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class HttpConfig:
    user_agent: str = "dealradar/0.1 (personal deal finder)"
    timeout: float = 30.0
    # Minimum seconds between two requests to the same host.
    min_interval: dict[str, float] = field(
        default_factory=lambda: {"www.lidl.nl": 3.0, "nl.pepper.com": 6.0, "default": 3.0}
    )
    max_retries: int = 3


@dataclass
class LidlConfig:
    enabled: bool = True
    # Category pages (/h/...) to scan. Empty list = discover them from the homepage.
    categories: list[str] = field(default_factory=list)
    # Only the first page of each category is read: robots.txt forbids ?offset=.
    max_categories: int = 40


@dataclass
class FilterConfig:
    min_discount_pct: float = 25.0
    min_price: float = 2.0
    # Reject the deal when Lidl's "old price" is only a recommended retail price
    # (adviesprijs). Pepper users treat those as fake discounts.
    skip_recommended_price_only: bool = False


@dataclass
class PepperConfig:
    base_url: str = "https://nl.pepper.com"
    rss_feeds: list[str] = field(default_factory=lambda: ["/rss/nieuw", "/rss/heet"])
    # Group pages (/groep/<slug>) read for extra history; page 1 only by default.
    groups: list[str] = field(
        default_factory=lambda: ["boodschappen", "elektronica", "wonen", "tuin", "speelgoed", "sport-outdoor"]
    )
    group_pages: int = 1
    # Merchant pages (/kortingscode/<merchant>) that list recent deals per shop.
    merchants: list[str] = field(default_factory=lambda: ["lidl.nl", "bol.com"])
    duplicate_threshold: float = 0.55  # "check yourself" from here; >= 0.85 counts as duplicate
    lookback_days: int = 60


@dataclass
class BolConfig:
    site_id: str = ""  # from env BOL_SITE_ID
    client_id: str = ""  # from env BOL_CLIENT_ID
    client_secret: str = ""  # from env BOL_CLIENT_SECRET
    ftp_user: str = ""  # from env BOL_FTP_USER
    ftp_password: str = ""  # from env BOL_FTP_PASSWORD
    ftp_host: str = "apm-feed.unftp.bol.com"
    feed_groups: list[str] = field(default_factory=lambda: ["kitchen-household", "sda"])


@dataclass
class SiteConfig:
    title: str = "Mijn dealsite"
    base_url: str = ""
    output_dir: str = "site"
    content_dir: str = "content"
    # TradeTracker deeplink template for Lidl, e.g.
    # "https://tc.tradetracker.net/?c=CAMPAIGN&m=12&a=AFFILIATE&r={subid}&u={url_path}"
    # Leave empty to link to Lidl without tracking. Read from env LIDL_DEEPLINK_TEMPLATE.
    lidl_deeplink_template: str = ""


@dataclass
class Config:
    data_dir: str = "data"
    out_dir: str = "out"
    http: HttpConfig = field(default_factory=HttpConfig)
    lidl: LidlConfig = field(default_factory=LidlConfig)
    filters: FilterConfig = field(default_factory=FilterConfig)
    pepper: PepperConfig = field(default_factory=PepperConfig)
    bol: BolConfig = field(default_factory=BolConfig)
    site: SiteConfig = field(default_factory=SiteConfig)

    @property
    def db_path(self) -> Path:
        return Path(self.data_dir) / "dealradar.sqlite"


def _merge(obj: object, values: dict) -> None:
    for key, value in values.items():
        if not hasattr(obj, key):
            raise ValueError(f"Onbekende instelling: {key}")
        current = getattr(obj, key)
        if hasattr(current, "__dataclass_fields__") and isinstance(value, dict):
            _merge(current, value)
        else:
            setattr(obj, key, value)


def load(path: str | os.PathLike | None = None) -> Config:
    cfg = Config()
    path = Path(path) if path else Path("config.toml")
    if path.exists():
        with path.open("rb") as fh:
            _merge(cfg, tomllib.load(fh))
    env = os.environ
    cfg.bol.site_id = env.get("BOL_SITE_ID", cfg.bol.site_id)
    cfg.bol.client_id = env.get("BOL_CLIENT_ID", cfg.bol.client_id)
    cfg.bol.client_secret = env.get("BOL_CLIENT_SECRET", cfg.bol.client_secret)
    cfg.bol.ftp_user = env.get("BOL_FTP_USER", cfg.bol.ftp_user)
    cfg.bol.ftp_password = env.get("BOL_FTP_PASSWORD", cfg.bol.ftp_password)
    cfg.site.lidl_deeplink_template = env.get(
        "LIDL_DEEPLINK_TEMPLATE", cfg.site.lidl_deeplink_template
    )
    return cfg
