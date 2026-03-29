from pathlib import Path
from typing import Any

from .base import LLMProvider


class ZhipuProvider(LLMProvider):
    async def generate_text(self, *, system: str, user: str, temperature: float = 0.2) -> str:
        return f"[zhipu] {user}"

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
        return {"provider": "zhipu", "schema": schema, "title": "Draft", "content": user}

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
        return {
            "provider": "zhipu",
            "url": None,
            "prompt": prompt,
            "size": size,
            "quality": quality,
            "reference_image_count": len(image_paths or []),
            "reference_image_urls": list(image_urls or []),
            "model": model,
        }
