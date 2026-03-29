from pydantic import BaseModel


class GenerationJobCreate(BaseModel):
    user_id: str
    brand_id: str
    conversation_id: str
    artifact_id: str | None = None
    job_type: str
    input_json: dict
    priority: int = 100
