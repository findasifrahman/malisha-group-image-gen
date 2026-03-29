"use client";

import type { ReactNode } from "react";

export function ChatLayout({ sidebar, main, rail }: { sidebar: ReactNode; main: ReactNode; rail: ReactNode }) {
  return (
    <div className="chat-shell">
      {sidebar}
      {main}
      {rail}
    </div>
  );
}
