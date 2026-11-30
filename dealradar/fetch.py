"""Polite HTTP client: obeys robots.txt, keeps a minimum delay per host, retries."""

from __future__ import annotations

import logging
import re
import time
import urllib.robotparser
from urllib.parse import unquote, urlsplit

import requests

from dealradar.config import HttpConfig

log = logging.getLogger(__name__)


class RobotsDisallowed(Exception):
    """Raised when robots.txt forbids fetching a URL."""


class Fetcher:
    def __init__(self, cfg: HttpConfig, session: requests.Session | None = None):
        self.cfg = cfg
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = cfg.user_agent
        self.session.headers["Accept-Language"] = "nl-NL,nl;q=0.9"
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._last: dict[str, float] = {}

    # -- robots.txt -------------------------------------------------------
    def _robots_for(self, url: str) -> urllib.robotparser.RobotFileParser | None:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            parser = urllib.robotparser.RobotFileParser()
            try:
                resp = self._raw_get(f"{origin}/robots.txt")
                if resp.status_code >= 400:
                    parser = None  # no robots.txt: everything allowed
                else:
                    parser.parse(resp.text.splitlines())
            except requests.RequestException as exc:  # pragma: no cover - network
                log.warning("robots.txt niet bereikbaar voor %s: %s", origin, exc)
                parser = None
            self._robots[origin] = parser
        return self._robots[origin]

    def allowed(self, url: str) -> bool:
        parser = self._robots_for(url)
        if parser is None:
            return True
        return parser.can_fetch(self.cfg.user_agent, url) and _wildcard_allowed(parser, url)

    # -- requests ---------------------------------------------------------
    def _wait(self, host: str) -> None:
        interval = self.cfg.min_interval.get(host, self.cfg.min_interval.get("default", 3.0))
        last = self._last.get(host)
        if last is not None:
            delay = interval - (time.monotonic() - last)
            if delay > 0:
                time.sleep(delay)
        self._last[host] = time.monotonic()

    def _raw_get(self, url: str) -> requests.Response:
        self._wait(urlsplit(url).netloc)
        return self.session.get(url, timeout=self.cfg.timeout)

    def get(self, url: str) -> requests.Response:
        if not self.allowed(url):
            raise RobotsDisallowed(url)
        backoff = 5.0
        for attempt in range(self.cfg.max_retries + 1):
            resp = self._raw_get(url)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < self.cfg.max_retries:
                retry_after = resp.headers.get("Retry-After")
                wait = float(retry_after) if retry_after and retry_after.isdigit() else backoff
                log.info("%s gaf %s, opnieuw over %.0fs", url, resp.status_code, wait)
                time.sleep(wait)
                backoff *= 2
                continue
            resp.raise_for_status()
            return resp
        raise RuntimeError("unreachable")

    def get_text(self, url: str) -> str:
        resp = self.get(url)
        resp.encoding = resp.encoding or "utf-8"
        return resp.text


def _wildcard_allowed(parser: urllib.robotparser.RobotFileParser, url: str) -> bool:
    """Python's robotparser ignores ``*`` wildcards; check those rules ourselves.

    Lidl and Pepper use rules like ``Disallow: *?offset=*`` and
    ``Disallow: /*?sortBy=*``. A rule with a wildcard disallows the URL when
    its pattern matches the path+query.
    """
    parts = urlsplit(url)
    target = parts.path + (f"?{parts.query}" if parts.query else "")
    entries = list(getattr(parser, "entries", []))
    default = getattr(parser, "default_entry", None)
    if default is not None:
        entries.append(default)
    for entry in entries:
        if not any(agent == "*" for agent in entry.useragents):
            continue
        for line in entry.rulelines:
            # robotparser stores rule paths percent-encoded ("*" -> "%2A").
            path = unquote(line.path)
            if "*" not in path or line.allowance:
                continue
            anchored_end = path.endswith("$")
            body = path[:-1] if anchored_end else path
            pattern = "^" + ".*".join(re.escape(p) for p in body.split("*"))
            if anchored_end:
                pattern += "$"
            if re.search(pattern, target):
                return False
    return True
