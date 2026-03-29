"use client";

import { useEffect, useRef } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import type { ImageGenerationModel } from "@/lib/types";

export type ComposerAttachment = {
  id: string;
  name: string;
  previewUrl: string;
  status: "uploading" | "ready" | "error";
  error?: string | null;
  attachmentId?: string;
};

type ImageSizeOption = {
  value: string;
  label: string;
  helper?: string;
};

type InputBoxProps = {
  value: string;
  disabled?: boolean;
  loading?: boolean;
  attachments?: ComposerAttachment[];
  imageModel: ImageGenerationModel;
  imageAspectRatio: string;
  imageResolution: string;
  imageSize: string;
  imageSizeOptions: ImageSizeOption[];
  onChange: (next: string) => void;
  onSend: () => void | Promise<unknown>;
  onAttachClick: () => void;
  onRemoveAttachment: (id: string) => void;
  onImageModelChange: (next: ImageGenerationModel) => void;
  onImageAspectRatioChange: (next: string) => void;
  onImageResolutionChange: (next: string) => void;
  onImageSizeChange: (next: string) => void;
};

const IMAGE_MODELS: Array<{ value: ImageGenerationModel; label: string; helper: string }> = [
  { value: "gpt-image-1.5", label: "GPT Image 1.5", helper: "single image" },
  { value: "seedream_4.5", label: "Seedream 4.5", helper: "aspect + resolution" }
];

const SEEDREAM_ASPECT_RATIOS = ["1:1", "4:3", "3:4", "16:9", "9:16", "3:2", "2:3", "21:9", "9:21"];
const SEEDREAM_RESOLUTIONS = ["2K", "4K"];

export function InputBox({
  value,
  disabled,
  loading,
  attachments = [],
  imageModel,
  imageAspectRatio,
  imageResolution,
  imageSize,
  imageSizeOptions,
  onChange,
  onSend,
  onAttachClick,
  onRemoveAttachment,
  onImageModelChange,
  onImageAspectRatioChange,
  onImageResolutionChange,
  onImageSizeChange
}: InputBoxProps) {
  const canSubmit = Boolean(value.trim() || attachments.length > 0);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    textarea.style.height = "0px";
    const nextHeight = Math.min(Math.max(textarea.scrollHeight, 74), 180);
    textarea.style.height = `${nextHeight}px`;
  }, [value]);

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!disabled && !loading && canSubmit) {
      void onSend();
    }
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (!disabled && !loading && canSubmit) {
        void onSend();
      }
    }
  };

  return (
    <form className="input-shell" onSubmit={handleSubmit}>
      {attachments.length > 0 ? (
        <div className="attachment-strip" aria-label="Selected attachments">
          {attachments.map((attachment) => (
            <div key={attachment.id} className={`attachment-chip ${attachment.status}`}>
              <button className="attachment-chip-remove" type="button" onClick={() => onRemoveAttachment(attachment.id)} aria-label={`Remove ${attachment.name}`}>
                ×
              </button>
              <img className="attachment-thumb" src={attachment.previewUrl} alt={attachment.name} />
              <div className="attachment-meta">
                <div className="attachment-name">{attachment.name}</div>
                <div className="attachment-status">
                  {attachment.status === "uploading" ? "Uploading..." : attachment.status === "error" ? attachment.error || "Upload failed" : "Ready"}
                </div>
              </div>
            </div>
          ))}
        </div>
      ) : null}

      <div className="composer-shell">
        <div className="composer-controls">
          <label className="composer-control">
            <span>Image model</span>
            <select disabled={disabled} value={imageModel} onChange={(event) => onImageModelChange(event.target.value as ImageGenerationModel)}>
              {IMAGE_MODELS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>

          {imageModel === "seedream_4.5" ? (
            <>
              <label className="composer-control">
                <span>Aspect ratio</span>
                <select disabled={disabled} value={imageAspectRatio} onChange={(event) => onImageAspectRatioChange(event.target.value)}>
                  {SEEDREAM_ASPECT_RATIOS.map((ratio) => (
                    <option key={ratio} value={ratio}>
                      {ratio}
                    </option>
                  ))}
                </select>
              </label>
              <label className="composer-control">
                <span>Resolution</span>
                <select disabled={disabled} value={imageResolution} onChange={(event) => onImageResolutionChange(event.target.value)}>
                  {SEEDREAM_RESOLUTIONS.map((resolution) => (
                    <option key={resolution} value={resolution}>
                      {resolution}
                    </option>
                  ))}
                </select>
              </label>
            </>
          ) : null}

          <label className="composer-control">
            <span>Image size</span>
            <select disabled={disabled} value={imageSize} onChange={(event) => onImageSizeChange(event.target.value)}>
              {imageSizeOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
        </div>

        <textarea
          ref={textareaRef}
          className="input-box"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Ask for a poster, PPT, article, script, or video. Try: create a MalishaEdu poster for summer 2026 CSCA announcement."
        />

        <div className="composer-footer">
          <div className="composer-footer-left">
            <button className="attach-button" type="button" onClick={onAttachClick} disabled={disabled}>
              Attach
            </button>
            <span className="composer-hint">Up to 4 images</span>
          </div>
          <button className="send-button" type="submit" disabled={disabled || loading || !canSubmit}>
            {loading ? "Sending..." : "Send"}
          </button>
        </div>
      </div>
    </form>
  );
}
