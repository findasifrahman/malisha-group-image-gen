from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class BrandAdminOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slug: str
    name: str
    description: str | None = None
    primary_color: str | None = None
    secondary_color: str | None = None
    logo_placeholder: str | None = None
    contact_info: dict[str, Any] = Field(default_factory=dict)
    voice_tone: str | None = None
    default_language: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class BrandUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    primary_color: str | None = None
    secondary_color: str | None = None
    logo_placeholder: str | None = None
    voice_tone: str | None = None
    default_language: str | None = None
    contact_info: dict[str, Any] | None = None


class BrandAssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    brand_id: UUID
    asset_type: str
    file_name: str
    mime_type: str
    storage_object_key: str | None = None
    public_url: str | None = None
    local_path: str | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None


class BrandDiscoveryRequest(BaseModel):
    website_url: str | None = None
    persist: bool = True


class BrandDiscoverySourceOut(BaseModel):
    url: str
    title: str | None = None
    snippet: str | None = None
    cleaned_text: str | None = None
    theme_colors: list[str] = Field(default_factory=list)


class BrandDiscoveryOut(BaseModel):
    brand_id: UUID
    website_url: str | None = None
    primary_color: str | None = None
    secondary_color: str | None = None
    phone: str | None = None
    address: str | None = None
    social_links: list[str] = Field(default_factory=list)
    voice_tone: str | None = None
    notes: list[str] = Field(default_factory=list)
    sources: list[BrandDiscoverySourceOut] = Field(default_factory=list)
