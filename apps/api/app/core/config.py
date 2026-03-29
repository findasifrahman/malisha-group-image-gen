from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic import AliasChoices
from pydantic_settings import BaseSettings, SettingsConfigDict


API_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(API_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "malisha-group-marketing-agent"
    app_env: str = "development"
    api_prefix: str = "/v1"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    database_url: str = "postgresql+asyncpg://malisha:malisha@localhost:5432/malisha"
    redis_url: str = "redis://localhost:6379/0"
    auto_create_tables: bool = True

    default_llm_provider: str = "openai"
    openai_api_key: str = ""
    openai_model_chat: str = "gpt-4o-mini"
    openai_model_reasoning: str = "gpt-4.1"
    openai_model_embeddings: str = "text-embedding-3-large"
    openai_image_model: str = "gpt-image-1.5"
    openai_base_url: str = "https://api.openai.com/v1"
    primary_image_generation_model_seedream_4_5: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "PRIMARY_IMAGE_GENERATION_MODEL_SEEDREAM_4_5",
            "primary_image_generation_model_seedream_4_5",
        ),
    )
    apimart_seedream_4_5_api: str = Field(
        default="",
        validation_alias=AliasChoices("APIMART_SEEDREAM_4_5_API", "apimart_seedream_4_5_api"),
    )
    apimart_base_url: str = Field(
        default="https://api.apimart.ai/v1",
        validation_alias=AliasChoices("APIMART_BASE_URL", "apimart_base_url"),
    )
    apimart_seedream_4_5_model: str = Field(
        default="doubao-seedance-4-5",
        validation_alias=AliasChoices("APIMART_SEEDREAM_4_5_MODEL", "apimart_seedream_4_5_model"),
    )

    zhipu_api_key: str = ""
    zhipu_model_chat: str = "glm-4.5"
    zhipu_model_reasoning: str = "glm-4.5"
    zhipu_base_url: str = "https://open.bigmodel.cn/api/paas/v4/"

    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_api_token_value: str = ""
    r2_api_default_value: str = ""
    r2_bucket: str = ""
    r2_endpoint: str = ""
    r2_bucket_artifacts: str = Field(default="artifacts")
    r2_bucket_assets: str = Field(default="assets")
    r2_public_base_url: str = ""

    poster_templates_dir: str = "app/assets/posters/templates"
    poster_storage_dir: str = "storage/posters"
    brand_assets_dir: str = "storage/brand-assets"

    max_ppt_slides: int = 12
    job_retry_max_attempts: int = 5

    research_cache_ttl_seconds: int = 604800
    research_max_queries: int = 4
    research_max_results_per_query: int = 4
    research_search_timeout_seconds: int = 15
    research_fetch_timeout_seconds: int = 20

    video_storage_dir: str = "storage/video"
    video_frames_dir: str = "frames"
    video_ffmpeg_path: str = "ffmpeg"

    elevenlabs_api_key: str = ""
    elevenlabs_voice_id_default: str = ""
    elevenlabs_api_base: str = "https://api.elevenlabs.io"


@lru_cache
def get_settings() -> Settings:
    return Settings()
