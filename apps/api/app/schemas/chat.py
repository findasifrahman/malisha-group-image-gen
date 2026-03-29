from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ConversationCreate(BaseModel):
    user_id: str
    brand_id: str
    title: str | None = None


class ThreadCreateRequest(BaseModel):
    user_id: str
    brand_id: str
    title: str | None = None


class ChatSendRequest(BaseModel):
    user_id: str
    conversation_id: str
    content: str
    message_type: str = "chat"
    parent_message_id: str | None = None
    attachment_ids: list[str] = Field(default_factory=list)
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


class ConversationUpdate(BaseModel):
    title: str | None = None
    status: str | None = None


class ThreadRenameRequest(BaseModel):
    title: str


class MessageCreate(BaseModel):
    role: str = "user"
    content: str
    message_type: str = "chat"
    parent_message_id: str | None = None


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    brand_id: UUID
    title: str | None = None
    status: str
    last_message_at: datetime | None = None


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    role: str
    message_type: str
    content: str
    created_at: datetime


class AttachmentUploadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    file_name: str
    mime_type: str
    size_bytes: int | None = None
    public_url: str | None = None
    thumbnail_url: str | None = None
    storage_object_key: str
    thumbnail_object_key: str | None = None
    uploaded: bool = False
    conversation_id: UUID | None = None


class BranchRequest(BaseModel):
    root_message_id: str
    reason: str | None = None


class RegenerateRequest(BaseModel):
    message_id: str | None = None
    instruction: str | None = None
