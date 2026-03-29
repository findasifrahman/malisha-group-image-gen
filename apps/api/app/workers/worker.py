from __future__ import annotations

import base64
import asyncio
import json
import logging
import mimetypes
import re
import tempfile
from pathlib import Path
from uuid import UUID

import httpx
from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageStat
from redis.asyncio import Redis
from sqlalchemy import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_settings
from app.core.database import async_session
from app.core.logging import configure_logging
from app.core.queue import RedisQueue
from app.models import Brand, BrandAsset, GenerationJob, MessageAttachment
from app.schemas.llm import PPTPlan, PosterOverlayZones, PosterPlan
from app.schemas.llm import VideoStoryboardPlan
from app.services.artifacts import ArtifactService
from app.services.asset_resolution import resolve_brand_overlay_assets
from app.services.generation import GenerationService
from app.services.ppt_renderer import PPTRenderer
from app.services.poster_prompt_optimizer import PosterPromptOptimizationResult, PosterPromptOptimizer
from app.services.poster_renderer import PosterRenderer, _load_template, build_poster_overlay_zones
from app.services.storage import ArtifactStorageService
from app.services.video_renderer import VideoRenderer
from app.services.research import ResearchService
from app.services.research_engine import ResearchEngine
from app.providers.openai_provider import OpenAIProvider
from app.providers.seedream_provider import SeedreamProvider
from app.services.providers import ProviderService

logger = logging.getLogger(__name__)


async def _load_job(session: AsyncSession, job_id: UUID) -> GenerationJob | None:
    return (await session.exec(select(GenerationJob).where(GenerationJob.id == job_id))).scalars().first()


def _artifact_version_number(previous_version) -> int:
    return (previous_version.version_number + 1) if previous_version else 1


def _poster_image_size(size_value: str | None) -> str:
    value = (size_value or "").lower()
    if value in {"square", "1:1"}:
        return "1024x1024"
    if "1024x1024" in value or value.endswith("1:1"):
        return "1024x1024"
    if "1536x1024" in value or value.endswith("16:9"):
        return "1536x1024"
    if "1024x1536" in value or value.endswith("9:16"):
        return "1024x1536"
    return "1024x1024"


def _poster_template_for_size(size_value: str | None, explicit_template_id: str | None = None) -> str:
    explicit = (explicit_template_id or "").strip()
    value = (size_value or "").lower()
    if "1024x1024" in value or value.endswith("1:1") or value == "square":
        if explicit and "square" in explicit.lower():
            return explicit
        return "poster-square-basic"
    if explicit:
        return explicit
    return "poster-basic"


def _poster_quality_profile(mode: str | None) -> dict[str, str]:
    mode_value = (mode or "standard").strip().lower()
    mapping = {
        "standard": {"quality": "low", "prompt_prefix": "clean commercial hero art, moderate detail"},
        "premium": {"quality": "medium", "prompt_prefix": "premium social media campaign visual, polished commercial depth"},
        "luxury": {"quality": "high", "prompt_prefix": "luxury campaign hero image, cinematic, high detail, editorial finish"},
    }
    return mapping.get(mode_value, mapping["premium"]) | {"mode": mode_value}


def _normalize_aspect_ratio(value: str | None) -> str:
    ratio = (value or "").strip().lower()
    if not ratio:
        return "16:9"
    aliases = {
        "square": "1:1",
        "1x1": "1:1",
        "landscape": "16:9",
        "widescreen": "16:9",
        "portrait": "9:16",
        "vertical": "9:16",
        "ultra-wide": "21:9",
        "ultrawide": "21:9",
        "ultra-tall": "9:21",
        "ultratall": "9:21",
    }
    if ratio in aliases:
        return aliases[ratio]
    if "x" in ratio and ":" not in ratio:
        left, right = ratio.split("x", 1)
        if left.isdigit() and right.isdigit() and int(left) == int(right):
            return "1:1"
    if ":" in ratio:
        left, right = ratio.split(":", 1)
        if left.isdigit() and right.isdigit():
            return f"{int(left)}:{int(right)}"
    return ratio


def _ratio_from_size_value(size_value: str | None) -> str | None:
    value = (size_value or "").strip().lower()
    if not value or "x" not in value:
        return None
    try:
        width, height = [max(1, int(part)) for part in value.split("x", 1)]
    except ValueError:
        return None
    known = [
        ((1, 1), "1:1"),
        ((16, 9), "16:9"),
        ((9, 16), "9:16"),
        ((4, 3), "4:3"),
        ((3, 4), "3:4"),
        ((3, 2), "3:2"),
        ((2, 3), "2:3"),
        ((21, 9), "21:9"),
        ((9, 21), "9:21"),
    ]
    for (left, right), label in known:
        expected = left / right
        actual = width / height
        if abs(actual - expected) / expected < 0.06:
            return label
    return "1:1" if width == height else "16:9" if width >= height else "9:16"


def _seedream_canvas_size(aspect_ratio: str | None, resolution: str | None) -> str:
    ratio = _normalize_aspect_ratio(aspect_ratio)
    res = (resolution or "2K").strip().upper()
    if res not in {"2K", "4K"}:
        res = "2K"
    seedream_sizes = {
        "1:1": {"2K": "2048x2048", "4K": "4096x4096"},
        "16:9": {"2K": "2560x1440", "4K": "5404x3040"},
        "9:16": {"2K": "1440x2560", "4K": "3040x5404"},
        "4:3": {"2K": "2304x1728", "4K": "4608x3456"},
        "3:4": {"2K": "1728x2304", "4K": "3456x4608"},
        "3:2": {"2K": "2432x1620", "4K": "4864x3240"},
        "2:3": {"2K": "1620x2432", "4K": "3240x4864"},
        "21:9": {"2K": "2560x1100", "4K": "5404x2316"},
        "9:21": {"2K": "1100x2560", "4K": "2316x5404"},
    }
    if ratio in seedream_sizes:
        return seedream_sizes[ratio][res]
    if ratio == "1:1":
        return seedream_sizes["1:1"][res]
    try:
        left, right = [max(1, int(part)) for part in ratio.split(":", 1)]
    except Exception:  # noqa: BLE001
        left, right = 16, 9
    base = 2048 if res == "2K" else 4096
    if left >= right:
        width = base
        height = int(round(base * (right / left)))
    else:
        height = base
        width = int(round(base * (left / right)))
    width = max(512, width - width % 2)
    height = max(512, height - height % 2)
    return f"{width}x{height}"


def _seedream_resolution_from_size(size_value: str | None) -> str:
    value = (size_value or "").strip().lower()
    if value in {"4096x4096", "5404x3040", "3040x5404", "4608x3456", "3456x4608", "4864x3240", "3240x4864", "2316x5404", "5404x2316"}:
        return "4K"
    return "2K"


def _template_for_aspect_ratio(aspect_ratio: str | None, explicit_template_id: str | None = None) -> str:
    explicit = (explicit_template_id or "").strip()
    ratio = _normalize_aspect_ratio(aspect_ratio)
    if ratio == "1:1":
        if explicit and "square" in explicit.lower():
            return explicit
        return "poster-square-basic"
    if ratio in {"9:16", "3:4", "2:3", "9:21"}:
        if explicit and any(token in explicit.lower() for token in ("basic", "portrait")):
            return explicit
        return "poster-basic"
    if explicit and any(token in explicit.lower() for token in ("wide", "landscape")):
        return explicit
    return "poster-wide-basic"


def _image_model_choice(input_json: dict[str, object], settings) -> str:
    requested = str(input_json.get("image_model") or "").strip().lower()
    if requested in {"seedream_4.5", "seedream-4.5", "seedream", "doubao-seedance-4-5"}:
        return "seedream"
    if requested in {"gpt-image-1.5", "gpt-image", "chatgpt-image-latest", "openai", "gpt"}:
        return "openai"
    return "seedream" if settings.primary_image_generation_model_seedream_4_5 else "openai"


async def _detect_related_brands(session: AsyncSession, prompt_text: str, primary_brand: Brand) -> list[Brand]:
    lowered = prompt_text.lower()
    brands = (await session.exec(select(Brand))).scalars().all()
    matched: list[Brand] = [primary_brand]
    for brand in brands:
        if brand.id == primary_brand.id:
            continue
        slug = str(brand.slug or "").strip().lower()
        name = str(brand.name or "").strip().lower()
        if slug and slug in lowered or name and name in lowered:
            matched.append(brand)
    return matched


def _strip_other_brand_mentions(prompt_text: str, *, primary_brand: Brand, brands: list[Brand]) -> str:
    cleaned = prompt_text
    primary_name = str(primary_brand.name or "").strip()
    primary_slug = str(primary_brand.slug or "").strip()
    tokens: set[str] = set()
    for brand in brands:
        if brand.id == primary_brand.id:
            continue
        for candidate in (brand.name, brand.slug, brand.logo_placeholder):
            token = str(candidate or "").strip()
            if len(token) >= 3 and token.lower() not in {primary_name.lower(), primary_slug.lower()}:
                tokens.add(token)
    for token in sorted(tokens, key=len, reverse=True):
        cleaned = re.sub(
            rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])",
            primary_name or "the brand",
            cleaned,
            flags=re.I,
        )
    return _normalize_prompt_text(cleaned)


def _fit_zone(zone: dict[str, float], size: tuple[int, int]) -> tuple[int, int, int, int]:
    width, height = size
    x = int(round(float(zone.get("x", 0.0)) * width))
    y = int(round(float(zone.get("y", 0.0)) * height))
    w = int(round(float(zone.get("w", 0.0)) * width))
    h = int(round(float(zone.get("h", 0.0)) * height))
    return x, y, x + w, y + h


def _zone_noise_level(image_path: str, zone: dict[str, float]) -> float:
    try:
        with Image.open(image_path) as image:
            region = image.convert("RGB").crop(_fit_zone(zone, image.size)).convert("L")
            stat = ImageStat.Stat(region)
            return float(stat.stddev[0] if stat.stddev else 0.0)
    except Exception:  # noqa: BLE001
        return 0.0


def _overlay_zone_config(template_id: str, template: dict[str, object], canvas_size: tuple[int, int]) -> PosterOverlayZones:
    zones = build_poster_overlay_zones(template, canvas_size)
    return PosterOverlayZones.model_validate(zones)


async def _resolve_attachment_reference_images(
    session: AsyncSession,
    *,
    attachment_ids: list[UUID],
) -> tuple[list[str], list[Path], list[Path]]:
    if not attachment_ids:
        return [], [], []

    storage = ArtifactStorageService()
    stmt = select(MessageAttachment).where(MessageAttachment.id.in_(attachment_ids))
    attachments = list((await session.exec(stmt)).scalars().all())

    reference_urls: list[str] = []
    reference_paths: list[Path] = []
    temp_paths: list[Path] = []

    for attachment in attachments:
        url = str(attachment.public_url or attachment.thumbnail_url or "").strip()
        if url:
            reference_urls.append(url)
        suffix = Path(attachment.file_name or "attachment.png").suffix or ".png"
        local_path: Path | None = None
        try:
            if storage.enabled and attachment.storage_bucket and attachment.storage_object_key:
                local_path = await storage.download_to_tempfile(
                    bucket=attachment.storage_bucket,
                    object_key=attachment.storage_object_key,
                    suffix=suffix,
                )
            elif url:
                with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
                    local_path = Path(temp_file.name)
                async with httpx.AsyncClient(timeout=60) as client:
                    response = await client.get(url)
                    response.raise_for_status()
                    local_path.write_bytes(response.content)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "failed to resolve attachment reference image attachment_id=%s url=%s error=%s",
                attachment.id,
                url or attachment.storage_object_key,
                exc,
            )
            local_path = None
        if local_path is not None and local_path.exists():
            reference_paths.append(local_path)
            temp_paths.append(local_path)

    return reference_urls, reference_paths, temp_paths


async def _stage_reference_images_for_seedream(
    storage: ArtifactStorageService,
    *,
    reference_paths: list[Path],
    artifact_id: str,
    version_number: int,
) -> tuple[list[str], list[str]]:
    staged_urls: list[str] = []
    staged_keys: list[str] = []
    if not reference_paths:
        return staged_urls, staged_keys

    for index, source_path in enumerate(reference_paths, start=1):
        if not source_path.exists():
            continue
        object_key = storage.build_object_key(
            artifact_id=f"{artifact_id}/seedream-reference",
            version_number=version_number,
            filename=f"{index:02d}-{source_path.name}",
            prefix="attachments",
        )
        uploaded = await storage.upload_file(
            local_path=source_path,
            bucket=storage.bucket_assets,
            object_key=object_key,
            content_type=None,
        )
        if uploaded.public_url:
            staged_urls.append(uploaded.public_url)
            staged_keys.append(uploaded.object_key)
    return staged_urls, staged_keys


def _normalize_prompt_text(text: str) -> str:
    cleaned = str(text or "").strip()
    cleaned = re.sub(r"\bjeep\b", "keep", cleaned, flags=re.I)
    cleaned = re.sub(r"\bproce\b", "price", cleaned, flags=re.I)
    cleaned = re.sub(r"(?<![A-Za-z0-9])#(?:[0-9A-Fa-f]{3,8})(?![A-Za-z0-9])", "brand color", cleaned)
    return " ".join(cleaned.split())


def _subject_guidance(prompt: str) -> list[str]:
    lowered = prompt.lower()
    guidance: list[str] = []
    if any(term in lowered for term in ("canton fair", "cantonfair")):
        guidance.append("Use a Guangzhou / Canton Fair 2026 atmosphere with trade-fair energy, not a vehicle-focused scene.")
    if any(term in lowered for term in ("china", "guangzhou", "fair")):
        guidance.append("Keep the setting grounded in China with architecture, exhibition context, or city cues.")
    if any(term in lowered for term in ("buffet", "restaurant", "food", "menu", "dish", "cuisine", "meal")):
        guidance.append("Use premium restaurant food photography or plated dining imagery rather than unrelated vehicles or props.")
    if any(term in lowered for term in ("education", "scholarship", "admission", "campus", "student", "exam")):
        guidance.append("Use an education campaign atmosphere with polished academic visuals and a premium editorial finish.")
    if any(term in lowered for term in ("poster", "flyer", "infograph", "infographic")):
        guidance.append("Treat the result as campaign artwork, not a text-heavy brochure.")
    guidance.append("Do not introduce unrelated vehicles, cars, jeeps, trucks, or transport props unless the prompt explicitly asks for them.")
    return guidance


def _build_poster_image_prompt(
    *,
    prompt: str,
    brand_label: str,
    brand_primary_color: str | None,
    brand_secondary_color: str | None,
    brand_voice: str | None,
    plan: PosterPlan,
    overlay_zones: PosterOverlayZones,
    quality_mode: str,
    use_seedream: bool,
) -> dict[str, str]:
    prompt = _normalize_prompt_text(prompt)
    palette = ["primary brand color" if brand_primary_color else None, "secondary brand color" if brand_secondary_color else None]
    palette = [color for color in palette if color]
    neutral_support = ["warm neutral", "soft shadow", "deep charcoal", "ivory highlight"]
    subject = prompt.strip()
    offer = (plan.subtitle or plan.cta or "").strip()
    mood = (brand_voice or "premium, modern, persuasive").strip()
    prompt_prefix = _poster_quality_profile(quality_mode)["prompt_prefix"]
    subject_guidance = " ".join(_subject_guidance(prompt))
    if use_seedream:
        overlay_text = (
            "Keep the image clean and premium with calm, uncluttered corners. "
            "Avoid any logos, QR codes, monograms, badges, emblems, stickers, labels, or decorative text near the corners. "
            "Leave the upper-left and lower-left areas visually quiet with soft gradients, walls, sky, fabric, architecture, or blurred depth."
        )
    else:
        overlay_text = (
            "Reserve clean, low-detail negative space near the top-left corner and the bottom-left corner for later overlays. "
            "Avoid important objects, faces, text, badges, stamps, labels, emblems, symbols, or decorative marks in those corners. "
            "Avoid top-edge text and corner clutter. Use natural negative space, soft gradients, architectural surfaces, sky, walls, fabric, or blurred depth for those areas."
        )
    footer_instruction = ""
    footer_text = str(plan.footer_text or "").strip()
    if footer_text:
        footer_instruction = (
            "Include a clean, right-aligned contact footer in the bottom-right area using text only: brand name, phone number, and website; "
            "include the address on a second line when available. "
            f"Footer copy: {footer_text}. "
        )
    prompt_text = (
        f"{prompt_prefix}. Create a polished marketing hero image for {brand_label}. "
        f"Campaign subject: {subject}. "
        f"Offer or callout: {offer or 'not specified'}. "
        f"Mood: {mood}. "
        "Use the brand palette as inspiration, not as a hard monochrome restriction. "
        "Primary color inspiration: primary brand color. Secondary color inspiration: secondary brand color. "
        f"Palette inspiration: {', '.join(palette) if palette else 'brand colors with natural neutrals'}. "
        "Support the scene with richer secondary and tertiary accent colors and natural lighting. "
        f"Use supporting tones such as {', '.join(neutral_support)} for depth and realism. "
        f"{subject_guidance} "
        f"{overlay_text} "
        f"{footer_instruction}"
        "The image must feel like premium social media campaign artwork / marketing hero image with clean visual hierarchy and integrated composition. "
        "Do not generate any corner emblems, QR-like squares, logos, monograms, badges, stickers, CTA ribbons, or top text near edges. "
        "Do not write coordinate text, placeholder labels, or box outlines."
    )
    negative = (
        "no QR code, no fake logo, no watermarks, no boxed placeholders, no awkward empty stickers, "
        "no visible placeholder UI, no noisy clutter in overlay zones, no top-edge text, no coordinate text, "
        "no placeholder labels, no box outlines, no visible text in top-left zone, no visible text in bottom-left zone, "
        "no QR-like patterns in the bottom-left zone, no logo-like marks in the top-left zone"
    )
    return {"prompt": prompt_text, "negative": negative}


def _save_b64_image(data: str, path) -> None:
    path.write_bytes(base64.b64decode(data))


def _hex_or_default(value: str | None, default: str) -> str:
    return value if isinstance(value, str) and value.strip() else default


def _build_fallback_background(path, *, brand: Brand, prompt: str, size: tuple[int, int]) -> None:
    width, height = size
    primary = _hex_or_default(brand.primary_color, "#0F766E")
    secondary = _hex_or_default(brand.secondary_color, "#14B8A6")
    base = Image.new("RGBA", size, primary)
    overlay = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for y in range(height):
        ratio = y / max(1, height - 1)
        r0, g0, b0 = ImageColor.getrgb(primary)
        r1, g1, b1 = ImageColor.getrgb(secondary)
        r = int(r0 + (r1 - r0) * ratio * 0.6)
        g = int(g0 + (g1 - g0) * ratio * 0.6)
        b = int(b0 + (b1 - b0) * ratio * 0.6)
        draw.line((0, y, width, y), fill=(r, g, b, 255))
    draw.rounded_rectangle((int(width * 0.10), int(height * 0.15), int(width * 0.90), int(height * 0.86)), radius=int(min(width, height) * 0.06), fill=(255, 255, 255, 24), outline=(255, 255, 255, 36), width=2)
    draw.ellipse((int(width * 0.68), int(height * 0.06), int(width * 1.05), int(height * 0.46)), fill=(255, 255, 255, 26))
    draw.ellipse((int(width * -0.08), int(height * 0.70), int(width * 0.28), int(height * 1.08)), fill=(255, 255, 255, 20))
    draw.polygon(
        [
            (int(width * 0.62), int(height * 0.12)),
            (int(width * 0.98), int(height * 0.34)),
            (int(width * 0.76), int(height * 0.95)),
            (int(width * 0.48), int(height * 0.72)),
        ],
        fill=(255, 255, 255, 18),
    )
    note = prompt[:42].strip() or brand.name
    note_draw = ImageDraw.Draw(base)
    note_draw.multiline_text(
        (int(width * 0.16), int(height * 0.42)),
        note,
        fill=(255, 255, 255, 60),
    )
    composited = Image.alpha_composite(base, overlay).filter(ImageFilter.GaussianBlur(radius=0.6))
    composited.convert("RGB").save(path, format="PNG", optimize=True)


async def _upload_poster_outputs(
    storage: ArtifactStorageService,
    *,
    render_result,
    artifact_id: str,
    version_number: int,
    checksum: str,
) -> dict[str, str | None]:
    background_cfg = (render_result.manifest or {}).get("plan", {}).get("background_image", {})
    raw_path_value = background_cfg.get("raw_path") if isinstance(background_cfg, dict) else None
    raw_upload = None
    if isinstance(raw_path_value, str) and raw_path_value:
        raw_path = Path(raw_path_value)
        if raw_path.exists():
            raw_key = f"artifacts/{artifact_id}/c{checksum[:12]}/hero-{raw_path.name}"
            raw_upload = await storage.upload_bundle(
                bucket=storage.bucket_artifacts,
                items=[
                    {"local_path": raw_path, "object_key": raw_key, "content_type": "image/png"},
                ],
            )
    thumb_key = storage.build_object_key(
        artifact_id=artifact_id,
        version_number=version_number,
        filename=render_result.thumbnail_path.name,
    )
    main_key = f"artifacts/{artifact_id}/c{checksum[:12]}/{render_result.image_path.name}"
    thumb_key = f"artifacts/{artifact_id}/c{checksum[:12]}/{render_result.thumbnail_path.name}"
    uploads = await storage.upload_bundle(
        bucket=storage.bucket_artifacts,
        items=[
            {"local_path": render_result.image_path, "object_key": main_key, "content_type": "image/png"},
            {"local_path": render_result.thumbnail_path, "object_key": thumb_key, "content_type": "image/png"},
        ],
    )
    return {
        "raw_hero_key": raw_upload[0].object_key if raw_upload else None,
        "raw_hero_url": raw_upload[0].public_url if raw_upload else None,
        "image_key": uploads[0].object_key,
        "thumbnail_key": uploads[1].object_key,
        "image_url": uploads[0].public_url,
        "thumbnail_url": uploads[1].public_url,
    }


async def _upload_ppt_outputs(
    storage: ArtifactStorageService,
    *,
    render_result,
    artifact_id: str,
    version_number: int,
    checksum: str,
) -> dict[str, str | None]:
    pptx_key = f"artifacts/{artifact_id}/c{checksum[:12]}/{render_result.pptx_path.name}"
    uploads = await storage.upload_bundle(
        bucket=storage.bucket_artifacts,
        items=[
            {"local_path": render_result.pptx_path, "object_key": pptx_key, "content_type": "application/vnd.openxmlformats-officedocument.presentationml.presentation"},
        ],
    )
    return {
        "pptx_key": uploads[0].object_key,
        "pptx_url": uploads[0].public_url,
    }


async def _upload_video_outputs(
    storage: ArtifactStorageService,
    *,
    render_result,
    artifact_id: str,
    version_number: int,
    checksum: str,
) -> dict[str, str | None]:
    video_key = f"artifacts/{artifact_id}/c{checksum[:12]}/{render_result.video_path.name}"
    preview_key = f"artifacts/{artifact_id}/c{checksum[:12]}/{render_result.preview_path.name}"
    subtitles_key = f"artifacts/{artifact_id}/c{checksum[:12]}/{render_result.subtitles_path.name}"
    uploads = await storage.upload_bundle(
        bucket=storage.bucket_artifacts,
        items=[
            {"local_path": render_result.video_path, "object_key": video_key, "content_type": "video/mp4"},
            {"local_path": render_result.preview_path, "object_key": preview_key, "content_type": "image/png"},
            {"local_path": render_result.subtitles_path, "object_key": subtitles_key, "content_type": "text/plain"},
        ],
    )
    return {
        "video_key": uploads[0].object_key,
        "preview_key": uploads[1].object_key,
        "subtitles_key": uploads[2].object_key,
        "video_url": uploads[0].public_url,
        "preview_url": uploads[1].public_url,
        "subtitles_url": uploads[2].public_url,
    }


async def process_job(session: AsyncSession, job_id: UUID) -> None:
    settings = get_settings()
    job = await _load_job(session, job_id)
    if job is None:
        logger.warning("generation job not found: %s", job_id)
        return

    await GenerationService.mark_running(session, job=job)
    provider = ProviderService()
    poster_renderer = PosterRenderer()
    ppt_renderer = PPTRenderer()
    video_renderer = VideoRenderer()
    storage = ArtifactStorageService()
    research_engine = ResearchEngine(provider=provider)
    render_result = None

    try:
        input_json = job.input_json or {}
        system = "You are a production marketing creative planner."
        prompt = str(input_json)
        raw_plan = await provider.generate_structured_json(
            system=system,
            user=prompt,
            schema={"job_type": job.job_type, "brand_id": str(job.brand_id)},
        )

        if job.job_type == "poster":
            plan = PosterPlan.model_validate(raw_plan)
            brand = (await session.exec(select(Brand).where(Brand.id == job.brand_id))).scalars().first()
            if brand is None:
                raise ValueError(f"brand not found: {job.brand_id}")
            all_brands = (await session.exec(select(Brand))).scalars().all()
            image_model_choice = _image_model_choice(input_json, settings)
            use_seedream = image_model_choice == "seedream"
            company_context = str(input_json.get("company_context") or "").strip().lower()
            multi_brand_mode = company_context == "all"
            brand_prompt_label = "multi-company campaign" if multi_brand_mode else brand.name
            brand_assets = list(
                (await session.exec(select(BrandAsset).where(BrandAsset.brand_id == brand.id))).scalars().all()
            )
            previous_version = await ArtifactService.get_latest_version(session, artifact_id=job.artifact_id) if job.artifact_id else None
            previous_plan = previous_version.plan_json if previous_version else None
            revision_note = input_json.get("revision_note")
            version_number = _artifact_version_number(previous_version)
            prompt_text = str(input_json.get("prompt") or plan.title or plan.subtitle or "marketing poster")
            if not multi_brand_mode:
                prompt_text = _strip_other_brand_mentions(prompt_text, primary_brand=brand, brands=all_brands)
            requested_size = str(input_json.get("image_size") or input_json.get("requested_size") or plan.requested_size or plan.size or "1024x1024")
            requested_aspect_ratio = _normalize_aspect_ratio(str(input_json.get("image_aspect_ratio") or ""))
            requested_resolution = str(input_json.get("image_resolution") or "").strip().upper() or None
            if use_seedream:
                if "x" not in requested_size:
                    requested_size = _seedream_canvas_size(requested_aspect_ratio or "16:9", requested_resolution or "2K")
                if not requested_aspect_ratio:
                    requested_aspect_ratio = _ratio_from_size_value(requested_size) or "16:9"
                if not requested_resolution:
                    requested_resolution = _seedream_resolution_from_size(requested_size)
                plan.requested_size = requested_size
                plan.size = requested_size
                plan.image_model = "seedream_4.5"
                plan.image_aspect_ratio = requested_aspect_ratio
                plan.image_resolution = requested_resolution
            else:
                plan.requested_size = requested_size
                plan.size = _poster_image_size(requested_size)
                plan.image_model = "gpt-image-1.5"
                plan.image_aspect_ratio = _ratio_from_size_value(plan.size)
                plan.image_resolution = None
            explicit_template_id = input_json.get("template_id") or plan.layout.template_id
            plan.layout.template_id = _template_for_aspect_ratio(requested_aspect_ratio or _ratio_from_size_value(plan.size), explicit_template_id)
            template_id = poster_renderer._resolve_template_id(plan.layout.template_id)
            template = _load_template(poster_renderer.templates_dir, template_id)
            canvas_size = poster_renderer._canvas_size(plan.model_dump(mode="json"), template)
            overlay_zones = _overlay_zone_config(template_id, template, canvas_size)
            raw_attachment_ids = input_json.get("attachment_ids") or []
            attachment_ids: list[UUID] = []
            for item in raw_attachment_ids if isinstance(raw_attachment_ids, list) else []:
                try:
                    attachment_ids.append(UUID(str(item)))
                except Exception:  # noqa: BLE001
                    continue
            reference_image_urls, reference_image_paths, temp_reference_paths = await _resolve_attachment_reference_images(
                session,
                attachment_ids=attachment_ids,
            )
            resolved_assets = await resolve_brand_overlay_assets(brand=brand, assets=brand_assets)
            plan.overlay_zones = overlay_zones
            contact_info = brand.contact_info if isinstance(brand.contact_info, dict) else {}
            use_prompt_optimizer = bool(input_json.get("use_prompt_optimizer", True))
            use_db_contact_defaults = bool(input_json.get("use_db_contact_defaults", True))
            optimizer = PosterPromptOptimizer(provider=provider) if use_prompt_optimizer else None
            if optimizer is not None:
                optimization = await optimizer.optimize(
                    raw_prompt=prompt_text,
                    brand_name=brand_prompt_label,
                    brand_voice=None if multi_brand_mode else brand.voice_tone,
                    primary_color=brand.primary_color,
                    secondary_color=brand.secondary_color,
                    phone=None if multi_brand_mode else (str(contact_info.get("phone") or "") or None),
                    address=None if multi_brand_mode else (str(contact_info.get("address") or "") or None),
                    website=None if multi_brand_mode else (str(contact_info.get("website") or "") or None),
                    email=None if multi_brand_mode else (str(contact_info.get("email") or "") or None),
                    poster_size=plan.size,
                    overlay_zone_config=overlay_zones.model_dump(),
                    use_db_contact_defaults=use_db_contact_defaults,
                    quality_mode=plan.quality_mode,
                    multi_brand_mode=multi_brand_mode,
                )
            else:
                optimization = PosterPromptOptimizationResult(
                    optimized_image_prompt=(
                        f"Premium social media campaign visual for {brand_prompt_label}. "
                        f"Campaign brief: {prompt_text}. "
                        "Use the brand palette as inspiration, not as a hard monochrome restriction. "
                        f"Primary color inspiration: {brand.primary_color or 'brand palette'}. "
                        f"Secondary color inspiration: {brand.secondary_color or 'brand palette'}. "
                        "Create a polished marketing hero image with calm, low-detail corners reserved for later deterministic overlays."
                    ),
                    optimized_negative_prompt=(
                        "no QR code, no fake logo, no phone number, no address, no watermarks, "
                        "no extra text blocks, no boxed placeholders, no awkward empty stickers"
                    ),
                    footer_text=None,
                    inferred_title=plan.title,
                    inferred_subtitle=plan.subtitle,
                    campaign_notes=["Keep the hero image premium and visually rich."],
                    requested_size=plan.size,
                    quality_mode=plan.quality_mode,
                )
            quality_mode = optimization.quality_mode or plan.quality_mode
            quality_profile = _poster_quality_profile(quality_mode)
            if not use_seedream and quality_profile.get("quality") == "low":
                quality_profile = {**quality_profile, "quality": "medium"}
            logger.debug("poster optimization requested_size=%s quality_mode=%s template_id=%s", requested_size, quality_mode, plan.layout.template_id)
            logger.debug("poster optimized prompt: %s", optimization.optimized_image_prompt)
            logger.debug("poster optimized negative prompt: %s", optimization.optimized_negative_prompt)
            logger.debug("poster footer text: %s", optimization.footer_text)
            plan.title = optimization.inferred_title or plan.title
            if optimization.inferred_subtitle:
                plan.subtitle = optimization.inferred_subtitle
            plan.footer_text = optimization.footer_text or plan.footer_text
            plan.quality_mode = quality_mode
            plan.use_prompt_optimizer = use_prompt_optimizer
            plan.use_db_contact_defaults = use_db_contact_defaults
            plan.notes = list(dict.fromkeys((plan.notes or []) + optimization.campaign_notes))
            plan.asset_context = {
                **resolved_assets.as_context(),
                "contact_defaults": {
                    "phone": contact_info.get("phone"),
                    "address": contact_info.get("address"),
                    "website": contact_info.get("website"),
                    "email": contact_info.get("email"),
                },
            }
            if multi_brand_mode:
                multi_brand_assets: list[dict[str, object]] = []
                all_brands = (await session.exec(select(Brand))).scalars().all()
                for related_brand in all_brands:
                    related_brand_assets = list(
                        (await session.exec(select(BrandAsset).where(BrandAsset.brand_id == related_brand.id))).scalars().all()
                    )
                    related_resolved = await resolve_brand_overlay_assets(brand=related_brand, assets=related_brand_assets)
                    multi_brand_assets.append(
                        {
                            "brand_id": str(related_brand.id),
                            "brand_name": related_brand.name,
                            "brand_slug": related_brand.slug,
                            **related_resolved.as_context(),
                        }
                    )
                plan.asset_context["multi_brand_mode"] = True
                plan.asset_context["multi_brand_assets"] = multi_brand_assets
            image_provider = SeedreamProvider() if use_seedream else OpenAIProvider()
            image_size = requested_aspect_ratio if use_seedream else _poster_image_size(plan.size)
            image_resolution = requested_resolution if use_seedream else None
            overlay_zone_payload = overlay_zones.model_dump()
            prompt_bundle = _build_poster_image_prompt(
                prompt=optimization.optimized_image_prompt,
                brand_label=brand_prompt_label,
                brand_primary_color=brand.primary_color,
                brand_secondary_color=brand.secondary_color,
                brand_voice=None if multi_brand_mode else brand.voice_tone,
                plan=plan,
                overlay_zones=overlay_zones,
                quality_mode=quality_mode,
                use_seedream=use_seedream,
            )
            final_prompt = prompt_bundle["prompt"]
            logger.debug("poster image prompt: %s", final_prompt)
            logger.debug("poster overlay zones: %s", overlay_zone_payload)
            logger.debug("resolved poster assets: %s", resolved_assets.as_context())
            logger.debug("poster reference image urls count=%s", len(reference_image_urls))
            logger.debug("poster image provider=%s image_size=%s resolution=%s", image_provider.__class__.__name__, image_size, image_resolution or "default")
            logger.debug("poster image model choice: %s", image_model_choice)
            artifact_dir = poster_renderer.storage_dir / str(job.artifact_id or job.id) / f"v{version_number:03d}"
            artifact_dir.mkdir(parents=True, exist_ok=True)
            background_path = artifact_dir / "ai-background.png"
            image_result: dict[str, object] | None = None
            image_error = None
            revision_triggered = False
            revision_reason = None
            seedream_reference_urls = reference_image_urls
            staged_seedream_reference_keys: list[str] = []
            if use_seedream and reference_image_paths:
                staged_seedream_reference_urls, staged_seedream_reference_keys = await _stage_reference_images_for_seedream(
                    storage,
                    reference_paths=reference_image_paths,
                    artifact_id=str(job.artifact_id or job.id),
                    version_number=version_number,
                )
                if staged_seedream_reference_urls:
                    seedream_reference_urls = staged_seedream_reference_urls
                    logger.debug(
                        "staged %s Seedream reference images for public access",
                        len(staged_seedream_reference_urls),
                    )
            try:
                max_attempts = 1
                for attempt in range(max_attempts):
                    if use_seedream:
                        optimize_mode = "fast" if quality_mode == "standard" else "standard"
                        image_result = await image_provider.generate_image(  # type: ignore[call-arg]
                            prompt=final_prompt,
                            size=image_size,
                            resolution=image_resolution or "2K",
                            n=1,
                            optimize_mode=optimize_mode,
                            image_urls=seedream_reference_urls or None,
                            model=settings.apimart_seedream_4_5_model.strip() or None,
                        )
                    else:
                        image_result = await image_provider.generate_image(
                            prompt=final_prompt,
                            size=image_size,
                            quality=quality_profile["quality"],
                            image_paths=reference_image_paths or None,
                            image_urls=reference_image_urls or None,
                            model=settings.openai_image_model.strip() or None,
                        )
                    background_b64 = image_result.get("b64_json") if image_result else None
                    if not (isinstance(background_b64, str) and background_b64):
                        break
                    _save_b64_image(background_b64, background_path)
                    if use_seedream:
                        break
                    busy_scores = {
                        "logo_zone": _zone_noise_level(str(background_path), overlay_zone_payload.get("logo_zone") or {}),
                        "qr_zone": _zone_noise_level(str(background_path), overlay_zone_payload.get("qr_zone") or {}),
                    }
                    if max(busy_scores.values() or [0.0]) <= 42 or attempt == max_attempts - 1:
                        break
                    revision_triggered = True
                    revision_reason = "overlay zones too busy"
                    final_prompt = (
                        prompt_bundle["prompt"]
                        + " Revision pass: make the top-left and bottom-left overlay zones calmer, smoother, and lower-detail. "
                        + "Avoid visual clutter, dense objects, strong highlights, faces, text, or decorative elements in those zones."
                    )
            except Exception as exc:  # noqa: BLE001
                image_error = str(exc)
                logger.warning("poster image generation failed, using fallback background: %s", exc)
            finally:
                for temp_path in temp_reference_paths:
                    try:
                        temp_path.unlink(missing_ok=True)
                    except Exception:  # noqa: BLE001
                        pass
                if staged_seedream_reference_keys:
                    try:
                        await storage.delete_objects(bucket=storage.bucket_assets, object_keys=staged_seedream_reference_keys)
                    except Exception as cleanup_exc:  # noqa: BLE001
                        logger.warning("failed to cleanup staged Seedream reference images: %s", cleanup_exc)
            background_b64 = image_result.get("b64_json") if image_result else None
            if isinstance(background_b64, str) and background_b64:
                plan.background_image = {
                    "path": str(background_path),
                    "raw_path": str(background_path),
                    "image_model": image_model_choice,
                    "image_aspect_ratio": plan.image_aspect_ratio,
                    "image_resolution": plan.image_resolution,
                    "model": image_result.get("model"),
                    "provider": image_result.get("provider"),
                    "quality": quality_profile["quality"],
                    "quality_mode": plan.quality_mode,
                    "requested_size": requested_size,
                    "actual_canvas_size": {"width": canvas_size[0], "height": canvas_size[1]},
                    "optimized_prompt": optimization.optimized_image_prompt,
                    "optimized_negative_prompt": optimization.optimized_negative_prompt,
                    "prompt": final_prompt,
                    "negative_prompt": optimization.optimized_negative_prompt,
                    "revised_prompt": image_result.get("revised_prompt"),
                    "overlay_zones": overlay_zones.model_dump(),
                    "asset_context": resolved_assets.as_context(),
                    "use_prompt_optimizer": use_prompt_optimizer,
                    "db_contact_defaults_used": use_db_contact_defaults,
                    "revision_triggered": revision_triggered,
                    "revision_reason": revision_reason,
                    "source": image_result.get("provider") or image_model_choice,
                    "footer_text": plan.footer_text,
                }
            else:
                fallback_width, fallback_height = 1024, 1024
                if isinstance(plan.size, str) and "x" in plan.size:
                    try:
                        fallback_width, fallback_height = [max(512, int(part)) for part in plan.size.lower().split("x", 1)]
                    except ValueError:
                        fallback_width, fallback_height = 1024, 1024
                _build_fallback_background(
                    background_path,
                    brand=brand,
                    prompt=prompt_text,
                    size=(fallback_width, fallback_height),
                )
                plan.background_image = {
                    "path": str(background_path),
                    "raw_path": str(background_path),
                    "image_model": image_model_choice,
                    "image_aspect_ratio": plan.image_aspect_ratio,
                    "image_resolution": plan.image_resolution,
                    "provider": "local_fallback",
                    "quality": quality_profile["quality"],
                    "quality_mode": plan.quality_mode,
                    "requested_size": requested_size,
                    "actual_canvas_size": {"width": canvas_size[0], "height": canvas_size[1]},
                    "optimized_prompt": optimization.optimized_image_prompt,
                    "optimized_negative_prompt": optimization.optimized_negative_prompt,
                    "prompt": final_prompt,
                    "negative_prompt": optimization.optimized_negative_prompt,
                    "overlay_zones": overlay_zones.model_dump(),
                    "asset_context": resolved_assets.as_context(),
                    "use_prompt_optimizer": use_prompt_optimizer,
                    "db_contact_defaults_used": use_db_contact_defaults,
                    "error": image_error,
                    "revision_triggered": revision_triggered,
                    "revision_reason": revision_reason,
                    "source": "fallback",
                    "footer_text": plan.footer_text,
                }
            render_result = poster_renderer.render(
                plan=plan,
                brand=brand,
                artifact_id=str(job.artifact_id or job.id),
                version_number=version_number,
                previous_plan=previous_plan,
                preserve_template=True,
                revision_note=revision_note,
            )
            storage_payload = await _upload_poster_outputs(
                storage,
                render_result=render_result,
                artifact_id=str(job.artifact_id or job.id),
                version_number=version_number,
                checksum=render_result.checksum,
            )
            render_result.manifest["storage"] = storage_payload
            render_result.manifest_path.write_text(json.dumps(render_result.manifest, indent=2, ensure_ascii=False), encoding="utf-8")
            render = render_result.manifest
        elif job.job_type == "ppt":
            plan = PPTPlan.model_validate(raw_plan)
            brand = (await session.exec(select(Brand).where(Brand.id == job.brand_id))).scalars().first()
            if brand is None:
                raise ValueError(f"brand not found: {job.brand_id}")
            previous_version = await ArtifactService.get_latest_version(session, artifact_id=job.artifact_id) if job.artifact_id else None
            previous_plan = previous_version.plan_json if previous_version else None
            revision_note = input_json.get("revision_note")
            version_number = _artifact_version_number(previous_version)
            render_result = ppt_renderer.render(
                plan=plan,
                brand=brand,
                artifact_id=str(job.artifact_id or job.id),
                version_number=version_number,
                previous_plan=previous_plan,
                preserve_theme=True,
                revision_note=revision_note,
            )
            storage_payload = await _upload_ppt_outputs(
                storage,
                render_result=render_result,
                artifact_id=str(job.artifact_id or job.id),
                version_number=version_number,
                checksum=render_result.checksum,
            )
            render_result.manifest["storage"] = storage_payload
            render_result.manifest_path.write_text(json.dumps(render_result.manifest, indent=2, ensure_ascii=False), encoding="utf-8")
            render = render_result.manifest
        elif job.job_type == "research":
            run_id = input_json.get("run_id")
            if not run_id:
                raise ValueError("research job missing run_id")
            force_refresh = bool(input_json.get("force_refresh", False))
            run = await research_engine.execute(session, run_id=UUID(str(run_id)), force_refresh=force_refresh)
            render = {
                "render_type": "research",
                "run_id": str(run.id),
                "status": run.status.value,
                "summary": run.result_summary,
                "result": run.result_json,
                "sources": run.sources_json,
                "cache_key": run.cache_key,
            }
        elif job.job_type == "video":
            plan = VideoStoryboardPlan.model_validate(raw_plan)
            brand = (await session.exec(select(Brand).where(Brand.id == job.brand_id))).scalars().first()
            if brand is None:
                raise ValueError(f"brand not found: {job.brand_id}")
            previous_version = await ArtifactService.get_latest_version(session, artifact_id=job.artifact_id) if job.artifact_id else None
            previous_plan = previous_version.plan_json if previous_version else None
            revision_note = input_json.get("revision_note")
            version_number = _artifact_version_number(previous_version)
            render_result = await video_renderer.render(
                plan=plan,
                brand=brand,
                artifact_id=str(job.artifact_id or job.id),
                version_number=version_number,
                previous_plan=previous_plan,
                preserve_script=True,
                revision_note=revision_note,
            )
            storage_payload = await _upload_video_outputs(
                storage,
                render_result=render_result,
                artifact_id=str(job.artifact_id or job.id),
                version_number=version_number,
                checksum=render_result.checksum,
            )
            render_result.manifest["storage"] = storage_payload
            render_result.manifest_path.write_text(json.dumps(render_result.manifest, indent=2, ensure_ascii=False), encoding="utf-8")
            render = render_result.manifest
        else:
            render = {"render_type": job.job_type, "payload": raw_plan}

        if job.artifact_id is not None:
            storage_info = render.get("storage", {}) if isinstance(render, dict) else {}
            if job.job_type == "poster" and render_result is not None:
                storage_key = storage_info.get("image_key") or render_result.image_path.name
                preview_key = storage_info.get("thumbnail_key")
            elif job.job_type == "ppt" and render_result is not None:
                storage_key = storage_info.get("pptx_key") or render_result.pptx_path.name
                preview_key = None
            elif job.job_type == "video" and render_result is not None:
                storage_key = storage_info.get("video_key") or render_result.video_path.name
                preview_key = storage_info.get("preview_key")
            else:
                storage_key = f"artifacts/{job.artifact_id}/{job.job_type}/{job.attempt_count + 1}"
                preview_key = None
            if job.job_type == "poster" and render_result is not None:
                final_plan_json = render_result.manifest["plan"]
            elif job.job_type == "ppt" and render_result is not None:
                final_plan_json = render_result.manifest["plan"]
            elif job.job_type == "video" and render_result is not None:
                final_plan_json = render_result.manifest["plan"]
            elif job.job_type == "research":
                final_plan_json = render.get("result", raw_plan)
            else:
                final_plan_json = raw_plan
            await ArtifactService.add_version(
                session,
                artifact_id=job.artifact_id,
                plan_json=final_plan_json,
                render_json=render,
                output_format="pptx" if job.job_type == "ppt" else "mp4" if job.job_type == "video" else job.job_type,
                storage_object_key=storage_key,
                preview_object_key=preview_key,
                checksum=render.get("checksum", job.job_type),
                render_status="succeeded",
            )

        await GenerationService.mark_succeeded(
            session,
            job=job,
            output_json={
                "plan": raw_plan,
                "merged_plan": render_result.manifest["plan"] if job.job_type in {"poster", "ppt", "video"} and render_result is not None else render.get("result", raw_plan),
                "render": render,
            },
        )
    except Exception as exc:  # noqa: BLE001
        retry = (job.attempt_count + 1) < job.max_attempts
        await GenerationService.mark_failed(session, job=job, error_message=str(exc), retry=retry)
        logger.exception("generation job failed: %s", job_id)
        return


async def run_worker() -> None:
    settings = get_settings()
    redis = Redis.from_url(settings.redis_url)
    queue = RedisQueue(redis)
    try:
        while True:
            message = await queue.dequeue("generation", timeout=5)
            if not message:
                await asyncio.sleep(1)
                continue
            payload = message.get("payload", {})
            job_id = payload.get("job_id")
            if not job_id:
                continue
            async with async_session() as session:
                await process_job(session, UUID(job_id))
    finally:
        await redis.aclose()


def main() -> None:
    configure_logging()
    asyncio.run(run_worker())
