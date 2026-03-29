from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from PIL import Image, ImageChops, ImageColor, ImageOps, ImageStat


try:
    RESAMPLING = Image.Resampling
except AttributeError:  # pragma: no cover
    RESAMPLING = Image


@dataclass(slots=True)
class AssetPrepResult:
    image: Image.Image
    actions: list[str]


def _alpha_bbox(image: Image.Image) -> tuple[int, int, int, int] | None:
    alpha = image.getchannel("A")
    return alpha.getbbox()


def trim_logo_to_content(image: Image.Image) -> AssetPrepResult:
    rgba = image.convert("RGBA")
    actions: list[str] = []
    bbox = _alpha_bbox(rgba)
    if bbox:
        rgba = rgba.crop(bbox)
        actions.append("trimmed_transparent_margins")
    return AssetPrepResult(image=rgba, actions=actions)


def _corner_color(image: Image.Image) -> tuple[int, int, int]:
    rgb = image.convert("RGB")
    samples = [
        rgb.getpixel((0, 0)),
        rgb.getpixel((max(0, rgb.width - 1), 0)),
        rgb.getpixel((0, max(0, rgb.height - 1))),
        rgb.getpixel((max(0, rgb.width - 1), max(0, rgb.height - 1))),
    ]
    return tuple(int(sum(channel) / len(samples)) for channel in zip(*samples))


def remove_flat_logo_background(image: Image.Image, *, tolerance: int = 24) -> AssetPrepResult:
    rgba = image.convert("RGBA")
    actions: list[str] = []
    if rgba.getchannel("A").getbbox() is not None and rgba.getchannel("A").getextrema()[0] < 255:
        bbox = _alpha_bbox(rgba)
        if bbox:
            rgba = rgba.crop(bbox)
            actions.append("trimmed_alpha_background")
        return AssetPrepResult(image=rgba, actions=actions)

    bg = _corner_color(rgba)
    rgb = rgba.convert("RGB")
    diff = ImageChops.difference(rgb, Image.new("RGB", rgb.size, bg))
    diff = diff.convert("L")
    mask = diff.point(lambda v: 255 if v > tolerance else 0)
    bbox = mask.getbbox()
    if bbox:
        rgba = rgba.crop(bbox)
        trimmed = rgba.convert("RGBA")
        crop_mask = mask.crop(bbox)
        trimmed.putalpha(crop_mask)
        rgba = trimmed
        actions.append("removed_flat_background")
    return AssetPrepResult(image=rgba, actions=actions)


def fit_asset_with_padding(image: Image.Image, target_box: tuple[int, int], *, padding_ratio: float = 0.12) -> AssetPrepResult:
    width, height = target_box
    max_width = max(1, int(width * (1.0 - padding_ratio * 2)))
    max_height = max(1, int(height * (1.0 - padding_ratio * 2)))
    fitted = ImageOps.contain(image.convert("RGBA"), (max_width, max_height), method=RESAMPLING.LANCZOS)
    return AssetPrepResult(image=fitted, actions=[f"fitted_with_padding_{padding_ratio:.2f}"])


def ensure_qr_quiet_zone(image: Image.Image, *, quiet_zone_ratio: float = 0.06, background: tuple[int, int, int] = (255, 255, 255)) -> AssetPrepResult:
    rgba = image.convert("RGBA")
    quiet_zone = max(4, int(min(rgba.size) * quiet_zone_ratio))
    bordered = ImageOps.expand(rgba, border=quiet_zone, fill=background)
    return AssetPrepResult(image=bordered, actions=[f"quiet_zone_{quiet_zone}"])


def smart_asset_prep(image: Image.Image, *, asset_type: str, target_box: tuple[int, int]) -> AssetPrepResult:
    if asset_type == "logo":
        cleaned = trim_logo_to_content(image)
        flat_removed = remove_flat_logo_background(cleaned.image)
        fitted = fit_asset_with_padding(flat_removed.image, target_box, padding_ratio=0.0)
        return AssetPrepResult(image=fitted.image, actions=cleaned.actions + flat_removed.actions + fitted.actions)
    if asset_type == "qr":
        quiet = ensure_qr_quiet_zone(image)
        fitted = fit_asset_with_padding(quiet.image, target_box, padding_ratio=0.0)
        return AssetPrepResult(image=fitted.image, actions=quiet.actions + fitted.actions)
    fitted = fit_asset_with_padding(image, target_box)
    return fitted


__all__ = [
    "AssetPrepResult",
    "ensure_qr_quiet_zone",
    "fit_asset_with_padding",
    "remove_flat_logo_background",
    "smart_asset_prep",
    "trim_logo_to_content",
]
