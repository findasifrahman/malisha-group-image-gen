from uuid import UUID

import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from PIL import Image
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.deps import get_db
from app.models import Conversation, MessageAttachment
from app.schemas.chat import AttachmentUploadOut, ChatSendRequest, ConversationOut, ThreadCreateRequest, ThreadRenameRequest
from app.services.chat import ConversationService, MessageService
from app.services.thread_cleanup import ConversationCleanupService
from app.services.storage import ArtifactStorageService

router = APIRouter(prefix="/chat")
storage_service = ArtifactStorageService()


def _create_thumbnail(source_path: Path, thumb_path: Path, size: tuple[int, int] = (512, 512)) -> None:
    with Image.open(source_path) as image:
        image = image.convert("RGB")
        image.thumbnail(size, Image.Resampling.LANCZOS)
        background = Image.new("RGB", size, color=(15, 23, 42))
        offset = ((size[0] - image.width) // 2, (size[1] - image.height) // 2)
        background.paste(image, offset)
        background.save(thumb_path, format="PNG", optimize=True)


@router.post("/send")
async def send_message(payload: ChatSendRequest, session: AsyncSession = Depends(get_db)):
    try:
        return await MessageService.send_message(
            session,
            conversation_id=UUID(payload.conversation_id),
            user_id=UUID(payload.user_id),
            content=payload.content,
            message_type=payload.message_type,
            parent_message_id=UUID(payload.parent_message_id) if payload.parent_message_id else None,
            attachment_ids=[UUID(attachment_id) for attachment_id in payload.attachment_ids],
            requested_size=payload.requested_size,
            quality_mode=payload.quality_mode,
            image_model=payload.image_model,
            image_aspect_ratio=payload.image_aspect_ratio,
            image_resolution=payload.image_resolution,
            image_size=payload.image_size,
            use_prompt_optimizer=payload.use_prompt_optimizer,
            use_db_contact_defaults=payload.use_db_contact_defaults,
            template_id=payload.template_id,
            company_context=payload.company_context,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/attachments", response_model=list[AttachmentUploadOut])
async def upload_attachments(
    user_id: str = Form(...),
    brand_id: str | None = Form(None),
    conversation_id: str | None = Form(None),
    files: list[UploadFile] = File(...),
    session: AsyncSession = Depends(get_db),
):
    if not files:
        raise HTTPException(status_code=400, detail="At least one file is required")
    if len(files) > 4:
        raise HTTPException(status_code=400, detail="You can upload at most 4 attachments")

    uploaded_items: list[AttachmentUploadOut] = []
    bucket = storage_service.bucket_assets
    for upload in files:
        temp_path: Path | None = None
        thumb_path: Path | None = None
        if not (upload.content_type or "").startswith("image/"):
            raise HTTPException(status_code=400, detail=f"Only image attachments are supported: {upload.filename}")

        suffix = Path(upload.filename or "attachment.png").suffix or ".png"
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
            temp_file.write(await upload.read())
            temp_path = Path(temp_file.name)

        thumb_path = temp_path.with_suffix(".thumb.png")
        try:
            _create_thumbnail(temp_path, thumb_path)
            object_key = storage_service.build_object_key(
                artifact_id=conversation_id or user_id,
                version_number=1,
                filename=upload.filename or "attachment.png",
                prefix="attachments",
            )
            thumbnail_key = storage_service.build_object_key(
                artifact_id=conversation_id or user_id,
                version_number=1,
                filename=f"{Path(upload.filename or 'attachment.png').stem}.thumb.png",
                prefix="attachments",
            )
            uploaded = await storage_service.upload_file(
                local_path=temp_path,
                bucket=bucket,
                object_key=object_key,
                content_type=upload.content_type,
            )
            uploaded_thumb = await storage_service.upload_file(
                local_path=thumb_path,
                bucket=bucket,
                object_key=thumbnail_key,
                content_type="image/png",
            )

            record = MessageAttachment(
                user_id=UUID(user_id),
                brand_id=UUID(brand_id) if brand_id else None,
                conversation_id=UUID(conversation_id) if conversation_id else None,
                file_name=upload.filename or "attachment.png",
                mime_type=upload.content_type or "image/png",
                size_bytes=temp_path.stat().st_size,
                storage_bucket=bucket,
                storage_object_key=uploaded.object_key,
                thumbnail_object_key=uploaded_thumb.object_key,
                public_url=uploaded.public_url,
                thumbnail_url=uploaded_thumb.public_url,
                metadata_json={
                    "source": "chat_attachment",
                    "uploaded": uploaded.uploaded,
                },
            )
            session.add(record)
            await session.commit()
            await session.refresh(record)

            uploaded_items.append(
                AttachmentUploadOut(
                    id=str(record.id),
                    file_name=record.file_name,
                    mime_type=record.mime_type,
                    size_bytes=record.size_bytes,
                    public_url=record.public_url,
                    thumbnail_url=record.thumbnail_url,
                    storage_object_key=record.storage_object_key,
                    thumbnail_object_key=record.thumbnail_object_key,
                    uploaded=uploaded.uploaded,
                    conversation_id=str(record.conversation_id) if record.conversation_id else None,
                )
            )
        finally:
            if temp_path is not None and temp_path.exists():
                temp_path.unlink(missing_ok=True)
            if thumb_path is not None and thumb_path.exists():
                thumb_path.unlink(missing_ok=True)

    return uploaded_items


@router.get("/threads")
async def list_threads(user_id: str, session: AsyncSession = Depends(get_db)):
    threads = await ConversationService.list_threads(session, user_id=UUID(user_id))
    return threads


@router.post("/thread/create", response_model=ConversationOut)
async def create_thread(payload: ThreadCreateRequest, session: AsyncSession = Depends(get_db)):
    return await ConversationService.create_thread(
        session,
        user_id=UUID(payload.user_id),
        brand_id=UUID(payload.brand_id),
        title=payload.title,
    )


@router.get("/thread/{thread_id}")
async def get_thread(thread_id: str, session: AsyncSession = Depends(get_db)):
    convo = (await session.get(Conversation, UUID(thread_id)))
    if convo is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return convo


@router.post("/thread/{thread_id}/rename")
async def rename_thread(thread_id: str, payload: ThreadRenameRequest, session: AsyncSession = Depends(get_db)):
    convo = await ConversationService.rename_thread(session, conversation_id=UUID(thread_id), title=payload.title)
    if convo is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return convo


@router.post("/thread/{thread_id}/archive")
async def archive_thread(thread_id: str, session: AsyncSession = Depends(get_db)):
    convo = await ConversationService.archive_thread(session, conversation_id=UUID(thread_id))
    if convo is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return convo


@router.delete("/thread/{thread_id}")
async def delete_thread(thread_id: str, session: AsyncSession = Depends(get_db)):
    convo = await ConversationService.delete_thread(session, conversation_id=UUID(thread_id))
    if convo is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    await ConversationCleanupService.purge_conversation(session, conversation_id=convo.id)
    return convo
