from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


class LLMProvider(ABC):
    @abstractmethod
    async def generate_text(self, *, system: str, user: str, temperature: float = 0.2) -> str:
        raise NotImplementedError

    @abstractmethod
    async def generate_structured_json(self, *, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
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
        raise NotImplementedError

    async def embeddings(self, *, text: str) -> list[float]:
        return []
