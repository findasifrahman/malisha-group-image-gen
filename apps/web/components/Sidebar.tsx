"use client";

import Link from "next/link";
import type { Thread } from "@/lib/types";

type SidebarProps = {
  brandLabel: string;
  threads: Thread[];
  activeThreadId: string | null;
  onSelectThread: (threadId: string) => void;
  onNewChat: () => void;
  onRenameThread: (thread: Thread) => void;
  onDeleteThread: (thread: Thread) => void;
};

export function Sidebar({ brandLabel, threads, activeThreadId, onSelectThread, onNewChat, onRenameThread, onDeleteThread }: SidebarProps) {
  const visibleThreads = threads.filter((thread) => thread.status !== "deleted");

  return (
    <aside className="sidebar">
      <div className="sidebar-top">
        <div>
          <div className="sidebar-brand">malisha-group</div>
          <div className="sidebar-subtitle">{brandLabel}</div>
        </div>
        <div className="sidebar-actions">
          <button className="ghost-button sidebar-icon-button" onClick={onNewChat} type="button" aria-label="New chat">
            +
          </button>
          <Link className="ghost-button sidebar-link sidebar-admin-link" href="/admin" aria-label="Admin">
            A
          </Link>
        </div>
      </div>

      <div className="sidebar-section">
        <div className="sidebar-section-label">Threads</div>
        <div className="thread-list">
          {visibleThreads.map((thread) => (
            <div key={thread.id} className={`thread-item ${thread.id === activeThreadId ? "active" : ""}`}>
              <button className="thread-select" type="button" onClick={() => onSelectThread(thread.id)}>
                <div className="thread-title" title={thread.title || "Untitled thread"}>
                  {thread.title || "Untitled thread"}
                </div>
                {thread.status === "archived" ? (
                  <div className="thread-meta">
                    <span className={`thread-status-dot ${thread.status}`} />
                    <span>Archived</span>
                  </div>
                ) : null}
              </button>
              <div className="thread-actions">
                <button className="thread-action icon" type="button" onClick={() => onRenameThread(thread)} aria-label="Rename thread">
                  R
                </button>
                <button className="thread-action icon danger" type="button" onClick={() => onDeleteThread(thread)} aria-label="Delete thread">
                  X
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>
    </aside>
  );
}
