"use client";

import { DELIVERABLE_MODES } from "@/lib/mock-data";
import type { Brand, DeliverableMode, NotebookCompany } from "@/lib/types";

type NotebookProject = NotebookCompany & {
  brand: Brand | null;
};

type NotebookRailProps = {
  projects: NotebookProject[];
  activeProjectId: string;
  activeMode: DeliverableMode["id"];
  onSelectMode: (modeId: DeliverableMode["id"]) => void;
  onGenerate: (modeId: DeliverableMode["id"]) => void;
  isGenerating?: boolean;
};

export function NotebookRail({
  projects,
  activeProjectId,
  activeMode,
  onSelectMode,
  onGenerate,
  isGenerating
}: NotebookRailProps) {
  const currentContextLabel = activeProjectId === "all" ? "All companies" : "One company selected";

  return (
    <aside className="notebook-rail">
      <div className="notebook-hero">
        <div className="notebook-kicker">Notebook</div>
        <div className="notebook-title">Chat-first creative workspace</div>
        <p className="notebook-copy">
          Pick a company context above, then let the agent keep logo placement, QR code, phone number, and theme colors consistent.
        </p>
        <div className="notebook-badges">
          <span>logo top</span>
          <span>QR footer</span>
          <span>theme locked</span>
          <span>memory saved</span>
        </div>
      </div>

      <section className="rail-section">
        <div className="rail-section-header">
          <div>
            <div className="rail-label">Company context</div>
            <div className="rail-subtle">{currentContextLabel} · chosen from the dropdown above the chat</div>
          </div>
          <div className="company-accent" />
        </div>

        <div className="company-detail-card">
          <div className="company-detail-title">Read-only notebook</div>
          <div className="company-detail-body">
            The dropdown above the chat is the source of truth. These cards are just reminders for logo, QR, footer, and palette rules.
          </div>
          <div className="company-rule-list">
            <div>Header: keep logo compact and corner-aligned</div>
            <div>Footer: phone, website, and address as text</div>
            <div>Selection changes do not create a new thread</div>
          </div>
        </div>
      </section>

      <section className="rail-section">
        <div className="rail-label">Select deliverable</div>
        <div className="mode-grid">
          {DELIVERABLE_MODES.map((mode) => {
            const modeId = mode.id;
            const current = modeId === activeMode;
            return (
              <button
                key={modeId}
                type="button"
                className={`mode-card ${current ? "active" : ""}`}
                onClick={() => onSelectMode(modeId)}
              >
                <div className="mode-card-title">{mode.label}</div>
                <div className="mode-card-desc">{mode.description}</div>
              </button>
            );
          })}
        </div>
        <button className="primary-rail-button" type="button" onClick={() => onGenerate(activeMode)} disabled={isGenerating}>
          {isGenerating ? "Generating..." : `Generate ${activeMode}`}
        </button>
      </section>

      <section className="rail-section">
        <div className="rail-label">Company notebook</div>
        <div className="rail-subtle" style={{ marginBottom: 8 }}>Read-only context cards. The dropdown above the chat controls the current company.</div>
        <div className="project-list">
          {projects.map((project) => {
            return (
              <div key={project.slug} className="project-card readonly">
                <div className="project-card-top">
                  <div className="project-dot" style={{ background: project.accent }} />
                  <div className="project-card-title">{project.title}</div>
                </div>
                <div className="project-card-body">{project.summary}</div>
                <div className="project-card-footer">
                  <span>{project.category}</span>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      <section className="rail-section">
        <div className="rail-label">Research memory</div>
        <div className="research-note">
          Scrapling pulls the company site and social pages. Zhipu summarizer stores color theme, contact details, and content notes per project.
        </div>
      </section>
    </aside>
  );
}
