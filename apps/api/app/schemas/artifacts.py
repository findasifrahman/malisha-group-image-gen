from pydantic import BaseModel, ConfigDict
from datetime import datetime
from uuid import UUID


class ArtifactCreate(BaseModel):
    user_id: str
    brand_id: str
    conversation_id: str
    created_by_message_id: str
    artifact_type: str
    title: str


class ArtifactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    artifact_type: str
    status: str
    current_version_id: UUID | None = None


class ArtifactVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    artifact_id: UUID
    version_number: int
    checksum: str
    render_status: str
    created_at: datetime
    preview_url: str | None = None
    download_url: str | None = None
    generation_prompt: str | None = None
    quality_mode: str | None = None
    image_model: str | None = None
    image_aspect_ratio: str | None = None
    image_resolution: str | None = None
    overlay_zones: dict | None = None
    asset_context: dict | None = None
    raw_hero_url: str | None = None
    final_image_url: str | None = None
    provider: str | None = None
    model: str | None = None
    requested_size: str | None = None
    actual_canvas_size: dict | None = None
    optimized_prompt: str | None = None
    negative_prompt: str | None = None
    footer_text: str | None = None
    asset_preprocessing: dict | None = None
    backing_plate_added: bool | None = None
    logo_backing_plate_added: bool | None = None
    qr_backing_plate_added: bool | None = None
    db_contact_defaults_used: bool | None = None


class ArtifactRegenerateRequest(BaseModel):
    instruction: str | None = None


class ArtifactGenerateRequest(BaseModel):
    user_id: str
    brand_id: str
    conversation_id: str
    title: str
    prompt: str
    created_by_message_id: str
    requested_size: str = "1024x1024"
    quality_mode: str = "standard"
    image_model: str = "gpt-image-1.5"
    image_aspect_ratio: str | None = None
    image_resolution: str | None = None
    image_size: str | None = None
    use_prompt_optimizer: bool = True
    use_db_contact_defaults: bool = True
    template_id: str | None = None
    company_context: str | None = None
