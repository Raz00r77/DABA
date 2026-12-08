"""Lightweight Italian football RSS news fetcher (zero cost, stdlib XML fallback)."""

from __future__ import annotations

import urllib.request
import xml.etree.ElementTree as ET

DEFAULT_ITALIAN_FEEDS = [
    "https://www.tuttomercatoweb.com/rss/",
    "https://sport.sky.it/rss/sport_calcio.xml",
]


def fetch_team_news_snippets(
    team_names: list[str],
    feed_urls: list[str] | None = None,
    max_items: int = 5,
    timeout: float = 10.0,
) -> list[str]:
    """Fetch recent Italian football headlines mentioning any of the given teams."""
    urls = feed_urls or DEFAULT_ITALIAN_FEEDS
    lowered = [t.lower() for t in team_names]
    snippets: list[str] = []

    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "DeepAnalysisBettingAgent/0.1"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                xml_bytes = resp.read()
            root = ET.fromstring(xml_bytes)
            for item in root.findall(".//item"):
                title = (item.findtext("title") or "").strip()
                desc = (item.findtext("description") or "").strip()
                combined = f"{title} {desc}".lower()
                if any(t in combined for t in lowered):
                    snippets.append(title)
                    if len(snippets) >= max_items:
                        return snippets
        except Exception:
            continue
    return snippets
