from __future__ import annotations

import logging
import mimetypes
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse
from uuid import UUID

import httpx

from app.core.config import get_settings
from app.models import Brand, BrandAsset

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ResolvedBrandAsset:
    kind: str
    path: Path
    source: str
    asset_id: UUID | None = None
    file_name: str | None = None
    mime_type: str | None = None
    public_url: str | None = None


@dataclass(slots=True)
class ResolvedBrandAssets:
    logo: ResolvedBrandAsset | None = None
    qr: ResolvedBrandAsset | None = None
    notes: list[str] = None

    def as_context(self) -> dict[str, object]:
        payload: dict[str, object] = {"notes": self.notes or []}
        if self.logo:
            payload["logo"] = {
                "kind": self.logo.kind,
                "path": str(self.logo.path),
                "source": self.logo.source,
                "asset_id": str(self.logo.asset_id) if self.logo.asset_id else None,
                "file_name": self.logo.file_name,
                "mime_type": self.logo.mime_type,
                "public_url": self.logo.public_url,
            }
        if self.qr:
            payload["qr"] = {
                "kind": self.qr.kind,
                "path": str(self.qr.path),
                "source": self.qr.source,
                "asset_id": str(self.qr.asset_id) if self.qr.asset_id else None,
                "file_name": self.qr.file_name,
                "mime_type": self.qr.mime_type,
                "public_url": self.qr.public_url,
            }
        return payload


def _candidate_assets(assets: Iterable[BrandAsset], asset_type: str) -> list[BrandAsset]:
    return [asset for asset in assets if str(asset.asset_type).lower() == asset_type]


def _brand_contact_asset_path(brand: Brand, key: str) -> str | None:
    contact = brand.contact_info or {}
    if isinstance(contact, dict):
        value = contact.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


async def _download_to_cache(url: str, cache_dir: Path, *, kind: str, brand_slug: str, hint: str | None = None) -> Path | None:
    parsed = urlparse(url)
    suffix = Path(parsed.path).suffix or mimetypes.guess_extension(hint or "") or ".png"
    cache_dir.mkdir(parents=True, exist_ok=True)
    safe_name = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "-" for ch in f"{brand_slug}-{kind}")
    cache_path = cache_dir / f"{safe_name}{suffix}"
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(url)
            response.raise_for_status()
            cache_path.write_bytes(response.content)
        return cache_path
    except Exception as exc:  # noqa: BLE001
        logger.warning("failed to download %s asset from %s: %s", kind, url, exc)
        return None


async def _resolve_single_asset(
    *,
    brand: Brand,
    assets: Iterable[BrandAsset],
    asset_type: str,
    cache_dir: Path,
) -> ResolvedBrandAsset | None:
    candidates = _candidate_assets(assets, asset_type)
    for asset in candidates:
        if asset.local_path:
            local_path = Path(asset.local_path)
            if local_path.exists():
                return ResolvedBrandAsset(
                    kind=asset_type,
                    path=local_path,
                    source="brand_asset.local_path",
                    asset_id=asset.id,
                    file_name=asset.file_name,
                    mime_type=asset.mime_type,
                    public_url=asset.public_url,
                )
        if asset.public_url:
            cache_path = await _download_to_cache(
                asset.public_url,
                cache_dir,
                kind=asset_type,
                brand_slug=brand.slug,
                hint=asset.mime_type,
            )
            if cache_path is not None and cache_path.exists():
                return ResolvedBrandAsset(
                    kind=asset_type,
                    path=cache_path,
                    source="brand_asset.public_url",
                    asset_id=asset.id,
                    file_name=asset.file_name,
                    mime_type=asset.mime_type,
                    public_url=asset.public_url,
                )

    fallback_path = _brand_contact_asset_path(brand, f"{asset_type}_asset_path")
    if fallback_path:
        path = Path(fallback_path)
        if path.exists():
            return ResolvedBrandAsset(kind=asset_type, path=path, source="brand.contact_info.asset_path")

    fallback_url = _brand_contact_asset_path(brand, f"{asset_type}_asset_url")
    if fallback_url:
        cache_dir = cache_dir / brand.slug / asset_type / "contact-info"
        cache_path = await _download_to_cache(fallback_url, cache_dir, kind=asset_type, brand_slug=brand.slug)
        if cache_path is not None and cache_path.exists():
            return ResolvedBrandAsset(kind=asset_type, path=cache_path, source="brand.contact_info.asset_url", public_url=fallback_url)

    logger.warning("no usable %s asset resolved for brand=%s", asset_type, brand.slug)
    return None


async def resolve_brand_overlay_assets(
    *,
    brand: Brand,
    assets: Iterable[BrandAsset] | None = None,
    cache_dir: Path | None = None,
) -> ResolvedBrandAssets:
    settings = get_settings()
    resolved_cache = cache_dir or (Path(__file__).resolve().parents[2] / settings.brand_assets_dir / "cache")
    asset_list = list(assets or [])
    logo = await _resolve_single_asset(brand=brand, assets=asset_list, asset_type="logo", cache_dir=resolved_cache)
    qr = await _resolve_single_asset(brand=brand, assets=asset_list, asset_type="qr", cache_dir=resolved_cache)
    notes: list[str] = []
    if logo is None:
        notes.append("logo asset missing")
    if qr is None:
        notes.append("qr asset missing")
    return ResolvedBrandAssets(logo=logo, qr=qr, notes=notes)


__all__ = ["ResolvedBrandAsset", "ResolvedBrandAssets", "resolve_brand_overlay_assets"]
