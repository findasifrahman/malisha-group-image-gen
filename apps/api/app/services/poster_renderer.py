from __future__ import annotations

import copy
import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

from app.core.config import get_settings
from app.models import Brand
from app.schemas.llm import PosterPlan
from app.services.poster_assets import smart_asset_prep

logger = logging.getLogger(__name__)


try:
    RESAMPLING = Image.Resampling
except AttributeError:  # pragma: no cover
    RESAMPLING = Image


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _rgba(color: str | None, alpha: int = 255) -> tuple[int, int, int, int]:
    if not color:
        return (0, 0, 0, alpha)
    r, g, b = ImageColor.getrgb(color)
    return (r, g, b, alpha)


def _lum(color: str | None) -> float:
    r, g, b, _ = _rgba(color)
    return 0.299 * r + 0.587 * g + 0.114 * b


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _text_font(size: int, *, bold: bool = False) -> ImageFont.ImageFont:
    candidates = [
        Path("C:/Windows/Fonts/arialbd.ttf") if bold else Path("C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/calibri.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf") if bold else Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf") if bold else Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"),
    ]
    for path in candidates:
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _bbox(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, spacing: int = 6) -> tuple[int, int]:
    if not text:
        return (0, 0)
    left, top, right, bottom = draw.multiline_textbbox((0, 0), text, font=font, spacing=spacing)
    return right - left, bottom - top


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in (text or "").splitlines() or [""]:
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = words[0]
        for word in words[1:]:
            candidate = f"{current} {word}"
            if _bbox(draw, candidate, font)[0] <= max_width:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def _fit_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    box: tuple[int, int, int, int],
    *,
    max_size: int,
    min_size: int,
    bold: bool = False,
) -> tuple[ImageFont.ImageFont, list[str]]:
    x0, y0, x1, y1 = box
    max_width = max(10, x1 - x0)
    max_height = max(10, y1 - y0)
    text = (text or "").strip()
    if not text:
        return _text_font(min_size, bold=bold), [""]
    for size in range(max_size, min_size - 1, -1):
        font = _text_font(size, bold=bold)
        lines = _wrap(draw, text, font, max_width)
        width, height = _bbox(draw, "\n".join(lines), font)
        if width <= max_width and height <= max_height:
            return font, lines
    font = _text_font(min_size, bold=bold)
    lines = _wrap(draw, text, font, max_width)
    while lines and _bbox(draw, "\n".join(lines), font)[1] > max_height:
        if len(lines) == 1:
            break
        lines = lines[:-1]
    return font, lines or [text[:24] + "..."]


def _fit_box(zone: dict[str, Any], canvas_size: tuple[int, int]) -> tuple[int, int, int, int]:
    width, height = canvas_size
    x = int(round(zone.get("x", 0.0) * width))
    y = int(round(zone.get("y", 0.0) * height))
    w = int(round(zone.get("w", 0.0) * width))
    h = int(round(zone.get("h", 0.0) * height))
    return x, y, x + w, y + h


def _overlay_zone_from_config(zone: dict[str, Any] | None, fallback: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(zone, dict):
        return copy.deepcopy(fallback)
    merged = copy.deepcopy(fallback)
    for key, value in zone.items():
        if value not in (None, "", [], {}):
            merged[key] = value
    return merged


def _zone_luminance(image: Image.Image, box: tuple[int, int, int, int]) -> dict[str, float]:
    region = image.crop(box).convert("RGB")
    stat = ImageStat.Stat(region)
    mean = sum(stat.mean) / 3.0 if stat.mean else 0.0
    std = sum(stat.stddev) / 3.0 if stat.stddev else 0.0
    return {"mean": mean, "stddev": std}


def _add_frosted_plate(image: Image.Image, box: tuple[int, int, int, int], *, tint: tuple[int, int, int, int]) -> None:
    x0, y0, x1, y1 = (int(round(value)) for value in box)
    if x1 <= x0 or y1 <= y0:
        return
    region = image.crop((x0, y0, x1, y1)).convert("RGBA").filter(ImageFilter.GaussianBlur(radius=10))
    overlay = Image.new("RGBA", region.size, tint)
    region.alpha_composite(overlay)
    mask = Image.new("L", region.size, 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle((0, 0, region.width - 1, region.height - 1), radius=max(12, min(region.size) // 8), fill=255)
    image.paste(region, (x0, y0), mask)


def _asset_lookup_from_context(plan: dict[str, Any] | None, key: str) -> Path | None:
    if not isinstance(plan, dict):
        return None
    asset_context = plan.get("asset_context")
    if isinstance(asset_context, dict):
        asset = asset_context.get(key)
        if isinstance(asset, dict):
            path_value = asset.get("path")
            if path_value:
                path = Path(str(path_value))
                if path.exists():
                    return path
        if isinstance(asset_context.get(f"{key}_path"), str):
            path = Path(str(asset_context.get(f"{key}_path")))
            if path.exists():
                return path
    return None


def _multi_brand_asset_entries(plan: dict[str, Any] | None, key: str) -> list[dict[str, Any]]:
    if not isinstance(plan, dict):
        return []
    asset_context = plan.get("asset_context")
    if not isinstance(asset_context, dict):
        return []
    entries = asset_context.get("multi_brand_assets")
    if not isinstance(entries, list):
        return []
    resolved: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        asset = entry.get(key)
        if not isinstance(asset, dict):
            continue
        path_value = asset.get("path")
        if not path_value:
            continue
        path = Path(str(path_value))
        if not path.exists():
            continue
        resolved.append(
            {
                "path": path,
                "brand_name": entry.get("brand_name"),
                "source": asset.get("source"),
                "asset_id": asset.get("asset_id"),
                "file_name": asset.get("file_name"),
                "mime_type": asset.get("mime_type"),
            }
        )
    return resolved


def _initials(brand: Brand) -> str:
    words = [part for part in brand.name.replace("-", " ").split() if part]
    return "".join(word[0] for word in words[:3]).upper() or "MG"


def _contact_line(brand: Brand) -> str:
    parts = [brand.name]
    contact = brand.contact_info or {}
    if isinstance(contact, dict):
        for key in ("email", "phone", "website"):
            value = contact.get(key)
            if value:
                parts.append(str(value))
    return " | ".join(parts)


def _asset_path(brand: Brand, key: str) -> Path | None:
    contact = brand.contact_info or {}
    if isinstance(contact, dict):
        value = contact.get(key)
        if value:
            path = Path(str(value))
            if path.exists():
                return path
    return None


def _default_hero(size: tuple[int, int], brand: Brand, template_id: str) -> Image.Image:
    width, height = size
    image = Image.new("RGBA", size, _rgba(brand.primary_color or "#2F80ED"))
    overlay = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.rounded_rectangle((int(width * 0.05), int(height * 0.08), int(width * 0.76), int(height * 0.88)), radius=int(min(size) * 0.08), fill=_rgba(brand.secondary_color or "#56CCF2", 72))
    draw.rounded_rectangle((int(width * 0.58), int(height * 0.18), int(width * 0.95), int(height * 0.92)), radius=int(min(size) * 0.06), fill=_rgba("#FFFFFF", 30))
    txt = ImageDraw.Draw(image)
    font = _text_font(max(24, int(min(size) * 0.08)), bold=True)
    label = brand.logo_placeholder or template_id.replace("-", " ").title()
    tw, th = _bbox(txt, label, font)
    txt.text(((width - tw) / 2, (height - th) / 2), label, font=font, fill=_rgba("#FFFFFF"))
    return Image.alpha_composite(image, overlay)


def _load_template(template_dir: Path, template_id: str) -> dict[str, Any]:
    path = template_dir / f"{template_id}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    fallback = template_dir / "poster-basic.json"
    if fallback.exists():
        return json.loads(fallback.read_text(encoding="utf-8"))
    raise FileNotFoundError(f"Missing poster template: {template_id}")


def build_poster_overlay_zones(template: dict[str, Any], canvas_size: tuple[int, int]) -> dict[str, Any]:
    overlay_zones = template.get("overlay_zones")
    if isinstance(overlay_zones, dict) and overlay_zones:
        return overlay_zones
    zones = template.get("zones") or {}
    width, height = canvas_size
    aspect = width / max(1, height)
    if 0.92 <= aspect <= 1.08:
        logo_zone = zones.get("logo") or {"x": 0.04, "y": 0.04, "w": 0.18, "h": 0.10, "gravity": "top-left", "padding": 4}
        qr_zone = zones.get("qr") or {"x": 0.04, "y": 0.80, "w": 0.12, "h": 0.12, "gravity": "bottom-left", "padding": 4}
    elif aspect > 1.08:
        logo_zone = zones.get("logo") or {"x": 0.008, "y": 0.01, "w": 0.14, "h": 0.07, "gravity": "top-left", "padding": 2}
        qr_zone = zones.get("qr") or {"x": 0.012, "y": 0.86, "w": 0.095, "h": 0.095, "gravity": "bottom-left", "padding": 2}
    else:
        logo_zone = zones.get("logo") or {"x": 0.04, "y": 0.03, "w": 0.20, "h": 0.08, "gravity": "top-left", "padding": 3}
        qr_zone = zones.get("qr") or {"x": 0.04, "y": 0.84, "w": 0.12, "h": 0.12, "gravity": "bottom-left", "padding": 3}
    return {
        "logo_zone": {
            "x": logo_zone.get("x", 0.10),
            "y": logo_zone.get("y", 0.04),
            "w": logo_zone.get("w", 0.18 if aspect <= 1.08 else 0.14),
            "h": logo_zone.get("h", 0.10 if aspect <= 1.08 else 0.07),
            "gravity": logo_zone.get("gravity", logo_zone.get("align", "top-left")),
            "padding": logo_zone.get("padding", 4),
        },
        "qr_zone": {
            "x": qr_zone.get("x", 0.06),
            "y": qr_zone.get("y", 0.82),
            "w": qr_zone.get("w", 0.12 if aspect <= 1.08 else 0.095),
            "h": qr_zone.get("h", 0.12 if aspect <= 1.08 else 0.095),
            "gravity": qr_zone.get("gravity", qr_zone.get("align", "bottom-left")),
            "padding": qr_zone.get("padding", 3),
        },
        "canvas": {"width": width, "height": height},
    }


def merge_poster_plan(previous: dict[str, Any] | None, current: dict[str, Any], *, preserve_template: bool = True) -> dict[str, Any]:
    if not previous:
        return current
    merged = copy.deepcopy(previous)
    for key in ("title", "subtitle", "audience", "brand_id", "format", "size", "requested_size", "image_model", "image_aspect_ratio", "image_resolution", "cta", "hero_image", "background_image", "overlay_zones", "quality_mode", "asset_context", "footer_text"):
        value = current.get(key)
        if value not in (None, "", [], {}):
            merged[key] = value
    merged["visual_style"] = {**merged.get("visual_style", {}), **current.get("visual_style", {})}
    merged["notes"] = list(dict.fromkeys((merged.get("notes") or []) + (current.get("notes") or [])))
    if preserve_template:
        current.setdefault("layout", {})["template_id"] = merged.get("layout", {}).get("template_id")
    merged_layout = merged.setdefault("layout", {})
    current_layout = current.get("layout") or {}
    if current_layout.get("template_id") and not preserve_template:
        merged_layout["template_id"] = current_layout["template_id"]
    elif not merged_layout.get("template_id"):
        merged_layout["template_id"] = current_layout.get("template_id")
    merged_layout["sections"] = _merge_sections(merged_layout.get("sections", []), current_layout.get("sections", []))
    merged["content_blocks"] = _merge_blocks(merged.get("content_blocks", []), current.get("content_blocks", []))
    return merged


def _merge_sections(previous: list[dict[str, Any]], current: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not previous:
        return current
    merged = copy.deepcopy(previous)
    index_by_id = {section.get("id"): idx for idx, section in enumerate(merged) if section.get("id")}
    index_by_type = {section.get("type"): idx for idx, section in enumerate(merged) if section.get("type")}
    for section in current:
        idx = index_by_id.get(section.get("id")) if section.get("id") else None
        if idx is None and section.get("type"):
            idx = index_by_type.get(section.get("type"))
        if idx is None:
            merged.append(copy.deepcopy(section))
            continue
        updated = copy.deepcopy(merged[idx])
        for key, value in section.items():
            if value not in (None, "", [], {}):
                updated[key] = value
        merged[idx] = updated
    return sorted(merged, key=lambda item: _safe_int(item.get("order"), 999))


def _merge_blocks(previous: list[dict[str, Any]], current: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not previous:
        return current
    merged = copy.deepcopy(previous)
    index_by_type = {block.get("block_type"): idx for idx, block in enumerate(merged) if block.get("block_type")}
    for block in current:
        idx = index_by_type.get(block.get("block_type"))
        if idx is None:
            merged.append(copy.deepcopy(block))
            continue
        updated = copy.deepcopy(merged[idx])
        for key, value in block.items():
            if value not in (None, "", [], {}):
                updated[key] = value
        merged[idx] = updated
    return merged


@dataclass(slots=True)
class PosterRenderResult:
    artifact_dir: Path
    image_path: Path
    thumbnail_path: Path
    manifest_path: Path
    checksum: str
    template_id: str
    canvas_size: tuple[int, int]
    manifest: dict[str, Any]


class PosterRenderer:
    def __init__(self, templates_dir: Path | None = None, storage_dir: Path | None = None) -> None:
        settings = get_settings()
        api_root = Path(__file__).resolve().parents[2]
        repo_root = api_root.parent.parent
        self.templates_dir = templates_dir or (api_root / settings.poster_templates_dir)
        self.storage_dir = storage_dir or (repo_root / settings.poster_storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_template_id(self, template_id: str | None) -> str:
        template_id = (template_id or "poster-basic").strip()
        return {
            "basic": "poster-basic",
            "poster": "poster-basic",
            "generic": "poster-basic",
            "square": "poster-square-basic",
            "poster-square": "poster-square-basic",
        }.get(template_id, template_id)

    def _canvas_size(self, plan: dict[str, Any], template: dict[str, Any]) -> tuple[int, int]:
        if isinstance(plan.get("size"), str) and "x" in plan["size"]:
            w, h = plan["size"].lower().split("x", 1)
            return max(480, _safe_int(w, 1080)), max(480, _safe_int(h, 1350))
        canvas = template.get("canvas", {})
        return _safe_int(canvas.get("width"), 1080), _safe_int(canvas.get("height"), 1350)

    def _build_plan(self, plan: PosterPlan, previous_plan: dict[str, Any] | None, preserve_template: bool, revision_note: str | None) -> dict[str, Any]:
        payload = plan.model_dump(mode="json")
        if revision_note:
            payload.setdefault("notes", [])
            if revision_note not in payload["notes"]:
                payload["notes"].append(revision_note)
        if previous_plan:
            payload = merge_poster_plan(previous_plan, payload, preserve_template=preserve_template)
        return payload

    def render(
        self,
        *,
        plan: PosterPlan,
        brand: Brand,
        artifact_id: str,
        version_number: int,
        previous_plan: dict[str, Any] | None = None,
        preserve_template: bool = True,
        revision_note: str | None = None,
    ) -> PosterRenderResult:
        merged = self._build_plan(plan, previous_plan, preserve_template, revision_note)
        template = _load_template(self.templates_dir, self._resolve_template_id(merged.get("layout", {}).get("template_id")))
        template_id = self._resolve_template_id(template.get("template_id"))
        canvas_size = self._canvas_size(merged, template)
        canvas = Image.new("RGBA", canvas_size, _rgba(template.get("canvas", {}).get("background") or brand.primary_color or "#F7F7F7"))
        draw = ImageDraw.Draw(canvas)
        render_meta: dict[str, Any] = {
            "requested_size": merged.get("requested_size") or merged.get("size"),
            "actual_canvas_size": {"width": canvas_size[0], "height": canvas_size[1]},
            "image_model": merged.get("image_model"),
            "image_aspect_ratio": merged.get("image_aspect_ratio"),
            "image_resolution": merged.get("image_resolution"),
            "asset_preprocessing": {},
            "backing_plate_added": False,
            "logo_backing_plate_added": False,
            "qr_backing_plate_added": False,
            "footer_text_used": merged.get("footer_text") or None,
        }

        ai_background = self._render_background(canvas, brand, template, merged)
        zones = self._render_zones(draw, canvas, merged, brand, template, canvas_size, ai_background=ai_background, render_meta=render_meta)

        checksum = _sha256({"artifact_id": artifact_id, "version_number": version_number, "template_id": template_id, "plan": merged, "zones": zones})
        artifact_dir = self.storage_dir / str(artifact_id) / f"v{version_number:03d}"
        artifact_dir.mkdir(parents=True, exist_ok=True)
        image_path = artifact_dir / f"poster-{checksum[:12]}.png"
        thumbnail_path = artifact_dir / f"poster-{checksum[:12]}-thumb.png"
        manifest_path = artifact_dir / "manifest.json"

        canvas.convert("RGB").save(image_path, format="PNG", optimize=True)
        ImageOps.contain(canvas.convert("RGB"), (512, 512), method=RESAMPLING.LANCZOS).save(thumbnail_path, format="PNG", optimize=True)

        manifest = {
            "artifact_id": artifact_id,
            "version_number": version_number,
            "template_id": template_id,
            "canvas_size": {"width": canvas_size[0], "height": canvas_size[1]},
            "brand_snapshot": {
                "id": str(brand.id),
                "slug": brand.slug,
                "name": brand.name,
                "primary_color": brand.primary_color,
                "secondary_color": brand.secondary_color,
                "logo_placeholder": brand.logo_placeholder,
                "contact_info": brand.contact_info,
            },
            "plan": merged,
            "overlay_zones": merged.get("overlay_zones") or build_poster_overlay_zones(template, canvas_size),
            "asset_context": merged.get("asset_context") or {},
            "zones": zones,
            "render_meta": render_meta,
            "paths": {"image": str(image_path), "thumbnail": str(thumbnail_path)},
            "checksum": checksum,
            "rendered_at": _now(),
        }
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        return PosterRenderResult(
            artifact_dir=artifact_dir,
            image_path=image_path,
            thumbnail_path=thumbnail_path,
            manifest_path=manifest_path,
            checksum=checksum,
            template_id=template_id,
            canvas_size=canvas_size,
            manifest=manifest,
        )

    def _render_background(self, image: Image.Image, brand: Brand, template: dict[str, Any], plan: dict[str, Any]) -> bool:
        width, height = image.size
        background_cfg = plan.get("background_image") if isinstance(plan, dict) else None
        if isinstance(background_cfg, dict):
            path_value = background_cfg.get("path") or background_cfg.get("file_path")
            if path_value:
                path = Path(str(path_value))
                if path.exists():
                    try:
                        background = Image.open(path).convert("RGBA")
                        background = ImageOps.fit(background, image.size, method=RESAMPLING.LANCZOS, centering=(0.5, 0.5))
                        image.alpha_composite(background)
                        return True
                    except Exception:
                        pass
        background = Image.new("RGBA", image.size, _rgba(template.get("canvas", {}).get("background") or brand.primary_color or "#F7F7F7"))
        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        if _lum(template.get("canvas", {}).get("background")) < 128:
            draw.rounded_rectangle((int(width * 0.06), int(height * 0.06), int(width * 0.94), int(height * 0.34)), radius=int(min(width, height) * 0.06), fill=_rgba("#FFFFFF", 18))
        else:
            draw.rounded_rectangle((int(width * 0.05), int(height * 0.05), int(width * 0.95), int(height * 0.22)), radius=int(min(width, height) * 0.06), fill=_rgba(brand.primary_color or "#2F80ED", 26))
            draw.ellipse((int(width * 0.68), int(height * 0.68), int(width * 1.04), int(height * 1.02)), fill=_rgba(brand.secondary_color or "#56CCF2", 36))
        image.alpha_composite(background)
        image.alpha_composite(overlay)
        return False

    def _render_zones(
        self,
        draw: ImageDraw.ImageDraw,
        image: Image.Image,
        plan: dict[str, Any],
        brand: Brand,
        template: dict[str, Any],
        canvas_size: tuple[int, int],
        *,
        ai_background: bool = False,
        render_meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        zones: dict[str, Any] = {}
        order = ["logo", "qr"] if ai_background else ["logo", "headline", "subheadline", "hero_image", "bullets", "cta", "qr", "footer"]
        section_by_id = {section.get("id"): section for section in plan.get("layout", {}).get("sections", []) if section.get("id")}
        section_by_type = {section.get("type"): section for section in plan.get("layout", {}).get("sections", []) if section.get("type")}
        overlay_zones = _overlay_zone_from_config(plan.get("overlay_zones"), build_poster_overlay_zones(template, canvas_size))
        if ai_background:
            logger.debug("poster overlay zones: %s", overlay_zones)
        if render_meta is not None:
            render_meta["overlay_zones"] = overlay_zones
        for zone_name in order:
            plate_added = False
            if ai_background and zone_name in {"logo", "qr"}:
                zone = copy.deepcopy((overlay_zones.get(f"{zone_name}_zone") or overlay_zones.get(zone_name) or {}))
            else:
                zone = copy.deepcopy((template.get("zones") or {}).get(zone_name) or {})
            if not zone:
                continue
            box = _fit_box(zone, canvas_size)
            zones[zone_name] = {"type": zone.get("type", zone_name), "box": box}
            if zone_name == "logo":
                preview_meta = self._draw_logo(image, draw, box, brand, plan, preview_only=True)
                plate_box = tuple(preview_meta.get("asset_box") or box)
                plate_added = self._maybe_add_overlay_plate(image, box, brand=brand, zone_name=zone_name, asset_box=plate_box)
                logo_meta = self._draw_logo(image, draw, box, brand, plan, backing_plate_added=plate_added)
                if render_meta is not None:
                    render_meta["backing_plate_added"] = render_meta["backing_plate_added"] or plate_added
                    render_meta["logo_backing_plate_added"] = render_meta["logo_backing_plate_added"] or plate_added
                    render_meta.setdefault("asset_preprocessing", {})["logo"] = logo_meta
            elif zone_name == "headline":
                self._draw_text(draw, box, self._headline(plan, section_by_id, section_by_type), brand=brand, template=template, max_size=64, min_size=30, bold=True)
            elif zone_name == "subheadline":
                self._draw_text(draw, box, self._subheadline(plan, section_by_id, section_by_type), brand=brand, template=template, max_size=38, min_size=22, bold=False)
            elif zone_name == "hero_image":
                self._draw_hero(image, box, brand, plan, template)
            elif zone_name == "bullets":
                self._draw_bullets(draw, box, self._bullets(plan), brand)
            elif zone_name == "cta":
                self._draw_cta(draw, box, self._cta(plan), brand)
            elif zone_name == "qr":
                preview_meta = self._draw_qr(image, draw, box, brand, plan, preview_only=True)
                plate_box = tuple(preview_meta.get("asset_box") or box)
                plate_added = self._maybe_add_overlay_plate(image, box, brand=brand, zone_name=zone_name, asset_box=plate_box)
                qr_meta = self._draw_qr(image, draw, box, brand, plan, backing_plate_added=plate_added)
                if render_meta is not None:
                    render_meta["backing_plate_added"] = render_meta["backing_plate_added"] or plate_added
                    render_meta["qr_backing_plate_added"] = render_meta["qr_backing_plate_added"] or plate_added
                    render_meta.setdefault("asset_preprocessing", {})["qr"] = qr_meta
            elif zone_name == "footer" and not ai_background:
                footer_text = self._resolve_footer_text(plan, brand)
                if footer_text:
                    self._draw_footer(draw, box, brand, footer_text=footer_text)
                    if render_meta is not None:
                        render_meta.setdefault("asset_preprocessing", {})["footer"] = {"source": "renderer"}
        return zones

    def _headline(self, plan: dict[str, Any], section_by_id: dict[str, Any], section_by_type: dict[str, Any]) -> str:
        section = section_by_id.get("headline") or section_by_type.get("headline")
        if section and section.get("text"):
            return str(section["text"])
        return str(plan.get("title") or "Brand Story That Converts")

    def _subheadline(self, plan: dict[str, Any], section_by_id: dict[str, Any], section_by_type: dict[str, Any]) -> str:
        section = section_by_id.get("subheadline") or section_by_type.get("subheadline")
        if section and section.get("text"):
            return str(section["text"])
        if plan.get("subtitle"):
            return str(plan["subtitle"])
        notes = plan.get("notes") or []
        return str(notes[0]) if notes else "A branded, conversation-aware campaign asset."

    def _bullets(self, plan: dict[str, Any]) -> str:
        for block in plan.get("content_blocks", []):
            block_type = str(block.get("block_type") or "").lower()
            text = str(block.get("text") or "").strip()
            if text and ("bullet" in block_type or "list" in block_type):
                return "\n".join(f"- {part.strip()}" for part in text.splitlines() if part.strip())
        notes = plan.get("notes") or []
        if notes:
            return "\n".join(f"- {note}" for note in notes[:4])
        return "- Clear benefit\n- Strong offer\n- Simple next step"

    def _cta(self, plan: dict[str, Any]) -> str:
        if plan.get("cta"):
            return str(plan["cta"])
        return "Contact us today"

    def _maybe_add_overlay_plate(
        self,
        image: Image.Image,
        box: tuple[int, int, int, int],
        *,
        zone_name: str,
        brand: Brand,
        asset_box: tuple[int, int, int, int] | None = None,
    ) -> bool:
        plate_box = tuple(int(round(value)) for value in (asset_box or box))
        metrics = _zone_luminance(image, plate_box)
        if metrics["stddev"] < 34 and (metrics["mean"] <= 56 or metrics["mean"] >= 198):
            return False
        tint = (18, 24, 38, 108) if metrics["mean"] >= 128 else (255, 255, 255, 96)
        logger.debug("adding frosted plate for %s zone=%s mean=%.2f std=%.2f", zone_name, plate_box, metrics["mean"], metrics["stddev"])
        _add_frosted_plate(image, plate_box, tint=tint)
        return True

    def _draw_logo(self, image: Image.Image, draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], brand: Brand, plan: dict[str, Any], *, backing_plate_added: bool = False, preview_only: bool = False) -> dict[str, Any]:
        x0, y0, x1, y1 = box
        multi_assets = _multi_brand_asset_entries(plan, "logo")
        if len(multi_assets) > 1:
            spacing = max(6, int((x1 - x0) * 0.03))
            slot_width = max(1, ((x1 - x0) - spacing * (len(multi_assets) - 1)) // len(multi_assets))
            combined_actions: list[str] = []
            boxes: list[list[int]] = []
            cursor = x0
            for entry in multi_assets:
                try:
                    logo = Image.open(entry["path"]).convert("RGBA")
                    prep = smart_asset_prep(logo, asset_type="logo", target_box=(slot_width, y1 - y0))
                    logo = prep.image
                    paste_x = cursor
                    paste_y = y0
                    if not preview_only:
                        image.paste(logo, (paste_x, paste_y), logo)
                    combined_actions.extend(prep.actions)
                    boxes.append([paste_x, paste_y, paste_x + logo.width, paste_y + logo.height])
                    cursor += slot_width + spacing
                except Exception:
                    continue
            if boxes:
                return {
                    "source": "multi_brand_assets",
                    "actions": combined_actions or ["multi_brand_logo_group"],
                    "mode": "multi_asset",
                    "backing_plate_added": backing_plate_added,
                    "asset_box": boxes[0],
                    "asset_boxes": boxes,
                }
        logo_path = _asset_lookup_from_context(plan, "logo") or _asset_path(brand, "logo_asset_path")
        if logo_path:
            try:
                logo = Image.open(logo_path).convert("RGBA")
                prep = smart_asset_prep(logo, asset_type="logo", target_box=(x1 - x0, y1 - y0))
                logo = prep.image
                paste_x = x0
                paste_y = y0
                if not preview_only:
                    image.paste(logo, (paste_x, paste_y), logo)
                return {
                    "source": str(logo_path),
                    "actions": prep.actions,
                    "mode": "asset",
                    "asset_box": [paste_x, paste_y, paste_x + logo.width, paste_y + logo.height],
                }
            except Exception:
                pass
        initials = _initials(brand)
        font = _text_font(max(18, int((y1 - y0) * 0.34)), bold=True)
        tw, th = _bbox(draw, initials, font)
        total_width = tw + 12
        label = (brand.logo_placeholder or brand.name)[:30]
        label_font = _text_font(max(10, int((y1 - y0) * 0.12)))
        label_w, label_h = _bbox(draw, label, label_font)
        total_width = max(total_width, label_w)
        x_start = x0 + max(0, ((x1 - x0) - total_width) // 2)
        y_start = y0 + max(0, ((y1 - y0) - (th + label_h + 4)) // 2)
        if not preview_only:
            draw.text((x_start + max(0, (total_width - tw) // 2), y_start), initials, font=font, fill=_rgba("#FFFFFF"))
            draw.text((x_start + max(0, (total_width - label_w) // 2), y_start + th + 4), label, font=label_font, fill=_rgba("#FFFFFF", 220))
        return {
            "source": "brand_placeholder",
            "actions": ["generated_placeholder_logo"],
            "mode": "fallback",
            "backing_plate_added": backing_plate_added,
            "asset_box": [x_start, y_start, x_start + total_width, y_start + th + label_h + 4],
        }

    def _draw_text(
        self,
        draw: ImageDraw.ImageDraw,
        box: tuple[int, int, int, int],
        text: str,
        *,
        brand: Brand,
        template: dict[str, Any],
        max_size: int,
        min_size: int,
        bold: bool,
    ) -> None:
        if not text:
            return
        font, lines = _fit_text(draw, text, box, max_size=max_size, min_size=min_size, bold=bold)
        rendered = "\n".join(lines)
        width, height = _bbox(draw, rendered, font)
        x0, y0, x1, y1 = box
        y = y0 + max(0, ((y1 - y0) - height) // 2)
        bg = template.get("canvas", {}).get("background")
        fill = brand.primary_color if _lum(bg) >= 128 and brand.primary_color else "#FFFFFF" if _lum(bg) < 128 else "#1D1D1F"
        draw.multiline_text((x0, y), rendered, font=font, fill=_rgba(fill), spacing=8, align="left")

    def _draw_bullets(self, draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], text: str, brand: Brand) -> None:
        x0, y0, x1, y1 = box
        draw.rounded_rectangle(box, radius=22, fill=_rgba("#FFFFFF", 62))
        font, lines = _fit_text(draw, text, (x0 + 20, y0 + 16, x1 - 20, y1 - 16), max_size=28, min_size=18, bold=False)
        draw.multiline_text((x0 + 20, y0 + 16), "\n".join(lines), font=font, fill=_rgba("#1D1D1F"), spacing=8, align="left")
        draw.line((x0 + 20, y1 - 10, x1 - 20, y1 - 10), fill=_rgba(brand.secondary_color or "#56CCF2"), width=3)

    def _draw_cta(self, draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], text: str, brand: Brand) -> None:
        x0, y0, x1, y1 = box
        draw.rounded_rectangle(box, radius=26, fill=_rgba(brand.primary_color or "#2F80ED"))
        draw.rounded_rectangle((x0 + 6, y0 + 6, x1 - 6, y1 - 6), radius=22, outline=_rgba(brand.secondary_color or "#56CCF2", 200), width=2)
        font, lines = _fit_text(draw, text, (x0 + 12, y0 + 12, x1 - 12, y1 - 12), max_size=30, min_size=18, bold=True)
        rendered = "\n".join(lines)
        width, height = _bbox(draw, rendered, font)
        draw.multiline_text((x0 + (x1 - x0 - width) / 2, y0 + (y1 - y0 - height) / 2), rendered, font=font, fill=_rgba("#FFFFFF"), spacing=6, align="center")

    def _draw_qr(self, image: Image.Image, draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], brand: Brand, plan: dict[str, Any], *, backing_plate_added: bool = False, preview_only: bool = False) -> dict[str, Any]:
        x0, y0, x1, y1 = box
        size = min(x1 - x0, y1 - y0)
        multi_assets = _multi_brand_asset_entries(plan, "qr")
        if len(multi_assets) > 1:
            spacing = max(6, int((x1 - x0) * 0.03))
            slot_width = max(1, ((x1 - x0) - spacing * (len(multi_assets) - 1)) // len(multi_assets))
            combined_actions: list[str] = []
            boxes: list[list[int]] = []
            cursor = x0
            for entry in multi_assets:
                try:
                    qr = Image.open(entry["path"]).convert("RGBA")
                    prep = smart_asset_prep(qr, asset_type="qr", target_box=(slot_width, y1 - y0))
                    qr = prep.image
                    paste_x = cursor
                    paste_y = y1 - qr.height
                    if not preview_only:
                        image.paste(qr, (paste_x, paste_y), qr)
                    combined_actions.extend(prep.actions)
                    boxes.append([paste_x, paste_y, paste_x + qr.width, paste_y + qr.height])
                    cursor += slot_width + spacing
                except Exception:
                    continue
            if boxes:
                return {
                    "source": "multi_brand_assets",
                    "actions": combined_actions or ["multi_brand_qr_group"],
                    "mode": "multi_asset",
                    "backing_plate_added": backing_plate_added,
                    "asset_box": boxes[0],
                    "asset_boxes": boxes,
                }
        qr_path = _asset_lookup_from_context(plan, "qr") or _asset_path(brand, "qr_asset_path")
        if qr_path:
            try:
                qr = Image.open(qr_path).convert("RGBA")
                prep = smart_asset_prep(qr, asset_type="qr", target_box=(size, size))
                qr = prep.image
                paste_x = x0
                paste_y = y1 - qr.height
                if not preview_only:
                    image.paste(qr, (paste_x, paste_y), qr)
                return {
                    "source": str(qr_path),
                    "actions": prep.actions,
                    "mode": "asset",
                    "backing_plate_added": backing_plate_added,
                    "asset_box": [paste_x, paste_y, paste_x + qr.width, paste_y + qr.height],
                }
            except Exception:
                pass
        digest = hashlib.sha256(json.dumps({"brand": brand.slug, "cta": plan.get("cta"), "title": plan.get("title")}, sort_keys=True).encode("utf-8")).hexdigest()
        modules = 21
        cell = max(2, (size - 16) // modules)
        origin_x = x0 + (size - cell * modules) // 2
        origin_y = y0 + (size - cell * modules) // 2
        for row in range(modules):
            for col in range(modules):
                idx = (row * modules + col) % len(digest)
                if int(digest[idx], 16) % 2 == 1:
                    if not preview_only:
                        draw.rectangle((origin_x + col * cell, origin_y + row * cell, origin_x + (col + 1) * cell - 1, origin_y + (row + 1) * cell - 1), fill=_rgba(brand.primary_color or "#1D1D1F"))
        return {
            "source": "generated_placeholder_qr",
            "actions": ["generated_placeholder_qr"],
            "mode": "fallback",
            "backing_plate_added": backing_plate_added,
            "asset_box": [origin_x, origin_y, origin_x + cell * modules, origin_y + cell * modules],
        }

    def _resolve_footer_text(self, plan: dict[str, Any], brand: Brand) -> str:
        asset_context = plan.get("asset_context")
        footer = str(plan.get("footer_text") or "").strip()
        if footer:
            return footer
        if not bool(plan.get("use_db_contact_defaults", True)):
            return ""
        contact = brand.contact_info or {}
        parts = [brand.name]
        if isinstance(contact, dict):
            multi_brand_mode = bool(isinstance(asset_context, dict) and asset_context.get("multi_brand_mode"))
            for key in ("phone", "email", "website", "address"):
                value = contact.get(key)
                if multi_brand_mode and key == "address":
                    continue
                if value:
                    parts.append(str(value))
        return " | ".join(parts)

    def _draw_footer(self, draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], brand: Brand, *, footer_text: str) -> None:
        x0, y0, x1, y1 = box
        fill = _rgba("#FFFFFF", 102)
        draw.rounded_rectangle(box, radius=max(8, int((y1 - y0) * 0.18)), fill=fill, outline=_rgba(brand.secondary_color or "#56CCF2", 100), width=1)
        left_pad = max(10, int((x1 - x0) * 0.14))
        font, lines = _fit_text(draw, footer_text[:220], (x0 + left_pad, y0 + 4, x1 - 10, y1 - 4), max_size=max(12, int((y1 - y0) * 0.78)), min_size=9, bold=False)
        rendered = "\n".join(lines)
        width, height = _bbox(draw, rendered, font)
        draw.multiline_text((x1 - 10 - width, y0 + max(1, ((y1 - y0) - height) // 2)), rendered, font=font, fill=_rgba("#1D1D1F"), spacing=3, align="right")

    def _draw_hero(self, image: Image.Image, box: tuple[int, int, int, int], brand: Brand, plan: dict[str, Any], template: dict[str, Any]) -> None:
        x0, y0, x1, y1 = box
        width = x1 - x0
        height = y1 - y0
        hero = None
        hero_cfg = plan.get("hero_image")
        if isinstance(hero_cfg, dict):
            path_value = hero_cfg.get("path") or hero_cfg.get("file_path")
            if path_value:
                path = Path(str(path_value))
                if path.exists():
                    hero = Image.open(path).convert("RGBA")
                    hero = ImageOps.fit(hero, (width, height), method=RESAMPLING.LANCZOS, centering=(0.5, 0.5))
        if hero is None:
            hero = _default_hero((width, height), brand, template.get("template_id", "poster-basic"))
        mask = Image.new("L", (width, height), 0)
        mask_draw = ImageDraw.Draw(mask)
        mask_draw.rounded_rectangle((0, 0, width, height), radius=24, fill=255)
        frame = Image.new("RGBA", image.size, (0, 0, 0, 0))
        frame.paste(hero, (x0, y0), mask)
        image.alpha_composite(frame)
        outline = ImageDraw.Draw(image)
        outline.rounded_rectangle((x0, y0, x1, y1), radius=24, outline=_rgba(brand.primary_color or "#2F80ED", 180), width=3)


__all__ = ["PosterRenderer", "PosterRenderResult", "merge_poster_plan"]
