from uuid import UUID
from pathlib import Path
import tempfile
import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from starlette.background import BackgroundTask
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.deps import get_db
from app.core.config import get_settings
from app.models import ArtifactType, ArtifactVersion
from app.schemas.artifacts import ArtifactGenerateRequest, ArtifactOut, ArtifactRegenerateRequest, ArtifactVersionOut
from app.services.artifacts import ArtifactService, create_artifact_from_message
from app.services.generation import GenerationService
from app.services.storage import ArtifactStorageService
from app.core.queue import RedisQueue
from redis.asyncio import Redis

router = APIRouter()
storage_service = ArtifactStorageService()


def _queue() -> RedisQueue:
    settings = get_settings()
    return RedisQueue(Redis.from_url(settings.redis_url))


def _version_response(version: ArtifactVersion) -> ArtifactVersionOut:
    manifest = version.render_json or {}
    storage = manifest.get("storage") if isinstance(manifest, dict) else {}
    plan = manifest.get("plan") if isinstance(manifest, dict) else {}
    background = plan.get("background_image") if isinstance(plan, dict) else {}
    preview_url = None
    download_url = None
    raw_hero_url = None
    final_image_url = None
    generation_prompt = None
    quality_mode = None
    image_model = None
    image_aspect_ratio = None
    image_resolution = None
    requested_size = None
    actual_canvas_size = None
    optimized_prompt = None
    negative_prompt = None
    footer_text = None
    asset_preprocessing = None
    backing_plate_added = None
    logo_backing_plate_added = None
    qr_backing_plate_added = None
    db_contact_defaults_used = None
    overlay_zones = None
    asset_context = None
    provider = None
    model = None
    if isinstance(storage, dict):
        preview_url = storage.get("thumbnail_url") or storage.get("preview_url")
        download_url = storage.get("image_url") or storage.get("pptx_url") or storage.get("video_url") or storage.get("preview_url")
        raw_hero_url = storage.get("raw_hero_url")
        final_image_url = storage.get("image_url")
    if isinstance(background, dict):
        generation_prompt = background.get("prompt")
        quality_mode = background.get("quality_mode")
        image_model = background.get("image_model")
        image_aspect_ratio = background.get("image_aspect_ratio")
        image_resolution = background.get("image_resolution")
        requested_size = background.get("requested_size")
        actual_canvas_size = background.get("actual_canvas_size")
        optimized_prompt = background.get("optimized_prompt")
        negative_prompt = background.get("optimized_negative_prompt") or background.get("negative_prompt")
        footer_text = background.get("footer_text")
        overlay_zones = background.get("overlay_zones")
        asset_context = background.get("asset_context")
        db_contact_defaults_used = background.get("db_contact_defaults_used")
        provider = background.get("provider")
        model = background.get("model")
    render_meta = manifest.get("render_meta") if isinstance(manifest, dict) else {}
    if isinstance(render_meta, dict):
        actual_canvas_size = actual_canvas_size or render_meta.get("actual_canvas_size")
        footer_text = footer_text or render_meta.get("footer_text_used")
        asset_preprocessing = render_meta.get("asset_preprocessing")
        backing_plate_added = render_meta.get("backing_plate_added")
        logo_backing_plate_added = render_meta.get("logo_backing_plate_added")
        qr_backing_plate_added = render_meta.get("qr_backing_plate_added")
    return ArtifactVersionOut(
        id=version.id,
        artifact_id=version.artifact_id,
        version_number=version.version_number,
        checksum=version.checksum,
        render_status=version.render_status,
        created_at=version.created_at,
        preview_url=preview_url,
        download_url=download_url,
        generation_prompt=generation_prompt,
        quality_mode=quality_mode,
        image_model=image_model,
        image_aspect_ratio=image_aspect_ratio,
        image_resolution=image_resolution,
        overlay_zones=overlay_zones,
        asset_context=asset_context,
        raw_hero_url=raw_hero_url,
        final_image_url=final_image_url,
        provider=provider,
        model=model,
        requested_size=requested_size,
        actual_canvas_size=actual_canvas_size,
        optimized_prompt=optimized_prompt,
        negative_prompt=negative_prompt,
        footer_text=footer_text,
        asset_preprocessing=asset_preprocessing,
        backing_plate_added=backing_plate_added,
        logo_backing_plate_added=logo_backing_plate_added,
        qr_backing_plate_added=qr_backing_plate_added,
        db_contact_defaults_used=db_contact_defaults_used,
    )


@router.post("/generate/poster")
async def generate_poster(payload: ArtifactGenerateRequest, session: AsyncSession = Depends(get_db)):
    artifact = await create_artifact_from_message(
        session,
        user_id=UUID(payload.user_id),
        brand_id=UUID(payload.brand_id),
        conversation_id=UUID(payload.conversation_id),
        created_by_message_id=UUID(payload.created_by_message_id),
        artifact_type=ArtifactType.poster,
        title=payload.title,
        context_json={
            "prompt": payload.prompt,
            "requested_size": payload.requested_size,
            "quality_mode": payload.quality_mode,
            "image_model": payload.image_model,
            "image_aspect_ratio": payload.image_aspect_ratio,
            "image_resolution": payload.image_resolution,
            "image_size": payload.image_size,
            "use_prompt_optimizer": payload.use_prompt_optimizer,
            "use_db_contact_defaults": payload.use_db_contact_defaults,
            "template_id": payload.template_id,
            "company_context": payload.company_context,
        },
    )
    job = await GenerationService.create_job(
        session,
        _queue(),
        user_id=UUID(payload.user_id),
        brand_id=UUID(payload.brand_id),
        conversation_id=UUID(payload.conversation_id),
        artifact_id=artifact.id,
        job_type="poster",
        input_json={
            "prompt": payload.prompt,
            "artifact_id": str(artifact.id),
            "requested_size": payload.requested_size,
            "quality_mode": payload.quality_mode,
            "image_model": payload.image_model,
            "image_aspect_ratio": payload.image_aspect_ratio,
            "image_resolution": payload.image_resolution,
            "image_size": payload.image_size,
            "use_prompt_optimizer": payload.use_prompt_optimizer,
            "use_db_contact_defaults": payload.use_db_contact_defaults,
            "template_id": payload.template_id,
            "company_context": payload.company_context,
        },
    )
    return {"artifact": artifact, "job": job}


@router.post("/generate/ppt")
async def generate_ppt(payload: ArtifactGenerateRequest, session: AsyncSession = Depends(get_db)):
    artifact = await create_artifact_from_message(
        session,
        user_id=UUID(payload.user_id),
        brand_id=UUID(payload.brand_id),
        conversation_id=UUID(payload.conversation_id),
        created_by_message_id=UUID(payload.created_by_message_id),
        artifact_type=ArtifactType.ppt,
        title=payload.title,
        context_json={"prompt": payload.prompt},
    )
    job = await GenerationService.create_job(
        session,
        _queue(),
        user_id=UUID(payload.user_id),
        brand_id=UUID(payload.brand_id),
        conversation_id=UUID(payload.conversation_id),
        artifact_id=artifact.id,
        job_type="ppt",
        input_json={
            "prompt": payload.prompt,
            "artifact_id": str(artifact.id),
            "requested_size": payload.requested_size,
            "quality_mode": payload.quality_mode,
            "image_model": payload.image_model,
            "image_aspect_ratio": payload.image_aspect_ratio,
            "image_resolution": payload.image_resolution,
            "image_size": payload.image_size,
            "use_prompt_optimizer": payload.use_prompt_optimizer,
            "use_db_contact_defaults": payload.use_db_contact_defaults,
            "template_id": payload.template_id,
            "company_context": payload.company_context,
        },
    )
    return {"artifact": artifact, "job": job}


@router.post("/generate/article")
async def generate_article(payload: ArtifactGenerateRequest, session: AsyncSession = Depends(get_db)):
    artifact = await create_artifact_from_message(
        session,
        user_id=UUID(payload.user_id),
        brand_id=UUID(payload.brand_id),
        conversation_id=UUID(payload.conversation_id),
        created_by_message_id=UUID(payload.created_by_message_id),
        artifact_type=ArtifactType.article,
        title=payload.title,
        context_json={"prompt": payload.prompt},
    )
    job = await GenerationService.create_job(
        session,
        _queue(),
        user_id=UUID(payload.user_id),
        brand_id=UUID(payload.brand_id),
        conversation_id=UUID(payload.conversation_id),
        artifact_id=artifact.id,
        job_type="article",
        input_json={
            "prompt": payload.prompt,
            "artifact_id": str(artifact.id),
            "requested_size": payload.requested_size,
            "quality_mode": payload.quality_mode,
            "image_model": payload.image_model,
            "image_aspect_ratio": payload.image_aspect_ratio,
            "image_resolution": payload.image_resolution,
            "image_size": payload.image_size,
            "use_prompt_optimizer": payload.use_prompt_optimizer,
            "use_db_contact_defaults": payload.use_db_contact_defaults,
            "template_id": payload.template_id,
            "company_context": payload.company_context,
        },
    )
    return {"artifact": artifact, "job": job}


@router.post("/generate/script")
async def generate_script(payload: ArtifactGenerateRequest, session: AsyncSession = Depends(get_db)):
    artifact = await create_artifact_from_message(
        session,
        user_id=UUID(payload.user_id),
        brand_id=UUID(payload.brand_id),
        conversation_id=UUID(payload.conversation_id),
        created_by_message_id=UUID(payload.created_by_message_id),
        artifact_type=ArtifactType.script,
        title=payload.title,
        context_json={"prompt": payload.prompt},
    )
    job = await GenerationService.create_job(
        session,
        _queue(),
        user_id=UUID(payload.user_id),
        brand_id=UUID(payload.brand_id),
        conversation_id=UUID(payload.conversation_id),
        artifact_id=artifact.id,
        job_type="script",
        input_json={
            "prompt": payload.prompt,
            "artifact_id": str(artifact.id),
            "requested_size": payload.requested_size,
            "quality_mode": payload.quality_mode,
            "image_model": payload.image_model,
            "image_aspect_ratio": payload.image_aspect_ratio,
            "image_resolution": payload.image_resolution,
            "image_size": payload.image_size,
            "use_prompt_optimizer": payload.use_prompt_optimizer,
            "use_db_contact_defaults": payload.use_db_contact_defaults,
            "template_id": payload.template_id,
        },
    )
    return {"artifact": artifact, "job": job}


@router.post("/generate/video")
async def generate_video(payload: ArtifactGenerateRequest, session: AsyncSession = Depends(get_db)):
    artifact = await create_artifact_from_message(
        session,
        user_id=UUID(payload.user_id),
        brand_id=UUID(payload.brand_id),
        conversation_id=UUID(payload.conversation_id),
        created_by_message_id=UUID(payload.created_by_message_id),
        artifact_type=ArtifactType.video,
        title=payload.title,
        context_json={"prompt": payload.prompt},
    )
    job = await GenerationService.create_job(
        session,
        _queue(),
        user_id=UUID(payload.user_id),
        brand_id=UUID(payload.brand_id),
        conversation_id=UUID(payload.conversation_id),
        artifact_id=artifact.id,
        job_type="video",
        input_json={
            "prompt": payload.prompt,
            "artifact_id": str(artifact.id),
            "requested_size": payload.requested_size,
            "quality_mode": payload.quality_mode,
            "use_prompt_optimizer": payload.use_prompt_optimizer,
            "use_db_contact_defaults": payload.use_db_contact_defaults,
            "template_id": payload.template_id,
        },
    )
    return {"artifact": artifact, "job": job}


@router.get("/artifacts/{artifact_id}", response_model=ArtifactOut)
async def get_artifact(artifact_id: str, session: AsyncSession = Depends(get_db)):
    artifact = await ArtifactService.get_artifact(session, artifact_id=UUID(artifact_id))
    if artifact is None:
        raise HTTPException(status_code=404, detail="Artifact not found")
    return artifact


@router.get("/artifacts/{artifact_id}/versions", response_model=list[ArtifactVersionOut])
async def list_artifact_versions(artifact_id: str, session: AsyncSession = Depends(get_db)):
    artifact = await ArtifactService.get_artifact(session, artifact_id=UUID(artifact_id))
    if artifact is None:
        raise HTTPException(status_code=404, detail="Artifact not found")
    versions = await ArtifactService.list_versions(session, artifact_id=artifact.id)
    return [_version_response(version) for version in versions]


@router.get("/artifacts/{artifact_id}/download")
async def download_artifact(artifact_id: str, session: AsyncSession = Depends(get_db)):
    artifact = await ArtifactService.get_artifact(session, artifact_id=UUID(artifact_id))
    if artifact is None:
        raise HTTPException(status_code=404, detail="Artifact not found")
    version = await ArtifactService.get_latest_version(session, artifact_id=artifact.id)
    if version is None:
        raise HTTPException(status_code=404, detail="Artifact version not found")

    manifest = version.render_json or {}
    storage = manifest.get("storage") if isinstance(manifest, dict) else {}
    url = None
    if isinstance(storage, dict):
        url = storage.get("image_url") or storage.get("pptx_url") or storage.get("video_url") or storage.get("preview_url")

    if version.storage_object_key and storage_service.enabled:
        suffix = ".bin"
        if version.output_format == "pptx":
            suffix = ".pptx"
        elif version.output_format == "mp4":
            suffix = ".mp4"
        elif version.output_format == "poster":
            suffix = ".png"
        temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
        temp_file.close()
        temp_path = Path(temp_file.name)
        await storage_service.download_file(
            bucket=storage_service.bucket_artifacts,
            object_key=version.storage_object_key,
            local_path=temp_path,
        )

        def _cleanup_temp() -> None:
            temp_path.unlink(missing_ok=True)

        safe_title = re.sub(r"[^A-Za-z0-9._-]+", "-", artifact.title or artifact.id.hex).strip("-") or artifact.id.hex
        return FileResponse(
            str(temp_path),
            filename=f"{safe_title}{suffix}",
            background=BackgroundTask(_cleanup_temp),
        )

    if isinstance(url, str) and url.startswith("http"):
        return RedirectResponse(url=url, status_code=307)

    candidate_paths: list[str | None] = []
    if isinstance(manifest, dict):
        paths = manifest.get("paths") or {}
        if isinstance(paths, dict):
            candidate_paths.extend([paths.get("image"), paths.get("pptx"), paths.get("video"), paths.get("preview")])
    for candidate in candidate_paths:
        if isinstance(candidate, str) and candidate:
            path = Path(candidate)
            if path.exists():
                return FileResponse(str(path), filename=path.name)

    if version.storage_object_key:
        raise HTTPException(status_code=404, detail="Artifact file is stored remotely and no public URL is available")
    raise HTTPException(status_code=404, detail="Artifact file not found")


@router.post("/artifacts/{artifact_id}/revise", response_model=ArtifactOut)
async def revise_artifact(artifact_id: str, payload: ArtifactRegenerateRequest, session: AsyncSession = Depends(get_db)):
    artifact = await ArtifactService.revise_artifact(session, artifact_id=UUID(artifact_id), revision_note=payload.instruction or "")
    if artifact is None:
        raise HTTPException(status_code=404, detail="Artifact not found")
    job = await GenerationService.create_job(
        session,
        _queue(),
        user_id=artifact.user_id,
        brand_id=artifact.brand_id,
        conversation_id=artifact.conversation_id,
        artifact_id=artifact.id,
        job_type=artifact.artifact_type.value,
        input_json={
            "artifact_id": str(artifact.id),
            "revision_note": payload.instruction or "",
            "preserve_template": True,
        },
    )
    artifact.context_json = {**artifact.context_json, "revision_job_id": str(job.id)}
    session.add(artifact)
    await session.commit()
    await session.refresh(artifact)
    return artifact
