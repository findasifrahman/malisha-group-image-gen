from __future__ import annotations

from pathlib import Path
from typing import Any

from app.providers.base import LLMProvider
from app.providers.factory import get_llm_provider


class ProviderService:
    def __init__(self, provider: LLMProvider | None = None) -> None:
        self._provider = provider or get_llm_provider()

    async def generate_text(self, *, system: str, user: str, temperature: float = 0.2) -> str:
        return await self._provider.generate_text(system=system, user=user, temperature=temperature)

    async def generate_structured_json(self, *, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        return await self._provider.generate_structured_json(system=system, user=user, schema=schema)

    async def generate_image(
        self,
        *,
        prompt: str,
        size: str = "1024x1024",
        quality: str | None = None,
        image_paths: list[Path] | None = None,
        image_urls: list[str] | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        return await self._provider.generate_image(
            prompt=prompt,
            size=size,
            quality=quality,
            image_paths=image_paths,
            image_urls=image_urls,
            model=model,
        )

    async def embeddings(self, *, text: str) -> list[float]:
        return await self._provider.embeddings(text=text)
