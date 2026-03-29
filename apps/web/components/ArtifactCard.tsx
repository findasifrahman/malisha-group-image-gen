"use client";

import type { Artifact } from "@/lib/types";
import { downloadArtifactFile, getArtifactDownloadUrl } from "@/lib/api";

const labels: Record<Artifact["artifact_type"], string> = {
  poster: "Poster preview",
  ppt: "PPT preview",
  article: "Article preview",
  script: "Script preview",
  video: "Video preview"
};

function artifactDownloadName(artifact: Artifact) {
  const base = (artifact.title || artifact.artifact_type || "artifact").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  const extension =
    artifact.artifact_type === "ppt" ? "pptx" : artifact.artifact_type === "video" ? "mp4" : artifact.artifact_type === "article" ? "md" : "png";
  return `${base || "artifact"}.${extension}`;
}

export function ArtifactCard({
  artifact,
  onOpen,
}: {
  artifact: Artifact;
  onOpen?: () => void;
}) {
  const downloadUrl = getArtifactDownloadUrl(artifact.id);
  const canOpen = artifact.status === "ready";

  return (
    <div className="artifact-card">
      <div className="artifact-card-header">
        <span>{labels[artifact.artifact_type]}</span>
        <span className={`artifact-status ${artifact.status}`}>{artifact.status}</span>
      </div>
      <div className="artifact-title">{artifact.title}</div>
      {canOpen && artifact.artifact_type === "poster" ? (
        <button className="artifact-preview-image artifact-preview-button" type="button" onClick={onOpen} aria-label={`Preview ${artifact.title}`}>
          <img src={downloadUrl} alt={artifact.title} />
        </button>
      ) : null}
      <div className="artifact-body">
        {artifact.artifact_type === "poster" ? "Deterministic poster template ready for rendering." : null}
        {artifact.artifact_type === "ppt" ? "Deck plan is versioned and capped at 12 slides." : null}
        {artifact.artifact_type === "article" ? "Research-grounded article structure available." : null}
        {artifact.artifact_type === "script" ? "Structured script sections and dialogue preserved." : null}
        {artifact.artifact_type === "video" ? "Storyboard and voiceover plan ready for production." : null}
      </div>
      <div className="artifact-actions">
        {canOpen ? (
          <>
            <button className="ghost-button artifact-link" type="button" onClick={onOpen}>
              Preview
            </button>
            <button className="ghost-button artifact-link" type="button" onClick={() => void downloadArtifactFile(artifact.id, artifactDownloadName(artifact))}>
              Download
            </button>
          </>
        ) : (
          <span className="artifact-link-hint">Waiting for render to finish</span>
        )}
      </div>
    </div>
  );
}
