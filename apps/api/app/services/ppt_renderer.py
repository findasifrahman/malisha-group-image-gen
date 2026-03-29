from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from app.core.config import get_settings
from app.models import Brand
from app.schemas.llm import PPTPlan


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _hex_to_rgb(value: str | None) -> tuple[int, int, int]:
    if not value:
        return (31, 41, 55)
    value = value.strip().lstrip("#")
    if len(value) != 6:
        return (31, 41, 55)
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _rgb_color(value: str | None) -> RGBColor:
    r, g, b = _hex_to_rgb(value)
    return RGBColor(r, g, b)


def _asset_path(brand: Brand, key: str) -> Path | None:
    contact = brand.contact_info or {}
    if isinstance(contact, dict):
        value = contact.get(key)
        if value:
            path = Path(str(value))
            if path.exists():
                return path
    return None


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _slide_title(slide_data: dict[str, Any]) -> str:
    title = str(slide_data.get("title") or "").strip()
    subtitle = str(slide_data.get("subtitle") or "").strip()
    if subtitle:
        return f"{title} | {subtitle}"
    return title or "Slide"


def _merge_blocks(previous: list[dict[str, Any]], current: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not previous:
        return current
    merged = copy.deepcopy(previous)
    index_by_type = {block.get("type"): idx for idx, block in enumerate(merged) if block.get("type")}
    for block in current:
        idx = index_by_type.get(block.get("type"))
        if idx is None:
            merged.append(copy.deepcopy(block))
            continue
        updated = copy.deepcopy(merged[idx])
        for key, value in block.items():
            if value not in (None, "", [], {}):
                updated[key] = value
        merged[idx] = updated
    return merged


def merge_ppt_plan(previous: dict[str, Any] | None, current: dict[str, Any], *, preserve_theme: bool = True) -> dict[str, Any]:
    if not previous:
        return current
    merged = copy.deepcopy(previous)
    for key in ("title", "brand_id", "language", "audience"):
        value = current.get(key)
        if value not in (None, "", [], {}):
            merged[key] = value
    if not preserve_theme and current.get("theme"):
        merged["theme"] = current["theme"]
    elif not merged.get("theme"):
        merged["theme"] = current.get("theme")
    current_slides = {slide.get("slide_number"): slide for slide in current.get("slides", []) if slide.get("slide_number")}
    merged_slides: list[dict[str, Any]] = []
    for slide in merged.get("slides", []):
        number = slide.get("slide_number")
        if number in current_slides:
            updated = copy.deepcopy(slide)
            source = current_slides[number]
            for key, value in source.items():
                if key == "blocks":
                    updated["blocks"] = _merge_blocks(updated.get("blocks", []), value or [])
                elif value not in (None, "", [], {}):
                    updated[key] = value
            merged_slides.append(updated)
        else:
            merged_slides.append(copy.deepcopy(slide))
    for number, slide in current_slides.items():
        if not any(existing.get("slide_number") == number for existing in merged_slides):
            merged_slides.append(copy.deepcopy(slide))
    merged["slides"] = sorted(merged_slides, key=lambda item: _safe_int(item.get("slide_number"), 999))
    merged["slide_count"] = len(merged["slides"])
    return merged


@dataclass(slots=True)
class PPTRenderResult:
    artifact_dir: Path
    pptx_path: Path
    manifest_path: Path
    checksum: str
    slide_count: int
    template_id: str
    manifest: dict[str, Any]


class PPTRenderer:
    def __init__(self, storage_dir: Path | None = None) -> None:
        settings = get_settings()
        api_root = Path(__file__).resolve().parents[2]
        repo_root = api_root.parent.parent
        self.storage_dir = storage_dir or (repo_root / "storage" / "ppt")
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.max_slides = settings.max_ppt_slides

    def _build_plan(self, plan: PPTPlan, previous_plan: dict[str, Any] | None, preserve_theme: bool, revision_note: str | None) -> dict[str, Any]:
        payload = plan.model_dump(mode="json")
        if revision_note:
            payload.setdefault("notes", [])
            payload["notes"].append(revision_note)
        if previous_plan:
            payload = merge_ppt_plan(previous_plan, payload, preserve_theme=preserve_theme)
        payload["slide_count"] = min(len(payload.get("slides", [])), self.max_slides)
        payload["slides"] = payload.get("slides", [])[: self.max_slides]
        return payload

    def render(
        self,
        *,
        plan: PPTPlan,
        brand: Brand,
        artifact_id: str,
        version_number: int,
        previous_plan: dict[str, Any] | None = None,
        preserve_theme: bool = True,
        revision_note: str | None = None,
    ) -> PPTRenderResult:
        merged = self._build_plan(plan, previous_plan, preserve_theme, revision_note)
        theme = merged.get("theme") or {}
        template_id = str(theme.get("template_id") or "ppt-basic")
        colors = list(theme.get("colors") or [])
        primary = colors[0] if colors else brand.primary_color or "#2563EB"
        secondary = colors[1] if len(colors) > 1 else brand.secondary_color or "#10B981"
        accent = colors[2] if len(colors) > 2 else "#111827"
        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)

        slides = merged.get("slides", [])
        manifest_slides = []
        for slide_data in slides[: self.max_slides]:
            slide = prs.slides.add_slide(prs.slide_layouts[6])
            self._apply_background(slide, primary=primary, secondary=secondary, theme_id=template_id)
            self._draw_header(slide, brand=brand, title=merged.get("title", ""), primary=primary, template_id=template_id, slide_data=slide_data)
            layout_type = str(slide_data.get("layout_type") or "content")
            if layout_type == "cover":
                self._cover(slide, slide_data, brand=brand, primary=primary, secondary=secondary, accent=accent)
            elif layout_type in {"services", "market"}:
                self._card_grid(slide, slide_data, brand=brand, primary=primary, secondary=secondary, accent=accent, two_col=layout_type == "market")
            elif layout_type == "process":
                self._timeline(slide, slide_data, brand=brand, primary=primary, secondary=secondary)
            elif layout_type == "pricing":
                self._pricing(slide, slide_data, brand=brand, primary=primary, secondary=secondary)
            elif layout_type == "cta":
                self._cta(slide, slide_data, brand=brand, primary=primary, secondary=secondary, accent=accent)
            elif layout_type == "image":
                self._image_slide(slide, slide_data, brand=brand, primary=primary, secondary=secondary)
            elif layout_type == "comparison":
                self._comparison(slide, slide_data, brand=brand, primary=primary, secondary=secondary)
            else:
                self._content(slide, slide_data, brand=brand, primary=primary, secondary=secondary)
            self._footer(slide, brand=brand, primary=primary, secondary=secondary, slide_number=_safe_int(slide_data.get("slide_number"), 0))
            manifest_slides.append({"slide_number": slide_data.get("slide_number"), "layout_type": layout_type, "title": slide_data.get("title"), "blocks": slide_data.get("blocks", [])})

        checksum = _sha256({"artifact_id": artifact_id, "version_number": version_number, "plan": merged, "brand": {"id": str(brand.id), "slug": brand.slug}})
        artifact_dir = self.storage_dir / str(artifact_id) / f"v{version_number:03d}"
        artifact_dir.mkdir(parents=True, exist_ok=True)
        pptx_path = artifact_dir / f"deck-{checksum[:12]}.pptx"
        manifest_path = artifact_dir / "manifest.json"
        prs.save(pptx_path)

        manifest = {
            "artifact_id": artifact_id,
            "version_number": version_number,
            "template_id": template_id,
            "slide_count": len(manifest_slides),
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
            "slides": manifest_slides,
            "paths": {"pptx": str(pptx_path)},
            "checksum": checksum,
            "rendered_at": _now(),
        }
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        return PPTRenderResult(
            artifact_dir=artifact_dir,
            pptx_path=pptx_path,
            manifest_path=manifest_path,
            checksum=checksum,
            slide_count=len(manifest_slides),
            template_id=template_id,
            manifest=manifest,
        )

    def _apply_background(self, slide, *, primary: str, secondary: str, theme_id: str) -> None:
        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = _rgb_color("#F7F8FC" if theme_id != "dark" else "#0F172A")
        line = slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.18))
        line.fill.solid()
        line.line.fill.background()
        line.fill.fore_color.rgb = _rgb_color(primary)
        line.line.color.rgb = _rgb_color(primary)
        accent = slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.RECTANGLE, Inches(12.55), Inches(0), Inches(0.78), Inches(0.18))
        accent.fill.solid()
        accent.fill.fore_color.rgb = _rgb_color(secondary)
        accent.line.fill.background()

    def _draw_header(self, slide, *, brand: Brand, title: str, primary: str, template_id: str, slide_data: dict[str, Any]) -> None:
        logo_path = _asset_path(brand, "logo_asset_path")
        if logo_path:
            try:
                slide.shapes.add_picture(str(logo_path), Inches(11.95), Inches(0.18), width=Inches(0.9), height=Inches(0.4))
            except Exception:
                pass
        shape = slide.shapes.add_textbox(Inches(0.55), Inches(0.34), Inches(11.8), Inches(0.5))
        text = shape.text_frame
        text.word_wrap = True
        p = text.paragraphs[0]
        r = p.add_run()
        r.text = title or brand.name
        r.font.size = Pt(12)
        r.font.bold = True
        r.font.color.rgb = _rgb_color(primary)
        p.alignment = PP_ALIGN.LEFT
        shape2 = slide.shapes.add_textbox(Inches(0.55), Inches(0.6), Inches(11.8), Inches(0.4))
        tf = shape2.text_frame
        tf.word_wrap = True
        p2 = tf.paragraphs[0]
        r2 = p2.add_run()
        r2.text = brand.logo_placeholder or brand.name
        r2.font.size = Pt(9)
        r2.font.color.rgb = _rgb_color("#6B7280")
        p2.alignment = PP_ALIGN.RIGHT

    def _footer(self, slide, *, brand: Brand, primary: str, secondary: str, slide_number: int) -> None:
        line = slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.RECTANGLE, Inches(0.55), Inches(7.0), Inches(12.2), Inches(0.04))
        line.fill.solid()
        line.fill.fore_color.rgb = _rgb_color(secondary)
        line.line.fill.background()
        foot = slide.shapes.add_textbox(Inches(0.55), Inches(7.05), Inches(11.5), Inches(0.2))
        tf = foot.text_frame
        contact = brand.contact_info if isinstance(brand.contact_info, dict) else {}
        email = contact.get("email", "")
        phone = contact.get("phone", "")
        website = contact.get("website", "")
        footer_text = " | ".join(str(part) for part in [brand.name, phone or email, website] if part)
        tf.text = footer_text
        tf.paragraphs[0].font.size = Pt(8)
        tf.paragraphs[0].font.color.rgb = _rgb_color("#6B7280")
        num = slide.shapes.add_textbox(Inches(12.2), Inches(7.05), Inches(0.5), Inches(0.2))
        ntf = num.text_frame
        ntf.text = str(slide_number)
        ntf.paragraphs[0].font.size = Pt(8)
        ntf.paragraphs[0].font.color.rgb = _rgb_color(primary)
        ntf.paragraphs[0].alignment = PP_ALIGN.RIGHT

    def _content(self, slide, slide_data: dict[str, Any], *, brand: Brand, primary: str, secondary: str) -> None:
        title = str(slide_data.get("title") or "")
        subtitle = str(slide_data.get("subtitle") or "")
        self._hero_text(slide, title, subtitle, primary=primary, secondary=secondary, x=0.7, y=1.0, w=11.8, h=1.4)
        blocks = slide_data.get("blocks") or []
        y = 2.8
        for block in blocks[:3]:
            self._card(slide, x=0.75, y=y, w=11.8, h=0.8, title=block.get("type", "").title(), body=self._block_text(block), primary=primary, secondary=secondary)
            y += 0.95

    def _cover(self, slide, slide_data: dict[str, Any], *, brand: Brand, primary: str, secondary: str, accent: str) -> None:
        title = str(slide_data.get("title") or "Title")
        subtitle = str(slide_data.get("subtitle") or slide_data.get("speaker_notes") or "")
        self._hero_text(slide, title, subtitle, primary=primary, secondary=secondary, x=0.75, y=1.25, w=7.2, h=2.4, size=24)
        self._card(slide, x=8.25, y=1.15, w=4.1, h=4.6, title=brand.name, body=brand.description or brand.voice_tone or "Branded presentation", primary=primary, secondary=secondary)
        self._bullet_list(slide, x=0.95, y=3.9, w=6.9, h=1.5, items=self._items_from_blocks(slide_data.get("blocks") or []), primary=primary, secondary=secondary)

    def _card_grid(self, slide, slide_data: dict[str, Any], *, brand: Brand, primary: str, secondary: str, accent: str, two_col: bool = False) -> None:
        blocks = self._items_from_blocks(slide_data.get("blocks") or [])
        cols = 2 if two_col else 3
        cell_w = 12.0 / cols
        for idx, item in enumerate(blocks[: cols * 2]):
            row = idx // cols
            col = idx % cols
            x = 0.7 + col * cell_w
            y = 1.35 + row * 1.95
            self._card(slide, x=x, y=y, w=cell_w - 0.22, h=1.65, title=item["title"], body=item["body"], primary=primary, secondary=secondary)

    def _timeline(self, slide, slide_data: dict[str, Any], *, brand: Brand, primary: str, secondary: str) -> None:
        items = self._items_from_blocks(slide_data.get("blocks") or [])
        y = 1.5
        x = 0.95
        for idx, item in enumerate(items[:5]):
            dot = slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.OVAL, Inches(x), Inches(y), Inches(0.18), Inches(0.18))
            dot.fill.solid()
            dot.fill.fore_color.rgb = _rgb_color(primary if idx % 2 == 0 else secondary)
            dot.line.fill.background()
            self._card(slide, x=x + 0.35, y=y - 0.1, w=11.1, h=0.8, title=item["title"], body=item["body"], primary=primary, secondary=secondary)
            y += 1.0

    def _pricing(self, slide, slide_data: dict[str, Any], *, brand: Brand, primary: str, secondary: str) -> None:
        items = self._items_from_blocks(slide_data.get("blocks") or [])
        while len(items) < 3:
            items.append({"title": "Package", "body": "Describe your offer here"})
        widths = [3.75, 3.75, 3.75]
        for idx, item in enumerate(items[:3]):
            x = 0.65 + idx * 4.1
            self._card(slide, x=x, y=1.5, w=widths[idx], h=4.7, title=item["title"], body=item["body"], primary=primary, secondary=secondary, price_hint=True)

    def _cta(self, slide, slide_data: dict[str, Any], *, brand: Brand, primary: str, secondary: str, accent: str) -> None:
        title = str(slide_data.get("title") or "Ready to begin?")
        body = self._block_text((slide_data.get("blocks") or [{}])[0]) if slide_data.get("blocks") else "Connect with the team to move forward."
        self._hero_text(slide, title, body, primary=primary, secondary=secondary, x=0.85, y=1.1, w=7.0, h=2.2, size=26)
        self._card(slide, x=8.4, y=1.2, w=3.9, h=3.4, title=brand.name, body=brand.contact_info.get("phone", "") or brand.contact_info.get("email", ""), primary=primary, secondary=secondary)
        self._button(slide, x=0.95, y=4.5, w=2.5, h=0.62, label=slide_data.get("speaker_notes") or "Get in touch", primary=primary, secondary=secondary)

    def _image_slide(self, slide, slide_data: dict[str, Any], *, brand: Brand, primary: str, secondary: str) -> None:
        self._hero_text(slide, str(slide_data.get("title") or "Image Focus"), str(slide_data.get("subtitle") or ""), primary=primary, secondary=secondary, x=0.75, y=0.95, w=11.2, h=0.9, size=28)
        self._card(slide, x=0.85, y=1.9, w=11.7, h=4.4, title="Image / Visual", body="Place the generated or curated visual here.", primary=primary, secondary=secondary)

    def _comparison(self, slide, slide_data: dict[str, Any], *, brand: Brand, primary: str, secondary: str) -> None:
        items = self._items_from_blocks(slide_data.get("blocks") or [])
        left = items[0] if items else {"title": "Option A", "body": "Benefits"}
        right = items[1] if len(items) > 1 else {"title": "Option B", "body": "Benefits"}
        self._card(slide, x=0.8, y=1.5, w=5.75, h=4.5, title=left["title"], body=left["body"], primary=primary, secondary=secondary)
        self._card(slide, x=6.9, y=1.5, w=5.75, h=4.5, title=right["title"], body=right["body"], primary=primary, secondary=secondary)

    def _card(self, slide, *, x: float, y: float, w: float, h: float, title: str, body: str, primary: str, secondary: str, price_hint: bool = False) -> None:
        shape = slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
        shape.fill.solid()
        shape.fill.fore_color.rgb = _rgb_color("#FFFFFF")
        shape.line.color.rgb = _rgb_color(secondary)
        shape.line.width = Pt(1.25)
        accent = slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(0.12))
        accent.fill.solid()
        accent.fill.fore_color.rgb = _rgb_color(primary)
        accent.line.fill.background()
        tf = shape.text_frame
        tf.clear()
        tf.word_wrap = True
        tf.margin_left = Pt(10)
        tf.margin_right = Pt(10)
        tf.margin_top = Pt(12)
        tf.margin_bottom = Pt(12)
        p = tf.paragraphs[0]
        r = p.add_run()
        r.text = title
        r.font.bold = True
        r.font.size = Pt(20 if not price_hint else 22)
        r.font.color.rgb = _rgb_color(primary)
        p.space_after = Pt(6)
        p.alignment = PP_ALIGN.LEFT
        p2 = tf.add_paragraph()
        r2 = p2.add_run()
        r2.text = body
        r2.font.size = Pt(11 if not price_hint else 12)
        r2.font.color.rgb = _rgb_color("#334155")
        p2.alignment = PP_ALIGN.LEFT

    def _button(self, slide, *, x: float, y: float, w: float, h: float, label: str, primary: str, secondary: str) -> None:
        shape = slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
        shape.fill.solid()
        shape.fill.fore_color.rgb = _rgb_color(primary)
        shape.line.color.rgb = _rgb_color(secondary)
        tf = shape.text_frame
        tf.text = label
        tf.paragraphs[0].alignment = PP_ALIGN.CENTER
        tf.paragraphs[0].font.size = Pt(12)
        tf.paragraphs[0].font.bold = True
        tf.paragraphs[0].font.color.rgb = _rgb_color("#FFFFFF")

    def _bullet_list(self, slide, *, x: float, y: float, w: float, h: float, items: list[dict[str, str]], primary: str, secondary: str) -> None:
        box = slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
        box.fill.solid()
        box.fill.fore_color.rgb = _rgb_color("#FFFFFF")
        box.line.color.rgb = _rgb_color(secondary)
        tf = box.text_frame
        tf.clear()
        for idx, item in enumerate(items[:4]):
            p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
            p.level = 0
            p.text = f"{item['title']}: {item['body']}"
            p.font.size = Pt(11)
            p.font.color.rgb = _rgb_color("#334155")

    def _hero_text(self, slide, title: str, body: str, *, primary: str, secondary: str, x: float, y: float, w: float, h: float, size: int = 22) -> None:
        box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        tf = box.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.TOP
        p = tf.paragraphs[0]
        r = p.add_run()
        r.text = title
        r.font.size = Pt(size)
        r.font.bold = True
        r.font.color.rgb = _rgb_color(primary)
        p.alignment = PP_ALIGN.LEFT
        p2 = tf.add_paragraph()
        r2 = p2.add_run()
        r2.text = body
        r2.font.size = Pt(12)
        r2.font.color.rgb = _rgb_color("#475569")
        p2.alignment = PP_ALIGN.LEFT

    def _items_from_blocks(self, blocks: list[dict[str, Any]]) -> list[dict[str, str]]:
        items: list[dict[str, str]] = []
        for block in blocks:
            text = self._block_text(block).strip()
            if not text:
                continue
            title = str(block.get("type") or "Point").title()
            lines = [line.strip("-* ").strip() for line in text.splitlines() if line.strip()]
            if lines:
                items.append({"title": title, "body": "\n".join(lines[:3])})
            else:
                items.append({"title": title, "body": text})
        if not items:
            items = [{"title": "Key Point", "body": "Add concise content blocks to shape this slide."}]
        return items

    def _block_text(self, block: dict[str, Any]) -> str:
        content = block.get("content")
        if isinstance(content, dict):
            if content.get("text"):
                return str(content["text"])
            if content.get("items") and isinstance(content["items"], list):
                return "\n".join(str(item) for item in content["items"])
            if content.get("left") or content.get("right"):
                return f"{content.get('left', '')}\n{content.get('right', '')}"
            if content.get("value"):
                return str(content["value"])
        if block.get("text"):
            return str(block["text"])
        return ""


__all__ = ["PPTRenderer", "PPTRenderResult", "merge_ppt_plan"]
