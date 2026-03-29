import hashlib

from app.schemas.llm import PPTPlan, PosterPlan


def deterministic_checksum(payload: dict) -> str:
    return hashlib.sha256(repr(payload).encode("utf-8")).hexdigest()


def render_poster_plan(plan: PosterPlan) -> dict:
    normalized = plan.model_dump()
    return {
        "render_type": "poster",
        "template_id": plan.layout.template_id,
        "checksum": deterministic_checksum(normalized),
        "layout_manifest": normalized,
    }


def render_ppt_plan(plan: PPTPlan) -> dict:
    normalized = plan.model_dump()
    return {
        "render_type": "ppt",
        "slide_count": len(plan.slides),
        "checksum": deterministic_checksum(normalized),
        "layout_manifest": normalized,
    }
