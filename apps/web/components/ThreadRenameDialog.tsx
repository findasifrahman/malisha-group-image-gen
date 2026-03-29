"use client";

import { useEffect, useState } from "react";
import type { Thread } from "@/lib/types";

type ThreadRenameDialogProps = {
  thread: Thread | null;
  open: boolean;
  onClose: () => void;
  onSave: (threadId: string, title: string) => void;
};

export function ThreadRenameDialog({ thread, open, onClose, onSave }: ThreadRenameDialogProps) {
  const [title, setTitle] = useState("");

  useEffect(() => {
    setTitle(thread?.title || "");
  }, [thread]);

  if (!open || !thread) return null;

  return (
    <div className="dialog-backdrop" onClick={onClose}>
      <div className="dialog" onClick={(event) => event.stopPropagation()}>
        <h3>Rename thread</h3>
        <input className="dialog-input" value={title} onChange={(event) => setTitle(event.target.value)} placeholder="Thread name" />
        <div className="dialog-actions">
          <button className="ghost-button" type="button" onClick={onClose}>
            Cancel
          </button>
          <button className="send-button" type="button" onClick={() => onSave(thread.id, title.trim())} disabled={!title.trim()}>
            Save
          </button>
        </div>
      </div>
    </div>
  );
}
