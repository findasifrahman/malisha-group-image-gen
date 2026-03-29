from __future__ import annotations

import shutil
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.deps import get_db
from app.core.config import get_settings
from app.models import Brand, BrandAsset
from app.schemas.admin import BrandAdminOut, BrandAssetOut, BrandDiscoveryOut, BrandDiscoveryRequest, BrandUpdateRequest
from app.services.brand_discovery import BrandDiscoveryService
from app.services.storage import ArtifactStorageService

router = APIRouter()
settings = get_settings()
storage_service = ArtifactStorageService()
discovery_service = BrandDiscoveryService()


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.get("/metrics")
async def metrics():
    return {"status": "ok", "queue_depth": 0, "active_jobs": 0}


@router.get("/providers")
async def providers():
    return {"providers": ["openai", "zhipu"]}


def _brand_response(brand: Brand) -> BrandAdminOut:
    return BrandAdminOut.model_validate(brand)


def _update_contact_info(existing: dict, *, address: str | None, phone: str | None, website: str | None, social_links: str | None) -> dict:
    contact = dict(existing or {})
    if address is not None:
        contact["address"] = address
    if phone is not None:
        contact["phone"] = phone
    if website is not None:
        contact["website"] = website
    if social_links is not None:
        contact["social_links"] = [link.strip() for link in social_links.splitlines() if link.strip()]
    return contact


@router.get("/brands", response_model=list[BrandAdminOut])
async def brands(session: AsyncSession = Depends(get_db)):
    stmt = select(Brand).order_by(Brand.name.asc())
    result = await session.exec(stmt)
    return [_brand_response(brand) for brand in result.scalars().all()]


@router.get("/brands/{brand_id}", response_model=BrandAdminOut)
async def brand_detail(brand_id: str, session: AsyncSession = Depends(get_db)):
    brand = await session.get(Brand, UUID(brand_id))
    if brand is None:
        raise HTTPException(status_code=404, detail="Brand not found")
    return _brand_response(brand)


@router.patch("/brands/{brand_id}", response_model=BrandAdminOut)
async def update_brand(
    brand_id: str,
    payload: BrandUpdateRequest,
    session: AsyncSession = Depends(get_db),
):
    brand = await session.get(Brand, UUID(brand_id))
    if brand is None:
        raise HTTPException(status_code=404, detail="Brand not found")

    for field in ("name", "description", "primary_color", "secondary_color", "logo_placeholder", "voice_tone", "default_language"):
        value = getattr(payload, field)
        if value is not None:
            setattr(brand, field, value)
    if payload.contact_info is not None:
        brand.contact_info = payload.contact_info

    session.add(brand)
    await session.commit()
    await session.refresh(brand)
    return _brand_response(brand)


@router.post("/brands/{brand_id}/discover", response_model=BrandDiscoveryOut)
async def discover_brand(
    brand_id: str,
    payload: BrandDiscoveryRequest,
    session: AsyncSession = Depends(get_db),
):
    brand = await session.get(Brand, UUID(brand_id))
    if brand is None:
        raise HTTPException(status_code=404, detail="Brand not found")

    website_url = payload.website_url or (brand.contact_info or {}).get("website")
    if not website_url:
        raise HTTPException(status_code=400, detail="Website URL is required for discovery")
    discovery = await discovery_service.discover(
        brand_name=brand.name,
        website_url=str(website_url),
        existing_contact_info=brand.contact_info,
    )

    if payload.persist:
        if discovery.primary_color:
            brand.primary_color = discovery.primary_color
        if discovery.secondary_color:
            brand.secondary_color = discovery.secondary_color
        if discovery.voice_tone:
            brand.voice_tone = discovery.voice_tone

        contact = dict(brand.contact_info or {})
        if discovery.website_url:
            contact["website"] = discovery.website_url
        if discovery.phone:
            contact["phone"] = discovery.phone
        if discovery.address:
            contact["address"] = discovery.address
        if discovery.social_links:
            contact["social_links"] = discovery.social_links
        contact["research_snapshot"] = {
            "website_url": discovery.website_url,
            "primary_color": discovery.primary_color,
            "secondary_color": discovery.secondary_color,
            "phone": discovery.phone,
            "address": discovery.address,
            "social_links": discovery.social_links,
            "voice_tone": discovery.voice_tone,
            "notes": discovery.notes,
            "sources": discovery.sources,
        }
        brand.contact_info = contact
        session.add(brand)
        await session.commit()
        await session.refresh(brand)

    return BrandDiscoveryOut(
        brand_id=brand.id,
        website_url=discovery.website_url,
        primary_color=discovery.primary_color,
        secondary_color=discovery.secondary_color,
        phone=discovery.phone,
        address=discovery.address,
        social_links=discovery.social_links,
        voice_tone=discovery.voice_tone,
        notes=discovery.notes,
        sources=[
            {
                "url": source.get("url", ""),
                "title": source.get("title"),
                "snippet": source.get("snippet"),
                "cleaned_text": source.get("cleaned_text"),
                "theme_colors": source.get("theme_colors") or [],
            }
            for source in discovery.sources
        ],
    )


@router.get("/brands/{brand_id}/assets", response_model=list[BrandAssetOut])
async def list_brand_assets(brand_id: str, session: AsyncSession = Depends(get_db)):
    stmt = select(BrandAsset).where(BrandAsset.brand_id == UUID(brand_id)).order_by(BrandAsset.created_at.desc())
    result = await session.exec(stmt)
    return list(result.scalars().all())


@router.post("/brands/{brand_id}/assets", response_model=BrandAssetOut)
async def upload_brand_asset(
    brand_id: str,
    asset_type: str = Form(...),
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_db),
):
    brand = await session.get(Brand, UUID(brand_id))
    if brand is None:
        raise HTTPException(status_code=404, detail="Brand not found")
    if asset_type not in {"logo", "qr", "reference", "social"}:
        raise HTTPException(status_code=400, detail="Unsupported asset type")

    brand_dir = Path(settings.brand_assets_dir) / brand.slug / asset_type
    brand_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(file.filename or f"{asset_type}.png").suffix or ".png"
    local_path = brand_dir / f"{asset_type}{suffix}"
    with local_path.open("wb") as handle:
      shutil.copyfileobj(file.file, handle)

    bucket = storage_service.bucket_assets
    object_key = storage_service.build_object_key(
        artifact_id=str(brand.id),
        version_number=1,
        filename=local_path.name,
        prefix=f"brand-assets/{brand.slug}/{asset_type}",
    )
    uploaded = await storage_service.upload_file(local_path=local_path, bucket=bucket, object_key=object_key, content_type=file.content_type)

    asset = BrandAsset(
        brand_id=brand.id,
        asset_type=asset_type,
        file_name=file.filename or local_path.name,
        mime_type=file.content_type or "application/octet-stream",
        storage_object_key=uploaded.object_key,
        public_url=uploaded.public_url,
        local_path=str(local_path),
        metadata_json={"uploaded": uploaded.uploaded},
    )
    session.add(asset)

    contact = dict(brand.contact_info or {})
    contact[f"{asset_type}_asset_path"] = str(local_path)
    if uploaded.public_url:
        contact[f"{asset_type}_asset_url"] = uploaded.public_url
    brand.contact_info = contact
    session.add(brand)
    await session.commit()
    await session.refresh(asset)
    return asset


@router.get("/brand-assets/{asset_id}/file")
async def brand_asset_file(asset_id: str, session: AsyncSession = Depends(get_db)):
    asset = await session.get(BrandAsset, UUID(asset_id))
    if asset is None or not asset.local_path:
        raise HTTPException(status_code=404, detail="Brand asset not found")
    path = Path(asset.local_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="File missing")
    return FileResponse(str(path), media_type=asset.mime_type, filename=asset.file_name)


@router.get("/jobs")
async def jobs():
    return {"items": []}


@router.get("/audit-logs")
async def audit_logs():
    return {"items": []}
