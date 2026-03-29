from app.core.config import get_settings
from .openai_provider import OpenAIProvider
from .zhipu_provider import ZhipuProvider


def get_llm_provider() -> OpenAIProvider | ZhipuProvider:
    settings = get_settings()
    if settings.default_llm_provider.lower() == "zhipu":
        return ZhipuProvider()
    return OpenAIProvider()
