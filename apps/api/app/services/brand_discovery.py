from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from app.core.config import get_settings
from app.services.providers import ProviderService
from app.services.search import ContentCleaner, DuckDuckGoSearchProvider, PageFetcher, extract_domain


PHONE_PATTERN = re.compile(r"(?:\+?\d[\d\s().-]{7,}\d)")
HEX_COLOR_PATTERN = re.compile(r"#(?:[0-9a-fA-F]{3}){1,2}\b")
SOCIAL_URL_PATTERN = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)


@dataclass(slots=True)
class BrandDiscoveryResult:
    website_url: str | None = None
    primary_color: str | None = None
    secondary_color: str | None = None
    phone: str | None = None
    address: str | None = None
    social_links: list[str] = field(default_factory=list)
    voice_tone: str | None = None
    notes: list[str] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)


class BrandDiscoveryService:
    def __init__(self, provider: ProviderService | None = None) -> None:
        self.provider = provider or ProviderService()
        self.search_provider = DuckDuckGoSearchProvider()
        self.fetcher = PageFetcher()
        self.cleaner = ContentCleaner()

    async def discover(self, *, brand_name: str, website_url: str | None, existing_contact_info: dict[str, Any] | None = None) -> BrandDiscoveryResult:
        website = (website_url or self._first_string(existing_contact_info, "website") or "").strip()
        sources = await self._collect_sources(brand_name=brand_name, website_url=website)
        if not sources and website:
            sources = [await self._build_source_from_url(website, title=brand_name)]

        discovery_input = self._build_discovery_input(brand_name=brand_name, website_url=website, existing_contact_info=existing_contact_info, sources=sources)
        structured = await self._summarize(discovery_input)
        result = self._merge_discovery(discovery_input, structured)
        result.sources = sources
        return result

    async def _collect_sources(self, *, brand_name: str, website_url: str) -> list[dict[str, Any]]:
        if not website_url:
            return []
        parsed = urlparse(website_url)
        domain = parsed.netloc or extract_domain(website_url)
        urls: list[str] = [website_url]
        queries = [
            f"site:{domain} {brand_name} contact",
            f"site:{domain} {brand_name} about",
            f"site:{domain} {brand_name} address phone",
        ]
        try:
            for query in queries:
                try:
                    results = await asyncio.wait_for(self.search_provider.search(query, max_results=3), timeout=get_settings().research_search_timeout_seconds)
                except Exception:
                    continue
                for item in results:
                    if item.url not in urls:
                        urls.append(item.url)
        except Exception:
            pass

        sources: list[dict[str, Any]] = []
        for url in urls[:5]:
            try:
                sources.append(await self._build_source_from_url(url, title=brand_name))
            except Exception:
                continue
        return sources

    async def _build_source_from_url(self, url: str, *, title: str | None = None) -> dict[str, Any]:
        page = await asyncio.wait_for(self.fetcher.fetch(url), timeout=get_settings().research_fetch_timeout_seconds)
        html_text = page.get("html") or ""
        cleaned_text = self.cleaner.clean(html_text)
        theme_colors = self._extract_theme_colors(html_text)
        return {
            "url": page.get("url") or url,
            "title": title or self._extract_title(html_text) or url,
            "snippet": cleaned_text[:240] if cleaned_text else None,
            "cleaned_text": cleaned_text[:6000] if cleaned_text else None,
            "theme_colors": theme_colors,
        }

    def _build_discovery_input(
        self,
        *,
        brand_name: str,
        website_url: str,
        existing_contact_info: dict[str, Any] | None,
        sources: list[dict[str, Any]],
    ) -> dict[str, Any]:
        combined_text = "\n".join(
            filter(
                None,
                [
                    f"Brand: {brand_name}",
                    f"Website: {website_url}",
                    self._first_string(existing_contact_info, "address"),
                    self._first_string(existing_contact_info, "phone"),
                    self._first_social(existing_contact_info),
                    *[(source.get("cleaned_text") or "") for source in sources],
                ],
            )
        )
        return {
            "brand_name": brand_name,
            "website_url": website_url,
            "combined_text": combined_text,
            "existing_contact_info": existing_contact_info or {},
            "sources": sources,
        }

    async def _summarize(self, payload: dict[str, Any]) -> dict[str, Any]:
        schema = {
            "type": "object",
            "properties": {
                "primary_color": {"type": ["string", "null"]},
                "secondary_color": {"type": ["string", "null"]},
                "phone": {"type": ["string", "null"]},
                "address": {"type": ["string", "null"]},
                "website": {"type": ["string", "null"]},
                "social_links": {"type": "array", "items": {"type": "string"}},
                "voice_tone": {"type": ["string", "null"]},
                "notes": {"type": "array", "items": {"type": "string"}},
            },
        }
        system = (
            "You extract brand settings from web research. "
            "Return concise JSON only. Prefer explicit values from the provided website and sources. "
            "Do not invent/create a logo or QR code. Leave logo and QR code for manual upload."
        )
        user = payload["combined_text"]
        try:
            raw = await self.provider.generate_structured_json(system=system, user=user, schema=schema)
            return raw if isinstance(raw, dict) else {}
        except Exception:
            return {}

    def _merge_discovery(self, payload: dict[str, Any], structured: dict[str, Any]) -> BrandDiscoveryResult:
        sources = payload.get("sources", [])
        theme_colors: list[str] = []
        for source in sources:
            theme_colors.extend(source.get("theme_colors") or [])
        theme_colors = self._dedupe(theme_colors)

        colors = self._dedupe(
            [
                *(self._normalize_color(structured.get("primary_color")) or []),
                *(self._normalize_color(structured.get("secondary_color")) or []),
                *theme_colors,
                *self._extract_hex_colors(payload.get("combined_text", "")),
            ]
        )

        website = self._first_non_empty(structured.get("website"), payload.get("website_url"))
        phone = self._first_non_empty(structured.get("phone"), self._extract_phone(payload.get("combined_text", "")), self._first_string(payload.get("existing_contact_info"), "phone"))
        address = self._first_non_empty(structured.get("address"), self._extract_address_hint(payload.get("combined_text", "")), self._first_string(payload.get("existing_contact_info"), "address"))
        social_links = self._dedupe(
            [
                *(structured.get("social_links") or []),
                *self._extract_urls(payload.get("combined_text", "")),
                *(self._social_links_from_contact(payload.get("existing_contact_info"))),
            ]
        )

        return BrandDiscoveryResult(
            website_url=website,
            primary_color=colors[0] if colors else self._normalize_color(structured.get("primary_color"))[0] if self._normalize_color(structured.get("primary_color")) else None,
            secondary_color=colors[1] if len(colors) > 1 else self._normalize_color(structured.get("secondary_color"))[0] if self._normalize_color(structured.get("secondary_color")) else None,
            phone=phone,
            address=address,
            social_links=social_links,
            voice_tone=self._first_non_empty(structured.get("voice_tone"), self._extract_voice_tone_hint(payload.get("combined_text", ""))),
            notes=list(structured.get("notes") or []),
        )

    @staticmethod
    def _normalize_color(value: Any) -> list[str]:
        if isinstance(value, str) and HEX_COLOR_PATTERN.fullmatch(value.strip()):
            return [value.strip().upper()]
        return []

    @staticmethod
    def _first_non_empty(*values: Any) -> str | None:
        for value in values:
            if isinstance(value, str) and value.strip():
                return value.strip()
        return None

    @staticmethod
    def _first_string(mapping: dict[str, Any] | None, key: str) -> str | None:
        if not mapping:
            return None
        value = mapping.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        return None

    @staticmethod
    def _first_social(mapping: dict[str, Any] | None) -> str | None:
        if not mapping:
            return None
        value = mapping.get("social_links")
        if isinstance(value, list) and value:
            return "\n".join(str(item) for item in value if str(item).strip())
        if isinstance(value, str) and value.strip():
            return value.strip()
        return None

    @staticmethod
    def _social_links_from_contact(mapping: dict[str, Any] | None) -> list[str]:
        if not mapping:
            return []
        value = mapping.get("social_links")
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        if isinstance(value, str) and value.strip():
            return [line.strip() for line in value.splitlines() if line.strip()]
        return []

    @staticmethod
    def _dedupe(values: list[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for value in values:
            item = value.strip()
            if not item:
                continue
            key = item.lower()
            if key in seen:
                continue
            seen.add(key)
            result.append(item)
        return result

    @staticmethod
    def _extract_theme_colors(html_text: str) -> list[str]:
        colors: list[str] = []
        for match in re.finditer(r'(?:name|property)=["\'](?:theme-color|msapplication-TileColor|color)["\'][^>]*content=["\']([^"\']+)["\']', html_text, re.I):
            colors.append(match.group(1).strip())
        colors.extend(HEX_COLOR_PATTERN.findall(html_text))
        return BrandDiscoveryService._dedupe([color.upper() for color in colors if color.strip()])

    @staticmethod
    def _extract_hex_colors(value: str) -> list[str]:
        return [color.upper() for color in HEX_COLOR_PATTERN.findall(value or "")]

    @staticmethod
    def _extract_phone(value: str) -> str | None:
        match = PHONE_PATTERN.search(value or "")
        return match.group(0).strip() if match else None

    @staticmethod
    def _extract_urls(value: str) -> list[str]:
        urls = []
        for match in SOCIAL_URL_PATTERN.finditer(value or ""):
            candidate = match.group(0).strip()
            if any(domain in candidate.lower() for domain in ("facebook.com", "instagram.com", "linkedin.com", "youtube.com", "x.com", "tiktok.com", "whatsapp.com")):
                urls.append(candidate.rstrip(".,;"))
        return urls

    @staticmethod
    def _extract_address_hint(value: str) -> str | None:
        lines = [line.strip() for line in re.split(r"[\n\r]+", value or "") if line.strip()]
        for line in lines:
            if any(token in line.lower() for token in ("road", "street", "ave", "avenue", "lane", "city", "district", "road", "building", "house", "block", "floor")) and len(line) >= 12:
                return line
        return None

    @staticmethod
    def _extract_voice_tone_hint(value: str) -> str | None:
        text = (value or "").lower()
        if any(word in text for word in ("health", "clinic", "hospital")):
            return "professional, calm, reassuring"
        if any(word in text for word in ("restaurant", "food", "menu")):
            return "warm, inviting, appetite-led"
        if any(word in text for word in ("education", "scholarship", "admission", "student")):
            return "clear, supportive, instructive"
        if any(word in text for word in ("import", "export", "trade", "business")):
            return "polished, strategic, global"
        return None

    @staticmethod
    def _extract_title(html_text: str) -> str | None:
        match = re.search(r"<title[^>]*>(.*?)</title>", html_text or "", re.I | re.S)
        if not match:
            return None
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", match.group(1))).strip() or None
