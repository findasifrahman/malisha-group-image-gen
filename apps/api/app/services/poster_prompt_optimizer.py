from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.services.providers import ProviderService


@dataclass(slots=True)
class PosterPromptOptimizationResult:
    optimized_image_prompt: str
    optimized_negative_prompt: str
    footer_text: str | None
    inferred_title: str
    inferred_subtitle: str | None
    campaign_notes: list[str]
    requested_size: str
    quality_mode: str


def _clean_whitespace(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "")).strip()


def _normalize_prompt_text(text: str) -> str:
    cleaned = _clean_whitespace(text)
    cleaned = re.sub(r"\bjeep\b", "keep", cleaned, flags=re.I)
    cleaned = re.sub(r"\bproce\b", "price", cleaned, flags=re.I)
    cleaned = re.sub(r"\bcolor code\s*[:=]?\s*#[0-9A-Fa-f]{3,8}\b", "brand color", cleaned, flags=re.I)
    cleaned = re.sub(r"(?<![A-Za-z0-9])#(?:[0-9A-Fa-f]{3,8})(?![A-Za-z0-9])", "brand color", cleaned)
    return _clean_whitespace(cleaned)


def _color_reference(value: str | None, label: str) -> str:
    if not value:
        return "brand palette"
    if re.fullmatch(r"#?[0-9A-Fa-f]{3,8}", value.strip()):
        return f"{label} brand color"
    return value.strip()


def _title_from_prompt(prompt: str, brand_name: str) -> str:
    stopwords = {
        "a",
        "an",
        "and",
        "apply",
        "at",
        "about",
        "build",
        "create",
        "design",
        "depicting",
        "for",
        "from",
        "in",
        "make",
        "of",
        "on",
        "please",
        "show",
        "showing",
        "text",
        "the",
        "to",
        "upcoming",
        "use",
        "with",
        "write",
        "poster",
        "infographic",
        "infograph",
        "announcement",
        "session",
        "image",
        "picture",
        "banner",
        "flyer",
    }
    cleaned = re.sub(r"[^A-Za-z0-9\s-]+", " ", prompt)
    words = [word for word in re.split(r"\s+", cleaned) if word and word.lower() not in stopwords]
    candidate = " ".join(words[:8]).strip()
    if not candidate:
        return f"{brand_name} campaign"
    return candidate[:72].rstrip()


def _subject_guidance(prompt: str) -> list[str]:
    lowered = prompt.lower()
    guidance: list[str] = []
    if any(term in lowered for term in ("canton fair", "cantonfair")):
        guidance.append("Use a Guangzhou / Canton Fair 2026 atmosphere with trade-fair energy, not a vehicle-focused scene.")
    if any(term in lowered for term in ("china", "guangzhou", "fair")):
        guidance.append("Keep the setting grounded in China with strong location cues, architecture, or exhibition context.")
    if any(term in lowered for term in ("buffet", "restaurant", "food", "menu", "dish", "cuisine", "meal")):
        guidance.append("Use premium restaurant food photography or plated dining imagery rather than unrelated vehicles or props.")
    if any(term in lowered for term in ("education", "scholarship", "admission", "campus", "student", "exam")):
        guidance.append("Use an education campaign atmosphere with polished academic visuals and a premium editorial finish.")
    if any(term in lowered for term in ("poster", "flyer", "infograph", "infographic")):
        guidance.append("Treat the result as campaign artwork, not a text-heavy brochure.")
    guidance.append("Do not introduce unrelated vehicles, cars, jeeps, trucks, or transport props unless the prompt explicitly asks for them.")
    return guidance


def _extract_phone(text: str) -> str | None:
    match = re.search(r"(\+?\d[\d\s().-]{7,}\d)", text)
    return _clean_whitespace(match.group(1)) if match else None


def _extract_website(text: str) -> str | None:
    match = re.search(r"(https?://[^\s,;]+|www\.[^\s,;]+)", text, flags=re.I)
    return _clean_whitespace(match.group(1)) if match else None


def _extract_address_hint(text: str) -> str | None:
    pattern = r"(?:address|located at|location)[:\s]+([A-Za-z0-9,.\- /]{8,120})"
    match = re.search(pattern, text, flags=re.I)
    return _clean_whitespace(match.group(1)) if match else None


def _footer_text(
    *,
    brand_name: str,
    website: str | None,
    phone: str | None,
    address: str | None,
    email: str | None,
) -> str:
    parts = [brand_name]
    for value in (phone, email, website):
        if value:
            parts.append(value)
    line_one = " | ".join(parts)
    if address:
        return f"{line_one}\n{address}"
    return line_one


class PosterPromptOptimizer:
    def __init__(self, provider: ProviderService | None = None) -> None:
        self.provider = provider or ProviderService()

    async def optimize(
        self,
        *,
        raw_prompt: str,
        brand_name: str,
        brand_voice: str | None,
        primary_color: str | None,
        secondary_color: str | None,
        phone: str | None,
        address: str | None,
        website: str | None,
        poster_size: str,
        overlay_zone_config: dict[str, Any],
        email: str | None = None,
        use_db_contact_defaults: bool = True,
        quality_mode: str = "standard",
        multi_brand_mode: bool = False,
    ) -> PosterPromptOptimizationResult:
        raw_prompt = _normalize_prompt_text(raw_prompt)
        explicit_phone = _extract_phone(raw_prompt)
        explicit_website = _extract_website(raw_prompt)
        explicit_address = _extract_address_hint(raw_prompt)
        resolved_phone = explicit_phone or phone
        resolved_website = explicit_website or website
        resolved_address = explicit_address or address
        contact_footer = _footer_text(
            brand_name=brand_name,
            website=resolved_website if use_db_contact_defaults or explicit_website else explicit_website,
            phone=resolved_phone if use_db_contact_defaults or explicit_phone else explicit_phone,
            address=None if multi_brand_mode else (resolved_address if use_db_contact_defaults or explicit_address else explicit_address),
            email=email if use_db_contact_defaults else None,
        )
        system = (
            "You rewrite casual marketing chat prompts into premium image-generation briefs. "
            "Preserve intent, enrich with brand tone, and keep overlay zones calm."
        )
        user = {
            "raw_prompt": raw_prompt,
            "brand_name": brand_name,
            "brand_voice": brand_voice,
            "primary_color": _color_reference(primary_color, "primary"),
            "secondary_color": _color_reference(secondary_color, "secondary"),
            "poster_size": poster_size,
            "overlay_zone_config": overlay_zone_config,
            "contact_defaults": {
                "phone": phone,
                "address": address,
                "website": website,
                "email": email,
            },
            "use_db_contact_defaults": use_db_contact_defaults,
            "multi_brand_mode": multi_brand_mode,
            "quality_mode": quality_mode,
            "subject_guidance": _subject_guidance(raw_prompt),
        }
        schema = {
            "job_type": "poster_prompt_optimizer",
            "fields": [
                "optimized_image_prompt",
                "optimized_negative_prompt",
                "footer_text",
                "inferred_title",
                "inferred_subtitle",
                "campaign_notes",
                "requested_size",
                "quality_mode",
            ],
        }
        optimized: dict[str, Any] = {}
        try:
            optimized = await self.provider.generate_structured_json(system=system, user=str(user), schema=schema)
        except Exception:
            optimized = {}

        inferred_title = _clean_whitespace(str(optimized.get("inferred_title") or _title_from_prompt(raw_prompt, brand_name)))
        inferred_subtitle = _clean_whitespace(str(optimized.get("inferred_subtitle") or "")) or None
        optimized_prompt = _clean_whitespace(str(optimized.get("optimized_image_prompt") or ""))
        prompt_is_echo = optimized_prompt.lower() == raw_prompt.lower().strip()
        if not optimized_prompt or optimized_prompt.startswith("{") or "raw_prompt" in optimized_prompt or prompt_is_echo or len(optimized_prompt) < 120:
            primary_color_ref = _color_reference(primary_color, "primary")
            secondary_color_ref = _color_reference(secondary_color, "secondary")
            subject_guidance = " ".join(f"{item}" for item in _subject_guidance(raw_prompt))
            optimized_prompt = (
                "Premium social media campaign visual. "
                f"Campaign brief: {raw_prompt.strip()}. "
                "Create premium campaign hero artwork only, not a final poster. "
                "Use the brand palette as inspiration, not as a hard monochrome restriction. "
                f"Primary color inspiration: {primary_color_ref}. "
                f"Secondary color inspiration: {secondary_color_ref}. "
                "Include rich secondary and tertiary accent colors, natural lighting, depth, materials, and atmosphere. "
                "Reserve calm negative space near the corners for later deterministic overlays. "
                "Those corners should stay uncluttered and free of marks, emblems, stickers, badges, symbols, or placeholder text. "
                f"{subject_guidance} "
                "Keep the center composition premium and balanced. "
                "Avoid placing important objects, faces, or text near overlay zones. "
                "Add a clean, right-aligned contact footer in the bottom-right area with the brand name, phone number, and website; include the address on a second line when available. "
                "Do not add random text, poster typography, QR code, logo, badges, or CTA ribbons."
            )
        optimized_negative = _clean_whitespace(str(optimized.get("optimized_negative_prompt") or ""))
        if not optimized_negative or optimized_negative.startswith("{") or len(optimized_negative) < 60:
            optimized_negative = (
                "no QR code, no fake logo, no watermarks, "
                "no extra text blocks, no boxed placeholders, no awkward empty stickers, "
                "no poster typography, no CTA ribbon, no circular badge, no top-edge text, no hex color text, "
                "no coordinate text, no placeholder labels, no visible text in top-left zone, no visible text in bottom-left zone, "
                "no text in logo or QR zones"
            )
        optimized_prompt = re.sub(r"(?<![A-Za-z0-9])#(?:[0-9A-Fa-f]{3,8})(?![A-Za-z0-9])", "brand color", optimized_prompt)
        optimized_prompt = re.sub(r"\b(?:hex|color code)\s*[:=]?\s*brand color\b", "brand color", optimized_prompt, flags=re.I)
        optimized_prompt = _clean_whitespace(optimized_prompt)
        campaign_notes = [str(item).strip() for item in (optimized.get("campaign_notes") or []) if str(item).strip()]
        if not campaign_notes:
            campaign_notes = [
                "Keep the hero image premium and visually rich.",
                "Keep the top-left logo zone empty and the bottom-left QR zone empty.",
            ]
        requested_size = str(optimized.get("requested_size") or poster_size or "1024x1024")
        resolved_quality = str(optimized.get("quality_mode") or quality_mode or "premium")
        if resolved_quality not in {"standard", "premium", "luxury"}:
            resolved_quality = quality_mode or "standard"
        raw_footer = _clean_whitespace(str(optimized.get("footer_text") or ""))
        if not raw_footer or raw_footer.lower() in {"brand defaults", "default", "none", "null"}:
            raw_footer = contact_footer
        footer_text = _clean_whitespace(str(raw_footer)) or None
        return PosterPromptOptimizationResult(
            optimized_image_prompt=optimized_prompt,
            optimized_negative_prompt=optimized_negative,
            footer_text=footer_text,
            inferred_title=inferred_title,
            inferred_subtitle=inferred_subtitle,
            campaign_notes=campaign_notes,
            requested_size=requested_size,
            quality_mode=resolved_quality,
        )


__all__ = ["PosterPromptOptimizationResult", "PosterPromptOptimizer"]
