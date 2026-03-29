import base64
import mimetypes
import logging
from pathlib import Path
from typing import Any

import httpx

from app.core.config import get_settings

from .base import LLMProvider

logger = logging.getLogger(__name__)


class OpenAIProvider(LLMProvider):
    async def generate_text(self, *, system: str, user: str, temperature: float = 0.2) -> str:
        return f"[openai] {user}"

    async def generate_structured_json(self, *, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        job_type = schema.get("job_type", "generic")
        if job_type == "poster":
            return {
                "title": "Draft Poster",
                "subtitle": "Auto-generated concept",
                "audience": "General audience",
                "brand_id": schema.get("brand_id", "unknown"),
                "format": "poster",
                "size": "1536x1024",
                "requested_size": "1536x1024",
                "layout": {"template_id": "poster-square-basic", "sections": [{"id": "headline", "type": "headline", "order": 1, "text": user}]},
                "content_blocks": [{"block_type": "headline", "text": user, "priority": 1}],
                "visual_style": {"palette": ["#111111", "#FFFFFF"], "typography": {}, "image_style": "minimal"},
                "cta": "Learn more",
                "notes": [],
            }
        if job_type == "poster_prompt_optimizer":
            base = user if isinstance(user, str) else str(user)
            return {
                "optimized_image_prompt": (
                    "Premium marketing hero artwork with cinematic depth, rich materials, strong natural lighting, and elegant negative space. "
                    f"Brief context: {base}. "
                    "Use the brand palette as inspiration, not a monochrome restriction. "
                    "Keep the top-left corner calm and uncluttered with no visible text, symbols, badges, logos, or decoration. "
                    "Keep the bottom-left corner calm and uncluttered with no visible text, symbols, badges, QR-like patterns, or decoration. "
                    "Those corners are reserved for deterministic overlays inserted later, so do not invent any logo mark, QR, monogram, or placeholder there. "
                    "Keep the center composition premium, balanced, and uncluttered. "
                    "Add a clean, right-aligned contact footer in the bottom-right area with the brand name, phone number, and website; include the address on a second line when available. "
                    "Avoid poster typography, CTA ribbons, badges, logos, QR codes, and top-edge text."
                ),
                "optimized_negative_prompt": (
                    "no QR code, no fake logo, no watermarks, no extra text blocks, no boxed placeholders, "
                    "no awkward empty stickers, no poster typography, no CTA ribbon, no circular badge, "
                    "no top-edge text, no hex color text, no coordinate text, no placeholder labels, "
                    "no visible text in top-left zone, no visible text in bottom-left zone, no text in logo or QR zones"
                ),
                "footer_text": "brand defaults",
                "inferred_title": "Campaign Poster",
                "inferred_subtitle": "Premium campaign brief",
                "campaign_notes": [
                    "Premium campaign hero artwork only.",
                    "Keep the top-left logo zone empty and the bottom-left QR zone empty.",
                ],
                "requested_size": "1536x1024",
                "quality_mode": "standard",
            }
        if job_type == "ppt":
            return {
                "title": "Draft Deck",
                "brand_id": schema.get("brand_id", "unknown"),
                "language": "en",
                "audience": "General audience",
                "slide_count": 3,
                "theme": {"template_id": "ppt-basic", "colors": ["#111111", "#FFFFFF"], "fonts": {}},
                "slides": [
                    {"slide_number": 1, "layout_type": "title", "title": "Overview", "blocks": [{"type": "text", "content": {"text": user}}]},
                    {"slide_number": 2, "layout_type": "solution", "title": "Core Points", "blocks": [{"type": "bullet_list", "content": {"items": [user]}}]},
                    {"slide_number": 3, "layout_type": "closing", "title": "Next Step", "blocks": [{"type": "text", "content": {"text": "Proceed with approval"}}]},
                ],
            }
        if job_type == "article":
            return {
                "title": "Draft Article",
                "thesis": user,
                "outline": [{"heading": "Introduction", "points": [user]}],
                "claims": [],
                "citations": [],
            }
        if job_type == "script":
            return {
                "title": "Draft Script",
                "audience": "General audience",
                "goal": user,
                "sections": [{"scene_id": "scene-1", "purpose": "Intro", "dialogue": [{"speaker": "Narrator", "text": user}]}],
            }
        if job_type == "video":
            return {
                "title": "Draft Video",
                "brand_id": schema.get("brand_id", "unknown"),
                "aspect_ratio": "16:9",
                "target_duration_seconds": 18,
                "voiceover": {"provider": "elevenlabs", "voice": "default", "script": user, "pace": "normal"},
                "scenes": [
                    {"scene_id": "scene-1", "duration_seconds": 5, "visuals": [{"type": "text", "text": user[:80]}], "caption": "Opening hook"},
                    {"scene_id": "scene-2", "duration_seconds": 6, "visuals": [{"type": "text", "text": "Core benefit"}], "caption": "Key value proposition"},
                    {"scene_id": "scene-3", "duration_seconds": 4, "visuals": [{"type": "text", "text": "Call to action"}], "caption": "CTA"},
                ],
                "cta": "Book a consultation",
            }
        if job_type == "research_query_plan":
            return {
                "topic": user,
                "queries": [
                    user,
                    f"{user} statistics",
                    f"{user} examples",
                    f"{user} best practices",
                ],
                "max_results_per_query": 4,
                "focus": "evidence-backed research",
                "output_types": ["summary", "article", "speech"],
            }
        return {"provider": "openai", "schema": schema, "title": "Draft", "content": user}

    async def generate_image(
        self,
        *,
        prompt: str,
        size: str = "1536x1024",
        quality: str | None = None,
        image_paths: list[Path] | None = None,
        image_urls: list[str] | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        settings = get_settings()
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is required for image generation")

        model = (model or settings.openai_image_model).strip() or "gpt-image-1.5"
        if model.startswith("gpt-image") and not quality:
            quality = "medium"

        async with httpx.AsyncClient(base_url=f"{settings.openai_base_url.rstrip('/')}/", timeout=180) as client:
            headers = {"Authorization": f"Bearer {settings.openai_api_key.strip()}"}
            response = None
            reference_files: list[tuple[str, tuple[str, bytes, str]]] = []
            for path in image_paths or []:
                if not isinstance(path, Path) or not path.exists():
                    continue
                mime_type = mimetypes.guess_type(path.name)[0] or "image/png"
                reference_files.append(("image", (path.name, path.read_bytes(), mime_type)))
            if reference_files:
                data: dict[str, Any] = {"model": model, "prompt": prompt, "size": size}
                if quality:
                    data["quality"] = quality
                response = await client.post("images/edits", data=data, files=reference_files, headers=headers)
            else:
                payload: dict[str, Any] = {
                    "model": model,
                    "prompt": prompt,
                    "size": size,
                }
                if model.startswith("gpt-image") or model.startswith("chatgpt-image"):
                    payload["background"] = "auto"
                    if quality:
                        payload["quality"] = quality
                else:
                    payload["response_format"] = "b64_json"
                response = await client.post("images/generations", json=payload, headers={**headers, "Content-Type": "application/json"})
            if response.status_code >= 400:
                error_text = response.text
                logger.warning(
                    "OpenAI image generation failed status=%s model=%s size=%s quality=%s body=%s",
                    response.status_code,
                    model,
                    size,
                    quality,
                    error_text[:1000],
                )
                if quality:
                    fallback_payload = {"model": model, "prompt": prompt, "size": size}
                    if model.startswith("gpt-image") or model.startswith("chatgpt-image"):
                        fallback_payload["background"] = "auto"
                    fallback_response = await client.post("images/generations", json=fallback_payload, headers={**headers, "Content-Type": "application/json"})
                    if fallback_response.status_code >= 400:
                        fallback_text = fallback_response.text
                        logger.warning(
                            "OpenAI image fallback failed status=%s model=%s size=%s body=%s",
                            fallback_response.status_code,
                            model,
                            size,
                            fallback_text[:1000],
                        )
                        fallback_response.raise_for_status()
                    response = fallback_response
                else:
                    response.raise_for_status()
        data = response.json()
        items = data.get("data") or []
        if not items:
            raise RuntimeError("OpenAI image generation returned no image data")
        image_item = items[0]
        b64_json = image_item.get("b64_json")
        if not b64_json and image_item.get("url"):
            async with httpx.AsyncClient(timeout=180) as client:
                image_response = await client.get(str(image_item["url"]))
                image_response.raise_for_status()
                b64_json = base64.b64encode(image_response.content).decode("utf-8")
        if not b64_json:
            raise RuntimeError("OpenAI image generation did not include image bytes")
        return {
            "provider": "openai",
            "model": model,
            "prompt": prompt,
            "size": size,
            "b64_json": b64_json,
            "revised_prompt": image_item.get("revised_prompt"),
            "response": data,
            "reference_image_count": len(image_paths or []),
            "reference_image_urls": list(image_urls or []),
        }
