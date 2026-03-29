"use client";

import type { Artifact, Message } from "@/lib/types";
import { ArtifactCard } from "./ArtifactCard";

type MessageBubbleProps = {
  message: Message;
  memoryHint?: string | null;
  artifact?: Artifact | null;
};

export function MessageBubble({ message, memoryHint, artifact }: MessageBubbleProps) {
  const isUser = message.role === "user";

  return (
    <div className={`message-row ${isUser ? "user" : "assistant"}`}>
      <div className={`message-bubble ${isUser ? "user" : "assistant"}`}>
        <div className="message-role">{isUser ? "You" : "Malisha Agent"}</div>
        <div className="message-content">{message.content}</div>
        {memoryHint ? <div className="memory-hint">{memoryHint}</div> : null}
        {artifact ? <ArtifactCard artifact={artifact} /> : null}
      </div>
    </div>
  );
}
