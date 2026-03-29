from __future__ import annotations

import html
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, quote_plus, urlparse

import httpx

from app.core.config import get_settings

try:  # pragma: no cover - optional dependency
    from scrapling import Adaptor  # type: ignore
except Exception:  # noqa: BLE001
    Adaptor = None


@dataclass(slots=True)
class SearchResult:
    query: str
    url: str
    title: str
    snippet: str | None = None
    source: str = "duckduckgo"
    rank: int = 0


class SearchProvider(ABC):
    @abstractmethod
    async def search(self, query: str, *, max_results: int = 5) -> list[SearchResult]:
        raise NotImplementedError


class DuckDuckGoSearchProvider(SearchProvider):
    def __init__(self, *, timeout_seconds: int | None = None) -> None:
        settings = get_settings()
        self.timeout_seconds = timeout_seconds or settings.research_search_timeout_seconds

    async def search(self, query: str, *, max_results: int = 5) -> list[SearchResult]:
        url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
        timeout = httpx.Timeout(self.timeout_seconds)
        headers = {
            "User-Agent": "Mozilla/5.0 (compatible; MalishaResearch/1.0)",
            "Accept-Language": "en-US,en;q=0.9",
        }
        async with httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()
        return self._parse_ddg_html(query, response.text, max_results=max_results)

    def _parse_ddg_html(self, query: str, html_text: str, *, max_results: int) -> list[SearchResult]:
        results: list[SearchResult] = []
        anchor_pattern = re.compile(r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S | re.I)
        snippet_pattern = re.compile(r'<a[^>]+class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</a>', re.S | re.I)
        anchors = list(anchor_pattern.finditer(html_text))
        snippets = [self._strip_tags(match.group(1)) for match in snippet_pattern.finditer(html_text)]
        for index, match in enumerate(anchors[:max_results]):
            href = html.unescape(match.group(1))
            title = self._strip_tags(match.group(2))
            if not href or not title:
                continue
            results.append(
                SearchResult(
                    query=query,
                    url=href,
                    title=title,
                    snippet=snippets[index] if index < len(snippets) else None,
                    rank=index + 1,
                )
            )
        return results

    @staticmethod
    def _strip_tags(value: str) -> str:
        text = re.sub(r"<[^>]+>", " ", value)
        text = html.unescape(re.sub(r"\s+", " ", text))
        return text.strip()


class PageFetcher:
    def __init__(self, *, timeout_seconds: int | None = None) -> None:
        settings = get_settings()
        self.timeout_seconds = timeout_seconds or settings.research_fetch_timeout_seconds

    async def fetch(self, url: str) -> dict[str, Any]:
        timeout = httpx.Timeout(self.timeout_seconds)
        headers = {
            "User-Agent": "Mozilla/5.0 (compatible; MalishaResearch/1.0)",
            "Accept-Language": "en-US,en;q=0.9",
        }
        async with httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()
            return {
                "url": str(response.url),
                "status_code": response.status_code,
                "html": response.text,
                "headers": dict(response.headers),
            }


class ContentCleaner:
    def clean(self, html_text: str) -> str:
        scrapling_text = self._clean_with_scrapling(html_text)
        if scrapling_text:
            return scrapling_text
        return self._clean_fallback(html_text)

    def _clean_with_scrapling(self, html_text: str) -> str | None:
        if Adaptor is None:
            return None
        try:
            page = Adaptor(html_text)
        except Exception:  # noqa: BLE001
            return None
        for method_name in ("get_all_text", "text"):
            method = getattr(page, method_name, None)
            if callable(method):
                try:
                    value = method(strip=True) if method_name == "get_all_text" else method()
                    if isinstance(value, str) and value.strip():
                        return self._normalize_whitespace(value)
                except TypeError:
                    try:
                        value = method()
                        if isinstance(value, str) and value.strip():
                            return self._normalize_whitespace(value)
                    except Exception:  # noqa: BLE001
                        continue
                except Exception:  # noqa: BLE001
                    continue
        return None

    def _clean_fallback(self, html_text: str) -> str:
        text = re.sub(r"(?is)<script.*?>.*?</script>", " ", html_text)
        text = re.sub(r"(?is)<style.*?>.*?</style>", " ", text)
        text = re.sub(r"(?is)<[^>]+>", " ", text)
        text = html.unescape(text)
        return self._normalize_whitespace(text)

    @staticmethod
    def _normalize_whitespace(value: str) -> str:
        return re.sub(r"\s+", " ", value).strip()


def search_fallback_queries(topic: str, *, max_queries: int = 4) -> list[str]:
    base = topic.strip()
    if not base:
        return []
    queries = [
        base,
        f"{base} statistics",
        f"{base} examples",
        f"{base} best practices",
        f"{base} case study",
    ]
    unique: list[str] = []
    for query in queries:
        if query not in unique:
            unique.append(query)
        if len(unique) >= max_queries:
            break
    return unique


def extract_domain(url: str) -> str:
    parsed = urlparse(url)
    return parsed.netloc.lower()


def canonical_source_key(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path.rstrip("/")
    query = parse_qs(parsed.query)
    query_repr = "&".join(f"{k}={','.join(v)}" for k, v in sorted(query.items()))
    return f"{parsed.netloc.lower()}{path}?{query_repr}".rstrip("?")
