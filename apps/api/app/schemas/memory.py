from pydantic import BaseModel


class PreferenceUpsert(BaseModel):
    user_id: str
    brand_id: str | None = None
    preference_key: str
    preference_value: dict
    confidence: float = 0.8
    source_message_id: str | None = None
    source_type: str = "inferred"


class MemoryUpdateRequest(BaseModel):
    user_id: str
    conversation_id: str
    message_id: str | None = None
    content: str | None = None
