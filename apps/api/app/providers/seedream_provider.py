from __future__ import annotations

import asyncio
import base64
import logging
from pathlib import Path
from typing import Any

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class SeedreamProvider:
    async def generate_image(
        self,
        *,
        prompt: str,
        size: str = "16:9",
        resolution: str = "2K",
        n: int = 1,
        optimize_mode: str = "standard",
        image_urls: list[str] | None = None,
        image_paths: list[Path] | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        settings = get_settings()
        token = settings.apimart_seedream_4_5_api.strip()
        if not token:
            raise RuntimeError("APIMART_SEEDREAM_4_5_API is required for Seedream image generation")

        model = (model or settings.apimart_seedream_4_5_model).strip() or "doubao-seedance-4-5"
        base_url = settings.apimart_base_url.rstrip("/")
        payload: dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "size": size,
            "resolution": resolution,
            "n": max(1, int(n)),
            "optimize_prompt_options": {"mode": optimize_mode or "standard"},
        }
        if image_urls:
            payload["image_urls"] = [str(url) for url in image_urls if str(url).strip()]
        elif image_paths:
            logger.warning("Seedream received %s local reference images, but it expects public image URLs; ignoring local paths", len(image_paths))

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(base_url=f"{base_url}/", timeout=180) as client:
            response = await client.post("images/generations", json=payload, headers=headers)
            if response.status_code >= 400:
                logger.warning(
                    "Seedream image generation failed status=%s model=%s size=%s resolution=%s body=%s",
                    response.status_code,
                    model,
                    size,
                    resolution,
                    response.text[:1000],
                )
                response.raise_for_status()

            data = response.json()
            task_id = ((data.get("data") or [{}])[0]).get("task_id")
            if not task_id:
                raise RuntimeError(f"Seedream image generation returned no task_id: {data}")

            task_result = await self._poll_task(client, headers=headers, task_id=str(task_id))
            result = task_result.get("result") or {}
            images = result.get("images") or []
            if not images:
                raise RuntimeError(f"Seedream task completed without images: {task_result}")

            image_item = images[0] if isinstance(images, list) else {}
            image_urls_result = image_item.get("url") if isinstance(image_item, dict) else None
            image_url = None
            if isinstance(image_urls_result, list) and image_urls_result:
                image_url = str(image_urls_result[0])
            elif isinstance(image_urls_result, str):
                image_url = image_urls_result
            if not image_url:
                raise RuntimeError(f"Seedream task completed without an image URL: {task_result}")

            image_response = await client.get(image_url)
            image_response.raise_for_status()
            b64_json = base64.b64encode(image_response.content).decode("utf-8")
            return {
                "provider": "seedream",
                "model": model,
                "prompt": prompt,
                "size": size,
                "resolution": resolution,
                "task_id": str(task_id),
                "task_status": task_result.get("status"),
                "b64_json": b64_json,
                "generated_url": image_url,
                "response": data,
                "task_result": task_result,
                "reference_image_urls": list(image_urls or []),
            }

    async def _poll_task(self, client: httpx.AsyncClient, *, headers: dict[str, str], task_id: str) -> dict[str, Any]:
        settings = get_settings()
        timeout_seconds = max(60, settings.research_fetch_timeout_seconds * 2)
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        while True:
            response = await client.get(f"tasks/{task_id}", params={"language": "en"}, headers=headers)
            if response.status_code >= 400:
                logger.warning(
                    "Seedream task status failed status=%s task_id=%s body=%s",
                    response.status_code,
                    task_id,
                    response.text[:1000],
                )
                response.raise_for_status()
            data = response.json().get("data") or {}
            status = str(data.get("status") or "").lower()
            if status in {"completed", "failed", "cancelled"}:
                if status != "completed":
                    raise RuntimeError(f"Seedream task ended with status={status}: {data}")
                return data
            if asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError(f"Seedream task timed out waiting for completion: {task_id}")
            await asyncio.sleep(5)
