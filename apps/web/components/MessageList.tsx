"use client";

import { useEffect, useRef } from "react";
import type { Artifact, Message } from "@/lib/types";
import { MessageBubble } from "./MessageBubble";

type MessageListProps = {
  messages: Message[];
  typingMessage?: Message | null;
  activeArtifact?: Artifact | null;
};

export function MessageList({ messages, typingMessage, activeArtifact }: MessageListProps) {
  const listRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const element = listRef.current;
    if (!element) return;
    element.scrollTo({
      top: element.scrollHeight,
      behavior: "smooth"
    });
  }, [messages.length, typingMessage?.content, activeArtifact?.id]);

  return (
    <div className="message-list" ref={listRef}>
      {messages.map((message, index) => (
        <MessageBubble
          key={message.id}
          message={message}
          artifact={message.role === "assistant" && index === messages.length - 1 ? activeArtifact : null}
        />
      ))}
      {typingMessage ? <MessageBubble message={typingMessage} /> : null}
    </div>
  );
}
