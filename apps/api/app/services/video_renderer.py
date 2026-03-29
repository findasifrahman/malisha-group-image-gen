from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import math
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageColor, ImageDraw, ImageFont, ImageOps

from app.core.config import get_settings
from app.models import Brand
from app.schemas.llm import VideoStoryboardPlan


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
        return (15, 23, 42, alpha)
    r, g, b = ImageColor.getrgb(color)
    return (r, g, b, alpha)


def _rgb(color: str | None) -> tuple[int, int, int]:
    r, g, b, _ = _rgba(color)
    return r, g, b


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _asset_path(brand: Brand, key: str) -> Path | None:
    contact = brand.contact_info or {}
    if isinstance(contact, dict):
        value = contact.get(key)
        if value:
            path = Path(str(value))
            if path.exists():
                return path
    return None


def _font(size: int, *, bold: bool = False) -> ImageFont.ImageFont:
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


def _normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", _normalize_whitespace(text))
    return [part.strip() for part in parts if part.strip()]


def _format_srt_timestamp(seconds: float) -> str:
    total_ms = int(round(seconds * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{ms:03}"


def _aspect_size(value: str | None) -> tuple[int, int]:
    mapping = {
        "16:9": (1920, 1080),
        "9:16": (1080, 1920),
        "1:1": (1080, 1080),
    }
    return mapping.get((value or "16:9").strip(), (1920, 1080))


def _block_text(block: dict[str, Any]) -> str:
    content = block.get("content")
    if isinstance(content, dict):
        if content.get("text"):
            return str(content["text"])
        if content.get("items") and isinstance(content["items"], list):
            return "\n".join(str(item) for item in content["items"])
        if content.get("value"):
            return str(content["value"])
    if block.get("text"):
        return str(block["text"])
    return ""


def _merge_visuals(previous: list[dict[str, Any]], current: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not previous:
        return current
    merged = copy.deepcopy(previous)
    seen = {item.get("type"): idx for idx, item in enumerate(merged) if item.get("type")}
    for item in current:
        idx = seen.get(item.get("type"))
        if idx is None:
            merged.append(copy.deepcopy(item))
            continue
        updated = copy.deepcopy(merged[idx])
        for key, value in item.items():
            if value not in (None, "", [], {}):
                updated[key] = value
        merged[idx] = updated
    return merged


def merge_video_storyboard(previous: dict[str, Any] | None, current: dict[str, Any], *, preserve_script: bool = True) -> dict[str, Any]:
    if not previous:
        return current
    merged = copy.deepcopy(previous)
    for key in ("title", "brand_id", "aspect_ratio", "target_duration_seconds", "cta"):
        value = current.get(key)
        if value not in (None, "", [], {}):
            merged[key] = value
    if current.get("voiceover"):
        merged_voice = merged.get("voiceover") or {}
        current_voice = current.get("voiceover") or {}
        for key, value in current_voice.items():
            if key == "script" and preserve_script:
                if value not in (None, "", [], {}):
                    merged_voice[key] = value
                elif merged_voice.get(key) in (None, "", [], {}):
                    merged_voice[key] = value
            elif value not in (None, "", [], {}):
                merged_voice[key] = value
        merged["voiceover"] = merged_voice
    if current.get("scenes"):
        current_scenes = {scene.get("scene_id"): scene for scene in current.get("scenes", []) if scene.get("scene_id")}
        merged_scenes: list[dict[str, Any]] = []
        for scene in merged.get("scenes", []):
            scene_id = scene.get("scene_id")
            if scene_id in current_scenes:
                updated = copy.deepcopy(scene)
                source = current_scenes[scene_id]
                for key, value in source.items():
                    if key == "visuals":
                        updated["visuals"] = _merge_visuals(updated.get("visuals", []), value or [])
                    elif value not in (None, "", [], {}):
                        updated[key] = value
                merged_scenes.append(updated)
            else:
                merged_scenes.append(copy.deepcopy(scene))
        for scene_id, scene in current_scenes.items():
            if not any(existing.get("scene_id") == scene_id for existing in merged_scenes):
                merged_scenes.append(copy.deepcopy(scene))
        merged["scenes"] = merged_scenes
    if current.get("music"):
        merged["music"] = {**(merged.get("music") or {}), **current.get("music", {})}
    return merged


@dataclass(slots=True)
class VideoRenderResult:
    artifact_dir: Path
    video_path: Path
    subtitles_path: Path
    audio_path: Path
    preview_path: Path
    manifest_path: Path
    frames_dir: Path
    checksum: str
    manifest: dict[str, Any]


class VideoRenderer:
    def __init__(self, storage_dir: Path | None = None) -> None:
        settings = get_settings()
        api_root = Path(__file__).resolve().parents[2]
        repo_root = api_root.parent.parent
        self.storage_dir = storage_dir or (repo_root / settings.video_storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.frames_root = self.storage_dir / settings.video_frames_dir
        self.frames_root.mkdir(parents=True, exist_ok=True)
        self.ffmpeg_path = self._resolve_ffmpeg_path(settings.video_ffmpeg_path)
        self.elevenlabs_api_key = settings.elevenlabs_api_key.strip()
        self.elevenlabs_voice_id_default = settings.elevenlabs_voice_id_default.strip()
        self.elevenlabs_api_base = settings.elevenlabs_api_base.rstrip("/")

    def _resolve_ffmpeg_path(self, configured_path: str) -> str:
        configured_path = (configured_path or "").strip()
        if configured_path and shutil.which(configured_path):
            return configured_path
        if shutil.which("ffmpeg"):
            return "ffmpeg"
        try:  # pragma: no cover - optional dependency path
            from imageio_ffmpeg import get_ffmpeg_exe  # type: ignore

            ffmpeg_exe = get_ffmpeg_exe()
            if ffmpeg_exe:
                return str(ffmpeg_exe)
        except Exception:
            pass
        return configured_path or "ffmpeg"

    def _build_plan(
        self,
        plan: VideoStoryboardPlan,
        previous_plan: dict[str, Any] | None,
        *,
        preserve_script: bool = True,
        revision_note: str | None = None,
    ) -> dict[str, Any]:
        payload = plan.model_dump(mode="json")
        if revision_note:
            payload.setdefault("notes", [])
            if revision_note not in payload["notes"]:
                payload["notes"].append(revision_note)
        if previous_plan:
            payload = merge_video_storyboard(previous_plan, payload, preserve_script=preserve_script)
        payload["scenes"] = self._normalize_scenes(payload.get("scenes") or [])
        payload["target_duration_seconds"] = self._resolve_target_duration(payload)
        payload["voiceover"] = self._normalize_voiceover(payload)
        return payload

    def _normalize_scenes(self, scenes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for index, scene in enumerate(scenes, start=1):
            item = copy.deepcopy(scene)
            item.setdefault("scene_id", f"scene-{index}")
            item["duration_seconds"] = max(1, _safe_int(item.get("duration_seconds"), 5))
            item.setdefault("caption", "")
            item.setdefault("visuals", [])
            normalized.append(item)
        return normalized

    def _resolve_target_duration(self, plan: dict[str, Any]) -> int:
        target = plan.get("target_duration_seconds")
        if target:
            return max(5, _safe_int(target, 15))
        total = sum(_safe_int(scene.get("duration_seconds"), 5) for scene in plan.get("scenes", []))
        return max(5, total + 3)

    def _normalize_voiceover(self, plan: dict[str, Any]) -> dict[str, Any]:
        voiceover = copy.deepcopy(plan.get("voiceover") or {})
        script = _normalize_whitespace(str(voiceover.get("script") or ""))
        if not script:
            script = " ".join(_block_text(block) for scene in plan.get("scenes", []) for block in scene.get("visuals", []))
        voiceover["script"] = script.strip() or " "
        voiceover.setdefault("provider", "elevenlabs")
        voiceover.setdefault("voice", self.elevenlabs_voice_id_default or "default")
        voiceover.setdefault("pace", "normal")
        return voiceover

    async def render(
        self,
        *,
        plan: VideoStoryboardPlan,
        brand: Brand,
        artifact_id: str,
        version_number: int,
        previous_plan: dict[str, Any] | None = None,
        preserve_script: bool = True,
        revision_note: str | None = None,
    ) -> VideoRenderResult:
        merged = self._build_plan(plan, previous_plan, preserve_script=preserve_script, revision_note=revision_note)
        aspect_ratio = str(merged.get("aspect_ratio") or "16:9")
        width, height = _aspect_size(aspect_ratio)
        total_duration = self._resolve_target_duration(merged)
        scenes = self._allocate_scene_durations(merged.get("scenes", []), total_duration)

        artifact_dir = self.storage_dir / str(artifact_id) / f"v{version_number:03d}"
        artifact_dir.mkdir(parents=True, exist_ok=True)
        frames_dir = artifact_dir / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)

        rendered_scenes = []
        for index, scene in enumerate(scenes, start=1):
            frame_path = frames_dir / f"scene-{index:02d}.png"
            self._render_scene_frame(frame_path, scene, brand=brand, width=width, height=height, scene_index=index, total=len(scenes))
            rendered_scenes.append(
                {
                    "scene_id": scene.get("scene_id"),
                    "duration_seconds": scene.get("duration_seconds"),
                    "frame_path": str(frame_path),
                    "caption": scene.get("caption"),
                }
            )

        outro_duration = 3
        outro_scene = {
            "scene_id": "logo-outro",
            "duration_seconds": outro_duration,
            "caption": merged.get("cta") or "Powered by Malisha Group",
            "visuals": [],
            "animation_notes": "Logo outro",
        }
        outro_path = frames_dir / "logo-outro.png"
        self._render_outro_frame(outro_path, brand=brand, width=width, height=height, cta=str(merged.get("cta") or "Powered by Malisha Group"))
        rendered_scenes.append(
            {
                "scene_id": outro_scene["scene_id"],
                "duration_seconds": outro_scene["duration_seconds"],
                "frame_path": str(outro_path),
                "caption": outro_scene["caption"],
            }
        )

        srt_path = artifact_dir / "subtitles.srt"
        subtitle_entries = self._build_subtitles(merged, scenes, outro_duration=outro_duration)
        srt_path.write_text("\n".join(subtitle_entries), encoding="utf-8")

        audio_path = artifact_dir / "voiceover.mp3"
        await self._build_voiceover_audio(audio_path, merged, total_duration=total_duration + outro_duration)

        segment_paths = []
        for idx, scene in enumerate(rendered_scenes, start=1):
            segment_path = artifact_dir / f"segment-{idx:02d}.mp4"
            await self._render_segment_video(scene["frame_path"], segment_path, duration=_safe_float(scene["duration_seconds"], 5), width=width, height=height)
            segment_paths.append(segment_path)

        concat_path = artifact_dir / "concat.txt"
        concat_lines = [f"file '{path.as_posix()}'" for path in segment_paths]
        concat_path.write_text("\n".join(concat_lines), encoding="utf-8")

        raw_video_path = artifact_dir / "raw_video.mp4"
        await self._concat_segments(concat_path, raw_video_path)

        final_video_path = artifact_dir / f"video-{_sha256({'artifact_id': artifact_id, 'version_number': version_number, 'plan': merged})[:12]}.mp4"
        await self._mux_audio_and_subtitles(raw_video_path, audio_path, srt_path, final_video_path)

        preview_frame = frames_dir / "preview.png"
        Image.open(rendered_scenes[0]["frame_path"]).save(preview_frame)

        checksum = _sha256(
            {
                "artifact_id": artifact_id,
                "version_number": version_number,
                "plan": merged,
                "brand": {"id": str(brand.id), "slug": brand.slug},
                "output": str(final_video_path),
            }
        )
        manifest = {
            "artifact_id": artifact_id,
            "version_number": version_number,
            "aspect_ratio": aspect_ratio,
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
            "scenes": rendered_scenes,
            "paths": {
                "video": str(final_video_path),
                "audio": str(audio_path),
                "subtitles": str(srt_path),
                "preview": str(preview_frame),
            },
            "checksum": checksum,
            "rendered_at": _now(),
        }
        manifest_path = artifact_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        return VideoRenderResult(
            artifact_dir=artifact_dir,
            video_path=final_video_path,
            subtitles_path=srt_path,
            audio_path=audio_path,
            preview_path=preview_frame,
            manifest_path=manifest_path,
            frames_dir=frames_dir,
            checksum=checksum,
            manifest=manifest,
        )

    def _allocate_scene_durations(self, scenes: list[dict[str, Any]], total_duration: int) -> list[dict[str, Any]]:
        items = self._normalize_scenes(scenes)
        if not items:
            return [{"scene_id": "scene-1", "duration_seconds": total_duration, "visuals": [], "caption": "No storyboard scenes were supplied."}]
        base_total = sum(scene["duration_seconds"] for scene in items)
        if base_total <= 0:
            return items
        if base_total == total_duration:
            return items
        scaled: list[dict[str, Any]] = []
        remaining = total_duration
        for index, scene in enumerate(items, start=1):
            if index == len(items):
                duration = max(1, remaining)
            else:
                duration = max(1, round(scene["duration_seconds"] * total_duration / base_total))
                remaining -= duration
            updated = copy.deepcopy(scene)
            updated["duration_seconds"] = duration
            scaled.append(updated)
        return scaled

    def _render_scene_frame(
        self,
        path: Path,
        scene: dict[str, Any],
        *,
        brand: Brand,
        width: int,
        height: int,
        scene_index: int,
        total: int,
    ) -> None:
        base = Image.new("RGBA", (width, height), _rgba(brand.primary_color or "#0F172A"))
        overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        draw.rectangle((0, 0, width, height), fill=_rgba(brand.primary_color or "#0F172A"))
        draw.ellipse((int(width * 0.72), int(height * 0.08), int(width * 1.05), int(height * 0.58)), fill=_rgba(brand.secondary_color or "#38BDF8", 58))
        draw.rounded_rectangle((int(width * 0.05), int(height * 0.12), int(width * 0.92), int(height * 0.88)), radius=int(min(width, height) * 0.035), fill=_rgba("#FFFFFF", 16), outline=_rgba("#FFFFFF", 24), width=2)
        self._draw_brand_logo(overlay, brand, x=int(width * 0.08), y=int(height * 0.08), w=int(width * 0.18), h=int(height * 0.1))
        text_color = "#FFFFFF"

        title = str(scene.get("title") or scene.get("caption") or f"Scene {scene_index}")
        caption = _normalize_whitespace(str(scene.get("caption") or ""))
        notes = _normalize_whitespace(str(scene.get("animation_notes") or ""))
        visuals = scene.get("visuals") or []
        self._draw_centered_text(overlay, title, (int(width * 0.08), int(height * 0.12), int(width * 0.84), int(height * 0.30)), size_range=(66, 34), bold=True, fill=text_color)
        if caption:
            self._draw_centered_text(overlay, caption, (int(width * 0.1), int(height * 0.32), int(width * 0.8), int(height * 0.42)), size_range=(34, 22), bold=False, fill=text_color)
        if visuals:
            first_visual = visuals[0] if isinstance(visuals[0], dict) else {}
            body = first_visual.get("text") or first_visual.get("label") or first_visual.get("title") or ""
            if body:
                self._draw_card(overlay, body, (int(width * 0.11), int(height * 0.48), int(width * 0.54), int(height * 0.78)), brand=brand)
        else:
            self._draw_card(
                overlay,
                notes or "Modern branded storytelling",
                (int(width * 0.11), int(height * 0.48), int(width * 0.54), int(height * 0.78)),
                brand=brand,
            )

        slide_index_box = (int(width * 0.84), int(height * 0.88), int(width * 0.95), int(height * 0.95))
        self._draw_badge(overlay, f"{scene_index}/{total}", slide_index_box, brand=brand)
        Image.alpha_composite(base, overlay).convert("RGB").save(path, format="PNG")

    def _render_outro_frame(self, path: Path, *, brand: Brand, width: int, height: int, cta: str) -> None:
        image = Image.new("RGBA", (width, height), _rgba(brand.primary_color or "#0F172A"))
        overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        draw.rounded_rectangle((int(width * 0.08), int(height * 0.18), int(width * 0.92), int(height * 0.82)), radius=int(min(width, height) * 0.04), fill=_rgba("#FFFFFF", 20), outline=_rgba("#FFFFFF", 36), width=3)
        self._draw_brand_logo(overlay, brand, x=int(width * 0.4), y=int(height * 0.16), w=int(width * 0.2), h=int(height * 0.1))
        self._draw_centered_text(overlay, brand.logo_placeholder or brand.name, (int(width * 0.1), int(height * 0.24), int(width * 0.9), int(height * 0.42)), size_range=(72, 36), bold=True, fill="#FFFFFF")
        self._draw_centered_text(overlay, cta, (int(width * 0.12), int(height * 0.44), int(width * 0.88), int(height * 0.62)), size_range=(42, 22), bold=False, fill="#FFFFFF")
        self._draw_footer_mark(overlay, brand, width=width, height=height)
        Image.alpha_composite(image, overlay).convert("RGB").save(path, format="PNG")

    def _draw_brand_logo(self, image: Image.Image, brand: Brand, *, x: int, y: int, w: int, h: int) -> None:
        path = _asset_path(brand, "logo_asset_path")
        if not path:
            return
        try:
            logo = Image.open(path).convert("RGBA")
            logo = ImageOps.contain(logo, (w, h), method=RESAMPLING.LANCZOS)
            image.paste(logo, (x + max(0, (w - logo.width) // 2), y + max(0, (h - logo.height) // 2)), logo)
        except Exception:
            return

    def _draw_footer_mark(self, image: Image.Image, brand: Brand, *, width: int, height: int) -> None:
        draw = ImageDraw.Draw(image)
        draw.line((int(width * 0.12), int(height * 0.72), int(width * 0.88), int(height * 0.72)), fill=_rgba(brand.secondary_color or "#38BDF8"), width=4)
        font = _font(max(20, int(min(width, height) * 0.028)))
        footer = _normalize_whitespace(" | ".join(part for part in [brand.name, brand.contact_info.get("email") if isinstance(brand.contact_info, dict) else None] if part))
        bbox = draw.textbbox((0, 0), footer, font=font)
        draw.text((int((width - (bbox[2] - bbox[0])) / 2), int(height * 0.76)), footer, font=font, fill=_rgba("#FFFFFF", 220))

    def _draw_card(self, image: Image.Image, text: str, box: tuple[int, int, int, int], *, brand: Brand) -> None:
        draw = ImageDraw.Draw(image)
        x0, y0, x1, y1 = box
        draw.rounded_rectangle(box, radius=24, fill=_rgba("#FFFFFF", 48), outline=_rgba("#FFFFFF", 110), width=2)
        font, lines = self._fit_text(draw, text, box, max_size=30, min_size=18, bold=False)
        rendered = "\n".join(lines)
        tw, th = self._text_size(draw, rendered, font)
        draw.multiline_text((x0 + (x1 - x0 - tw) / 2, y0 + (y1 - y0 - th) / 2), rendered, font=font, fill=_rgba("#FFFFFF"), align="center", spacing=6)

    def _draw_badge(self, image: Image.Image, text: str, box: tuple[int, int, int, int], *, brand: Brand) -> None:
        draw = ImageDraw.Draw(image)
        x0, y0, x1, y1 = box
        draw.rounded_rectangle(box, radius=18, fill=_rgba(brand.secondary_color or "#38BDF8", 220))
        font = _font(max(18, int((y1 - y0) * 0.48)), bold=True)
        tw, th = self._text_size(draw, text, font)
        draw.text((x0 + (x1 - x0 - tw) / 2, y0 + (y1 - y0 - th) / 2), text, font=font, fill=_rgba("#FFFFFF"))

    def _draw_centered_text(
        self,
        image: Image.Image,
        text: str,
        box: tuple[int, int, int, int],
        *,
        size_range: tuple[int, int],
        bold: bool,
        fill: str,
    ) -> None:
        draw = ImageDraw.Draw(image)
        font, lines = self._fit_text(draw, text, box, max_size=size_range[0], min_size=size_range[1], bold=bold)
        rendered = "\n".join(lines)
        tw, th = self._text_size(draw, rendered, font)
        x0, y0, x1, y1 = box
        draw.multiline_text((x0 + (x1 - x0 - tw) / 2, y0 + (y1 - y0 - th) / 2), rendered, font=font, fill=_rgba(fill), spacing=8, align="center")

    def _fit_text(
        self,
        draw: ImageDraw.ImageDraw,
        text: str,
        box: tuple[int, int, int, int],
        *,
        max_size: int,
        min_size: int,
        bold: bool,
    ) -> tuple[ImageFont.ImageFont, list[str]]:
        x0, y0, x1, y1 = box
        max_width = max(10, x1 - x0)
        max_height = max(10, y1 - y0)
        text = _normalize_whitespace(text)
        if not text:
            return _font(min_size, bold=bold), [""]
        for size in range(max_size, min_size - 1, -1):
            font = _font(size, bold=bold)
            lines = self._wrap_text(draw, text, font, max_width)
            tw, th = self._text_size(draw, "\n".join(lines), font)
            if tw <= max_width and th <= max_height:
                return font, lines
        font = _font(min_size, bold=bold)
        lines = self._wrap_text(draw, text, font, max_width)
        while lines and self._text_size(draw, "\n".join(lines), font)[1] > max_height:
            if len(lines) == 1:
                break
            lines = lines[:-1]
        return font, lines or [text[:24] + "..."]

    def _wrap_text(self, draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
        wrapped: list[str] = []
        for paragraph in text.splitlines() or [""]:
            words = paragraph.split()
            if not words:
                wrapped.append("")
                continue
            current = words[0]
            for word in words[1:]:
                candidate = f"{current} {word}"
                if self._text_size(draw, candidate, font)[0] <= max_width:
                    current = candidate
                else:
                    wrapped.append(current)
                    current = word
            wrapped.append(current)
        return wrapped

    def _text_size(self, draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, spacing: int = 6) -> tuple[int, int]:
        if not text:
            return (0, 0)
        left, top, right, bottom = draw.multiline_textbbox((0, 0), text, font=font, spacing=spacing)
        return right - left, bottom - top

    async def _build_voiceover_audio(self, output_path: Path, plan: dict[str, Any], *, total_duration: int) -> None:
        script = str(plan.get("voiceover", {}).get("script") or "").strip()
        voice_id = str(plan.get("voiceover", {}).get("voice") or self.elevenlabs_voice_id_default or "")
        if self.elevenlabs_api_key and voice_id and script:
            await self._fetch_elevenlabs_audio(output_path, voice_id=voice_id, script=script, pace=str(plan.get("voiceover", {}).get("pace") or "normal"))
            return
        await self._generate_silent_audio(output_path, total_duration=total_duration)

    async def _fetch_elevenlabs_audio(self, output_path: Path, *, voice_id: str, script: str, pace: str) -> None:
        endpoint = f"{self.elevenlabs_api_base}/v1/text-to-speech/{voice_id}"
        payload = {
            "text": script,
            "model_id": "eleven_multilingual_v2",
            "voice_settings": {
                "stability": 0.45,
                "similarity_boost": 0.75,
                "style": 0.35,
                "use_speaker_boost": True,
            },
        }
        headers = {
            "xi-api-key": self.elevenlabs_api_key,
            "accept": "audio/mpeg",
            "content-type": "application/json",
        }
        timeout = httpx.Timeout(120.0)
        async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
            response = await client.post(endpoint, json=payload)
            response.raise_for_status()
            output_path.write_bytes(response.content)

    async def _generate_silent_audio(self, output_path: Path, *, total_duration: int) -> None:
        cmd = [
            self.ffmpeg_path,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:cl=stereo",
            "-t",
            str(max(1, total_duration)),
            "-q:a",
            "9",
            "-acodec",
            "libmp3lame",
            str(output_path),
        ]
        await self._run_ffmpeg(cmd)

    async def _render_segment_video(self, image_path: str, output_path: Path, *, duration: float, width: int, height: int) -> None:
        cmd = [
            self.ffmpeg_path,
            "-y",
            "-loop",
            "1",
            "-i",
            image_path,
            "-t",
            f"{duration:.3f}",
            "-vf",
            f"scale={width}:{height},format=yuv420p",
            "-r",
            "30",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(output_path),
        ]
        await self._run_ffmpeg(cmd)

    async def _concat_segments(self, concat_path: Path, output_path: Path) -> None:
        cmd = [
            self.ffmpeg_path,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_path),
            "-c",
            "copy",
            str(output_path),
        ]
        await self._run_ffmpeg(cmd)

    async def _mux_audio_and_subtitles(self, video_path: Path, audio_path: Path, srt_path: Path, output_path: Path) -> None:
        cmd = [
            self.ffmpeg_path,
            "-y",
            "-i",
            str(video_path),
            "-i",
            str(audio_path),
            "-i",
            str(srt_path),
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-c:s",
            "mov_text",
            "-shortest",
            str(output_path),
        ]
        await self._run_ffmpeg(cmd)

    async def _run_ffmpeg(self, cmd: list[str]) -> None:
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(
                f"ffmpeg failed ({proc.returncode}): {stderr.decode('utf-8', errors='ignore') or stdout.decode('utf-8', errors='ignore')}"
            )

    def _build_subtitles(self, plan: dict[str, Any], scenes: list[dict[str, Any]], *, outro_duration: int) -> list[str]:
        entries: list[str] = []
        cursor = 0.0
        script = _normalize_whitespace(str(plan.get("voiceover", {}).get("script") or ""))
        chunks = _split_sentences(script) if script else [scene.get("caption") or scene.get("scene_id") for scene in scenes]
        if not chunks:
            chunks = [plan.get("title") or "Storyboard"]
        total_voice = max(1.0, sum(_safe_float(scene.get("duration_seconds"), 1.0) for scene in scenes))
        for index, chunk in enumerate(chunks, start=1):
            duration = max(1.0, min(6.0, len(chunk) / 18.0))
            if cursor + duration > total_voice:
                duration = max(1.0, total_voice - cursor)
            entries.extend(self._srt_entry(index, cursor, cursor + duration, chunk))
            cursor += duration
        outro_start = cursor
        outro_caption = str(plan.get("cta") or "Powered by Malisha Group")
        entries.extend(self._srt_entry(len(entries) // 4 + 1, outro_start, outro_start + outro_duration, outro_caption))
        return entries

    def _srt_entry(self, index: int, start: float, end: float, text: str) -> list[str]:
        safe_text = _normalize_whitespace(text) or " "
        return [
            str(index),
            f"{_format_srt_timestamp(start)} --> {_format_srt_timestamp(end)}",
            safe_text,
            "",
        ]


__all__ = ["VideoRenderer", "VideoRenderResult", "merge_video_storyboard"]
