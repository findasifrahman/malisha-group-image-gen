"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ChatLayout } from "./ChatLayout";
import { Sidebar } from "./Sidebar";
import { MessageList } from "./MessageList";
import { InputBox, type ComposerAttachment } from "./InputBox";
import { ThreadRenameDialog } from "./ThreadRenameDialog";
import { ArtifactCard } from "./ArtifactCard";
import { NotebookRail } from "./NotebookRail";
import { COMPANY_BLUEPRINTS, CURRENT_USER_ID } from "@/lib/mock-data";
import { buildMemoryHint, createThread, deleteThread, downloadArtifactFile, generateArtifact, getArtifact, getArtifactVersions, getBrands, getPreferences, getThread, getThreads, renameThread, runResearch, sendMessageStream, uploadAttachments } from "@/lib/api";
import type { Artifact, ArtifactVersion, AttachmentRecord, Brand, DeliverableMode, ImageGenerationModel, Message, NotebookCompany, Thread } from "@/lib/types";

type ProjectNotebook = NotebookCompany & {
  brand: Brand | null;
  id: string;
};

type ImageSizeOption = {
  value: string;
  label: string;
};

const GPT_IMAGE_SIZE_OPTIONS: ImageSizeOption[] = [
  { value: "1536x1024", label: "1536 x 1024" },
  { value: "1024x1024", label: "1024 x 1024" },
  { value: "1024x1536", label: "1024 x 1536" }
];

const SEEDREAM_SIZE_MATRIX: Record<string, Record<"2K" | "4K", string>> = {
  "1:1": { "2K": "2048x2048", "4K": "4096x4096" },
  "4:3": { "2K": "2304x1728", "4K": "4608x3456" },
  "3:4": { "2K": "1728x2304", "4K": "3456x4608" },
  "16:9": { "2K": "2560x1440", "4K": "5404x3040" },
  "9:16": { "2K": "1440x2560", "4K": "3040x5404" },
  "3:2": { "2K": "2432x1620", "4K": "4864x3240" },
  "2:3": { "2K": "1620x2432", "4K": "3240x4864" },
  "21:9": { "2K": "2560x1100", "4K": "5404x2316" },
  "9:21": { "2K": "1100x2560", "4K": "2316x5404" }
};

function inferSeedreamPreset(size: string): { aspectRatio: string; resolution: "2K" | "4K" } | null {
  const value = size.trim().toLowerCase();
  const lookup: Record<string, { aspectRatio: string; resolution: "2K" | "4K" }> = {
    "2048x2048": { aspectRatio: "1:1", resolution: "2K" },
    "4096x4096": { aspectRatio: "1:1", resolution: "4K" },
    "2304x1728": { aspectRatio: "4:3", resolution: "2K" },
    "4608x3456": { aspectRatio: "4:3", resolution: "4K" },
    "1728x2304": { aspectRatio: "3:4", resolution: "2K" },
    "3456x4608": { aspectRatio: "3:4", resolution: "4K" },
    "2560x1440": { aspectRatio: "16:9", resolution: "2K" },
    "5404x3040": { aspectRatio: "16:9", resolution: "4K" },
    "1440x2560": { aspectRatio: "9:16", resolution: "2K" },
    "3040x5404": { aspectRatio: "9:16", resolution: "4K" },
    "2432x1620": { aspectRatio: "3:2", resolution: "2K" },
    "4864x3240": { aspectRatio: "3:2", resolution: "4K" },
    "1620x2432": { aspectRatio: "2:3", resolution: "2K" },
    "3240x4864": { aspectRatio: "2:3", resolution: "4K" },
    "2560x1100": { aspectRatio: "21:9", resolution: "2K" },
    "5404x2316": { aspectRatio: "21:9", resolution: "4K" },
    "1100x2560": { aspectRatio: "9:21", resolution: "2K" },
    "2316x5404": { aspectRatio: "9:21", resolution: "4K" }
  };
  return lookup[value] || null;
}

function getSeedreamSizeOptions(aspectRatio: string, resolution: "2K" | "4K"): ImageSizeOption[] {
  const entry = SEEDREAM_SIZE_MATRIX[aspectRatio] || SEEDREAM_SIZE_MATRIX["16:9"];
  const options = [
    { value: entry["2K"], label: `${entry["2K"]} (${aspectRatio}, 2K)` },
    { value: entry["4K"], label: `${entry["4K"]} (${aspectRatio}, 4K)` }
  ];
  return resolution === "4K" ? [options[1], options[0]] : options;
}

function toMessageFromAssistant(text: string, conversationId: string): Message {
  return {
    id: crypto.randomUUID(),
    conversation_id: conversationId,
    role: "assistant",
    message_type: "chat",
    content: text,
    created_at: new Date().toISOString()
  };
}

export function ChatPage() {
  const queryClient = useQueryClient();
  const [selectedProjectSlug, setSelectedProjectSlug] = useState("all");
  const [selectedMode, setSelectedMode] = useState<DeliverableMode["id"]>("poster");
  const [activeThreadId, setActiveThreadId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [renameOpen, setRenameOpen] = useState(false);
  const [renameTarget, setRenameTarget] = useState<Thread | null>(null);
  const [localMessages, setLocalMessages] = useState<Message[]>([]);
  const [typingMessage, setTypingMessage] = useState<Message | null>(null);
  const [activeArtifact, setActiveArtifact] = useState<Artifact | null>(null);
  const [artifactPreviewOpen, setArtifactPreviewOpen] = useState(false);
  const [selectedArtifactVersionId, setSelectedArtifactVersionId] = useState<string | null>(null);
  const [researchRun, setResearchRun] = useState<{ id: string; status: string; summary: string; cached: boolean } | null>(null);
  const [composerAttachments, setComposerAttachments] = useState<ComposerAttachment[]>([]);
  const [imageModel, setImageModel] = useState<ImageGenerationModel>("gpt-image-1.5");
  const [imageAspectRatio, setImageAspectRatio] = useState("16:9");
  const [imageResolution, setImageResolution] = useState<"2K" | "4K">("2K");
  const [imageSize, setImageSize] = useState("1536x1024");
  const attachmentInputRef = useRef<HTMLInputElement | null>(null);
  const hasAutoSelectedThreadRef = useRef(false);
  const lastNonAllProjectSlugRef = useRef<string | null>(null);

  const brandsQuery = useQuery({
    queryKey: ["brands"],
    queryFn: getBrands
  });

  const threadsQuery = useQuery({
    queryKey: ["threads", CURRENT_USER_ID],
    queryFn: () => getThreads(CURRENT_USER_ID)
  });

  const currentThreadQuery = useQuery({
    queryKey: ["thread", activeThreadId],
    queryFn: () => (activeThreadId ? getThread(activeThreadId) : Promise.resolve(null)),
    enabled: Boolean(activeThreadId)
  });

  const preferencesQuery = useQuery({
    queryKey: ["preferences", CURRENT_USER_ID],
    queryFn: () => getPreferences(CURRENT_USER_ID)
  });

  const projects = useMemo<ProjectNotebook[]>(() => {
    return COMPANY_BLUEPRINTS.map((project) => {
      const brand = brandsQuery.data?.find((item) => item.slug === project.slug) || null;
      return {
        ...project,
        brand,
        id: brand?.id || project.slug
      };
    });
  }, [brandsQuery.data]);

  const fallbackProject = projects[0] || null;
  const activeProject = useMemo(() => {
    if (selectedProjectSlug === "all") {
      return null;
    }
    return projects.find((project) => project.slug === selectedProjectSlug) || null;
  }, [projects, selectedProjectSlug]);

  const actionProject = activeProject || (selectedProjectSlug === "all" ? null : fallbackProject);
  const activeBrandId = activeProject?.brand?.id || null;
  const companyChoices = useMemo(
    () => [
      { value: "all", label: "All companies" },
      ...projects.map((project) => ({ value: project.slug, label: project.title }))
    ],
    [projects]
  );
  const imageSizeOptions = useMemo<ImageSizeOption[]>(() => {
    if (imageModel === "seedream_4.5") {
      return getSeedreamSizeOptions(imageAspectRatio, imageResolution);
    }
    return GPT_IMAGE_SIZE_OPTIONS;
  }, [imageAspectRatio, imageModel, imageResolution]);

  const resolveThreadBrandId = () => {
    if (activeProject?.brand?.id) {
      return activeProject.brand.id;
    }
    const activeThread = threadsQuery.data?.find((thread) => thread.id === activeThreadId) || null;
    if (activeThread?.brand_id) {
      return activeThread.brand_id;
    }
    const rememberedSlug = lastNonAllProjectSlugRef.current;
    if (rememberedSlug) {
      const rememberedProject = projects.find((project) => project.slug === rememberedSlug) || null;
      if (rememberedProject?.brand?.id) {
        return rememberedProject.brand.id;
      }
    }
    const firstBrandedProject = projects.find((project) => project.brand?.id) || null;
    return firstBrandedProject?.brand?.id || null;
  };

  const syncSeedreamSelection = (nextAspectRatio: string, nextResolution: "2K" | "4K", nextSize?: string) => {
    const matrix = SEEDREAM_SIZE_MATRIX[nextAspectRatio] || SEEDREAM_SIZE_MATRIX["16:9"];
    const desiredSize = nextSize && Object.values(matrix).includes(nextSize) ? nextSize : matrix[nextResolution];
    setImageAspectRatio(nextAspectRatio);
    setImageResolution(nextResolution);
    setImageSize(desiredSize);
  };

  useEffect(() => {
    if (selectedProjectSlug !== "all") {
      lastNonAllProjectSlugRef.current = selectedProjectSlug;
    }
  }, [selectedProjectSlug]);

  const createThreadMutation = useMutation({
    mutationFn: (payload: { brandId: string; title: string | null }) =>
      createThread({
        user_id: CURRENT_USER_ID,
        brand_id: payload.brandId,
        title: payload.title
      }),
    onSuccess: (thread) => {
      queryClient.invalidateQueries({ queryKey: ["threads", CURRENT_USER_ID] });
      setActiveThreadId(thread.id);
      clearConversationUiState();
    }
  });

  const renameMutation = useMutation({
    mutationFn: ({ threadId, title }: { threadId: string; title: string }) => renameThread(threadId, title),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["threads", CURRENT_USER_ID] });
      setRenameOpen(false);
      setRenameTarget(null);
    }
  });

  const deleteThreadMutation = useMutation({
    mutationFn: (threadId: string) => deleteThread(threadId),
    onSuccess: async (deletedThread) => {
      queryClient.setQueryData<Thread[]>(["threads", CURRENT_USER_ID], (current = []) =>
        current.filter((thread) => thread.id !== deletedThread.id)
      );
      const wasActive = activeThreadId === deletedThread.id;
      const nextThread = wasActive ? getNextThreadAfterDeletion(deletedThread.id) : null;
      if (wasActive) {
        clearConversationUiState();
        setActiveThreadId(nextThread?.id || null);
      }
      await queryClient.invalidateQueries({ queryKey: ["threads", CURRENT_USER_ID] });
    }
  });

  const revokePreviewUrl = (url: string) => {
    if (url.startsWith("blob:")) {
      URL.revokeObjectURL(url);
    }
  };

  const clearComposerAttachments = () => {
    setComposerAttachments((current) => {
      for (const attachment of current) {
        revokePreviewUrl(attachment.previewUrl);
      }
      return [];
    });
  };

  const clearConversationUiState = () => {
    setLocalMessages([]);
    setTypingMessage(null);
    setActiveArtifact(null);
    setArtifactPreviewOpen(false);
    setSelectedArtifactVersionId(null);
    setResearchRun(null);
    setDraft("");
    clearComposerAttachments();
  };

  const getNextThreadAfterDeletion = (deletedThreadId: string) => {
    const cachedThreads = queryClient.getQueryData<Thread[]>(["threads", CURRENT_USER_ID]) || [];
    return cachedThreads.filter((thread) => thread.id !== deletedThreadId && thread.status !== "deleted")[0] || null;
  };

  useEffect(() => {
    if (imageModel !== "seedream_4.5") {
      return;
    }
    const matrix = SEEDREAM_SIZE_MATRIX[imageAspectRatio] || SEEDREAM_SIZE_MATRIX["16:9"];
    const options = [
      { aspectRatio: imageAspectRatio, resolution: "2K" as const, value: matrix["2K"] },
      { aspectRatio: imageAspectRatio, resolution: "4K" as const, value: matrix["4K"] }
    ];
    if (!options.some((option) => option.value === imageSize)) {
      setImageSize(matrix[imageResolution] || matrix["2K"]);
    }
  }, [imageAspectRatio, imageModel, imageResolution, imageSize]);

  useEffect(() => {
    if (imageModel !== "gpt-image-1.5") {
      return;
    }
    if (!GPT_IMAGE_SIZE_OPTIONS.some((option) => option.value === imageSize)) {
      setImageSize("1536x1024");
    }
  }, [imageModel, imageSize]);

  const uploadAttachmentsMutation = useMutation({
    mutationFn: async (files: File[]) => {
      const conversationId = activeThreadId || undefined;
      return uploadAttachments({
        user_id: CURRENT_USER_ID,
        brand_id: resolveThreadBrandId() || undefined,
        conversation_id: conversationId,
        files
      });
    }
  });

  const ensureConversation = async (title: string) => {
    if (activeThreadId) {
      return activeThreadId;
    }
    const brandId = resolveThreadBrandId();
    if (!brandId) {
      throw new Error("No company context is available yet");
    }
    const thread = await createThreadMutation.mutateAsync({
      brandId,
      title: null
    });
    return thread.id;
  };

  const handleAttachmentSelection = async (files: File[]) => {
    if (!files.length) return;
    const availableSlots = Math.max(0, 4 - composerAttachments.length);
    const nextFiles = files.slice(0, availableSlots);
    if (!nextFiles.length) return;

    const localItems = nextFiles.map((file) => ({
      id: crypto.randomUUID(),
      name: file.name,
      previewUrl: URL.createObjectURL(file),
      status: "uploading" as const,
      sourceFile: file
    })) as Array<ComposerAttachment & { sourceFile: File }>;
    setComposerAttachments((current) => [...current, ...localItems.map((item) => ({ id: item.id, name: item.name, previewUrl: item.previewUrl, status: item.status }))]);

    try {
      const uploaded = await uploadAttachmentsMutation.mutateAsync(nextFiles);
      const uploadedById = new Map(uploaded.map((item, index) => [localItems[index].id, item]));
      setComposerAttachments((current) =>
        current.map((item) => {
          const serverAttachment = uploadedById.get(item.id);
          if (!serverAttachment) return item;
          return {
            ...item,
            name: serverAttachment.file_name,
            previewUrl: serverAttachment.thumbnail_url || serverAttachment.public_url || item.previewUrl,
            status: "ready",
            attachmentId: serverAttachment.id,
            error: null
          };
        })
      );
    } catch (error) {
      const message = error instanceof Error ? error.message : "Upload failed";
      setComposerAttachments((current) =>
        current.map((item) =>
          localItems.some((entry) => entry.id === item.id)
            ? {
                ...item,
                status: "error",
                error: message
              }
            : item
        )
      );
    }
  };

  const removeComposerAttachment = (id: string) => {
    setComposerAttachments((current) => {
      const next = current.filter((item) => {
        if (item.id === id) {
          revokePreviewUrl(item.previewUrl);
          return false;
        }
        return true;
      });
      return next;
    });
  };

  const sendMutation = useMutation({
    mutationFn: async () => {
      const text = draft.trim();
      if (composerAttachments.some((attachment) => attachment.status === "uploading")) {
        throw new Error("Wait for attachments to finish uploading");
      }
      if (!text && composerAttachments.length === 0) {
        throw new Error("Write a message or attach an image first");
      }
      const threadId = await ensureConversation(`${actionProject?.title || "Notebook"} thread`);
      const prompt = text || "Analyze the attached image(s) and respond using the selected company brand context.";
      const attachmentIds = composerAttachments
        .filter((attachment): attachment is ComposerAttachment & { attachmentId: string } => attachment.status === "ready" && Boolean(attachment.attachmentId))
        .map((attachment) => attachment.attachmentId);

      const userMessage: Message = {
        id: crypto.randomUUID(),
        conversation_id: threadId,
        role: "user",
        message_type: "chat",
        content: prompt,
        created_at: new Date().toISOString()
      };

      setLocalMessages((current) => [...current, userMessage]);
      setTypingMessage(toMessageFromAssistant("Thinking...", threadId));

      let assistant: Message | null = null;
      let streamedText = "";
      const requestedSeedreamPreset = imageModel === "seedream_4.5" ? inferSeedreamPreset(imageSize) : null;
      const posterQualityMode = imageModel === "gpt-image-1.5" ? "luxury" : "standard";
      for await (const chunk of sendMessageStream({
          user_id: CURRENT_USER_ID,
          conversation_id: threadId,
          content: prompt,
          message_type: selectedMode,
          attachment_ids: attachmentIds,
          requested_size: imageSize,
          quality_mode: posterQualityMode,
          image_model: imageModel,
          image_aspect_ratio: imageModel === "seedream_4.5" ? (requestedSeedreamPreset?.aspectRatio || imageAspectRatio) : undefined,
          image_resolution: imageModel === "seedream_4.5" ? (requestedSeedreamPreset?.resolution || imageResolution) : undefined,
          image_size: imageSize,
          use_prompt_optimizer: true,
          use_db_contact_defaults: true,
          company_context: selectedProjectSlug
        })) {
        if (chunk.type === "assistant.delta") {
          streamedText += chunk.delta;
          setTypingMessage((current) =>
            current
              ? {
                  ...current,
                  content: streamedText
                }
              : toMessageFromAssistant(streamedText, threadId)
          );
        }
        if (chunk.type === "memory.hint") {
          setTypingMessage((current) => (current ? { ...current, content: `${current.content}\n\n${chunk.hint}` } : current));
        }
        if (chunk.type === "artifact.ready") {
          setActiveArtifact(chunk.artifact);
        }
        if (chunk.type === "assistant.final") {
          assistant = chunk.message;
          setTypingMessage(null);
        }
      }

      if (!assistant) {
        assistant = toMessageFromAssistant(streamedText || "Response complete.", threadId);
      }

      setLocalMessages((current) => [...current, assistant as Message]);
      setDraft("");
      clearComposerAttachments();
      queryClient.invalidateQueries({ queryKey: ["threads", CURRENT_USER_ID] });
      queryClient.invalidateQueries({ queryKey: ["thread", threadId] });
      queryClient.invalidateQueries({ queryKey: ["artifact-status", activeArtifact?.id] });
      return assistant;
    }
  });

  const generateArtifactMutation = useMutation({
    mutationFn: async (kind: "poster" | "ppt" | "article" | "script" | "video") => {
      const brandId = resolveThreadBrandId();
      if (!brandId) {
        throw new Error("No company context is available yet");
      }
      const threadId = await ensureConversation(`${actionProject?.title || "Notebook"} ${kind}`);
      const sourceMessageId = localMessages.at(-1)?.id || crypto.randomUUID();
      const prompt = draft.trim() || activeProject?.startPrompt || `Create a ${kind} for this thread`;
      const posterQualityMode = imageModel === "gpt-image-1.5" ? "luxury" : "standard";
      const result = await generateArtifact(kind, {
        user_id: CURRENT_USER_ID,
        brand_id: brandId,
        conversation_id: threadId,
        title: `${actionProject?.title || "Project"} ${kind}`,
        prompt,
        created_by_message_id: sourceMessageId,
        requested_size: imageSize,
        quality_mode: posterQualityMode,
        image_model: imageModel,
        image_aspect_ratio: imageModel === "seedream_4.5" ? (inferSeedreamPreset(imageSize)?.aspectRatio || imageAspectRatio) : undefined,
        image_resolution: imageModel === "seedream_4.5" ? (inferSeedreamPreset(imageSize)?.resolution || imageResolution) : undefined,
        image_size: imageSize,
        use_prompt_optimizer: true,
        use_db_contact_defaults: true,
        company_context: selectedProjectSlug
      });
      setActiveArtifact(result.artifact);
      setArtifactPreviewOpen(false);
      setDraft("");
      setResearchRun(null);
      queryClient.invalidateQueries({ queryKey: ["thread", threadId] });
      return result;
    }
  });

  const researchMutation = useMutation({
    mutationFn: async () => {
      const brandId = resolveThreadBrandId();
      if (!brandId) {
        throw new Error("No company context is available yet");
      }
      const threadId = await ensureConversation(`${actionProject?.title || "Notebook"} research`);
      const queryText = draft.trim() || actionProject?.startPrompt || `Research ${actionProject?.title || "this company"}`;
      const result = await runResearch({
        user_id: CURRENT_USER_ID,
        brand_id: brandId,
        conversation_id: threadId,
        query_text: queryText
      });
      const run = result.run as { id: string; status: string; result_summary?: string | null };
      setResearchRun({
        id: run.id,
        status: run.status,
        summary: run.result_summary || queryText,
        cached: result.cached
      });
      setActiveArtifact(null);
      setArtifactPreviewOpen(false);
      setDraft("");
      queryClient.invalidateQueries({ queryKey: ["thread", threadId] });
      return result;
    }
  });

  const artifactStatusQuery = useQuery({
    queryKey: ["artifact-status", activeArtifact?.id],
    queryFn: () => (activeArtifact?.id ? getArtifact(activeArtifact.id) : Promise.resolve(null)),
    enabled: Boolean(activeArtifact?.id),
    refetchInterval: (query) => {
      const status = (query.state.data as Artifact | null | undefined)?.status;
      return status && status !== "ready" && status !== "failed" && status !== "archived" ? 2500 : false;
    }
  });

  const activeArtifactView = artifactStatusQuery.data || activeArtifact;

  const artifactVersionsQuery = useQuery({
    queryKey: ["artifact-versions", activeArtifactView?.id],
    queryFn: () => (activeArtifactView?.id ? getArtifactVersions(activeArtifactView.id) : Promise.resolve([] as ArtifactVersion[])),
    enabled: Boolean(artifactPreviewOpen && activeArtifactView?.id)
  });

  const sortedArtifactVersions = useMemo(() => {
    return [...(artifactVersionsQuery.data || [])].sort((left, right) => right.version_number - left.version_number);
  }, [artifactVersionsQuery.data]);

  const latestArtifactVersion = sortedArtifactVersions[0] || null;
  const selectedArtifactVersion =
    sortedArtifactVersions.find((version) => version.id === selectedArtifactVersionId) ||
    latestArtifactVersion;

  useEffect(() => {
    if (artifactStatusQuery.data) {
      setActiveArtifact(artifactStatusQuery.data);
    }
  }, [artifactStatusQuery.data]);

  useEffect(() => {
    if (!artifactPreviewOpen) {
      setSelectedArtifactVersionId(null);
      return;
    }
    const firstVersion = sortedArtifactVersions[0];
    if (!selectedArtifactVersionId && firstVersion) {
      setSelectedArtifactVersionId(firstVersion.id);
    }
  }, [artifactPreviewOpen, selectedArtifactVersionId, sortedArtifactVersions]);

  useEffect(() => {
    if (!artifactPreviewOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setArtifactPreviewOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [artifactPreviewOpen]);

  const selectedThread = useMemo(
    () => threadsQuery.data?.find((thread: Thread) => thread.id === activeThreadId) || null,
    [activeThreadId, threadsQuery.data]
  );

  const mergedMessages = useMemo(() => {
    const serverMessages = currentThreadQuery.data?.messages || [];
    const combined = [...serverMessages, ...localMessages];
    const seen = new Set<string>();
    return combined.filter((message) => {
      if (seen.has(message.id)) return false;
      seen.add(message.id);
      return true;
    });
  }, [currentThreadQuery.data?.messages, localMessages]);

  const memoryHint = useMemo<string | null>(() => {
    const rawPreferences = preferencesQuery.data || [];
    if (Array.isArray(rawPreferences)) {
      for (const preference of rawPreferences.slice(0, 3)) {
        const key = String((preference as { preference_key?: string }).preference_key || "");
        const value = String(((preference as { preference_value?: { value?: string } }).preference_value?.value) || "");
        if (key && value) {
          return buildMemoryHint({ key, value });
        }
      }
    }
    return activeProject ? `Using project memory for ${activeProject.title}` : null;
  }, [activeProject, preferencesQuery.data]);

  useEffect(() => {
    if (hasAutoSelectedThreadRef.current) {
      return;
    }
    if (!threadsQuery.data?.length || activeThreadId) {
      return;
    }
    setActiveThreadId(threadsQuery.data[0].id);
    hasAutoSelectedThreadRef.current = true;
  }, [activeThreadId, threadsQuery.data]);

  useEffect(() => {
    if (currentThreadQuery.data?.messages) {
      setLocalMessages([]);
    }
  }, [currentThreadQuery.data]);

  const visibleThreads = threadsQuery.data || [];

  const activeBrandLabel = activeProject?.title || "All companies";

  return (
    <>
      <input
        ref={attachmentInputRef}
        type="file"
        accept="image/*"
        multiple
        hidden
        onChange={(event) => {
          const files = Array.from(event.target.files || []);
          event.target.value = "";
          void handleAttachmentSelection(files);
        }}
      />
      <ChatLayout
        sidebar={
          <Sidebar
            brandLabel={activeBrandLabel}
            threads={visibleThreads}
            activeThreadId={activeThreadId}
            onSelectThread={(threadId) => {
              setActiveThreadId(threadId);
              clearConversationUiState();
            }}
            onNewChat={() => {
              const brandId = resolveThreadBrandId();
              if (!brandId) return;
              void createThreadMutation.mutateAsync({
                brandId,
                title: null
              });
            }}
            onRenameThread={(thread: Thread) => {
              setRenameTarget(thread);
              setRenameOpen(true);
            }}
            onDeleteThread={(thread: Thread) => {
              const confirmed = window.confirm(`Delete thread "${thread.title || "Untitled thread"}"? This cannot be undone.`);
              if (!confirmed) return;
              void deleteThreadMutation.mutateAsync(thread.id);
            }}
          />
        }
        main={
          <main className="chat-main">
            <div className="company-context-bar">
              <label className="company-context-field">
                <span>Company context</span>
                <select value={selectedProjectSlug} onChange={(event) => setSelectedProjectSlug(event.target.value)}>
                  {companyChoices.map((choice) => (
                    <option key={choice.value} value={choice.value}>
                      {choice.label}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            <div className="chat-header">
              <div className="chat-header-copy">
                <div className="chat-title">{selectedThread?.title || (activeProject ? `${activeProject.title} thread` : "New chat")}</div>
                <div className="chat-subtitle">
                  {activeProject?.summary || "Conversation-first marketing workspace"} · {selectedMode.toUpperCase()}
                </div>
              </div>
              <div className="chat-header-actions">
                <span className="project-pill">{activeProject?.category || "All companies"}</span>
                <span className="chat-status">{sendMutation.isPending ? "Streaming response..." : "Ready"}</span>
              </div>
            </div>

            {memoryHint ? <div className="memory-banner">{memoryHint}</div> : null}

            <section className={`conversation-canvas ${mergedMessages.length ? "filled" : "empty"}`}>
              {mergedMessages.length === 0 ? (
                <div className="empty-state">
                  <div className="empty-state-kicker">Start from the notebook</div>
                  <h2>
                    Build a poster, PPT, research brief, or video for {activeProject?.title || "any company"}.
                  </h2>
                  <p>{actionProject?.startPrompt || "Choose a company context above, then start chatting like ChatGPT."}</p>
                  <div className="empty-state-chips">
                    <span>logo at top</span>
                    <span>QR footer</span>
                    <span>theme colors</span>
                    <span>brand memory</span>
                  </div>
                </div>
              ) : (
                <MessageList messages={mergedMessages} typingMessage={typingMessage} activeArtifact={activeArtifact} />
              )}
            </section>

            <div className="composer-area">
              <div className="quick-actions">
                <button className="ghost-button" type="button" onClick={() => void generateArtifactMutation.mutateAsync("poster")} disabled={!resolveThreadBrandId() || generateArtifactMutation.isPending}>
                  Update this poster
                </button>
                <button className="ghost-button" type="button" onClick={() => void generateArtifactMutation.mutateAsync("ppt")} disabled={!resolveThreadBrandId() || generateArtifactMutation.isPending}>
                  Modify slide 3
                </button>
                <button className="ghost-button" type="button" onClick={() => setDraft((current) => `${current}${current ? " " : ""}Shorten this.`)}>
                  Shorten this
                </button>
                <button className="ghost-button" type="button" onClick={() => void sendMutation.mutateAsync()} disabled={!draft.trim() || sendMutation.isPending}>
                  Regenerate
                </button>
              </div>
              <InputBox
                value={draft}
                disabled={sendMutation.isPending || uploadAttachmentsMutation.isPending}
                loading={sendMutation.isPending}
                attachments={composerAttachments}
                imageModel={imageModel}
                imageAspectRatio={imageAspectRatio}
                imageResolution={imageResolution}
                imageSize={imageSize}
                imageSizeOptions={imageSizeOptions}
                onChange={setDraft}
                onSend={() => sendMutation.mutateAsync()}
                onAttachClick={() => attachmentInputRef.current?.click()}
                onRemoveAttachment={removeComposerAttachment}
                onImageModelChange={(next) => {
        setImageModel(next);
        if (next === "seedream_4.5") {
          syncSeedreamSelection(imageAspectRatio || "16:9", imageResolution, imageSize);
          return;
        }
        if (!GPT_IMAGE_SIZE_OPTIONS.some((option) => option.value === imageSize)) {
          setImageSize("1536x1024");
        }
      }}
                onImageAspectRatioChange={(next) => {
                  const matrix = SEEDREAM_SIZE_MATRIX[next] || SEEDREAM_SIZE_MATRIX["16:9"];
                  const selectedSize = matrix[imageResolution];
                  setImageAspectRatio(next);
                  if (imageModel === "seedream_4.5") {
                    setImageSize(selectedSize);
                  }
                }}
                onImageResolutionChange={(next) => {
                  const normalized = next === "4K" ? "4K" : "2K";
                  const matrix = SEEDREAM_SIZE_MATRIX[imageAspectRatio] || SEEDREAM_SIZE_MATRIX["16:9"];
                  setImageResolution(normalized);
                  if (imageModel === "seedream_4.5") {
                    setImageSize(matrix[normalized]);
                  }
                }}
                onImageSizeChange={(next) => {
                  setImageSize(next);
                  if (imageModel === "seedream_4.5") {
                    const inferred = inferSeedreamPreset(next);
                    if (inferred) {
                      setImageAspectRatio(inferred.aspectRatio);
                      setImageResolution(inferred.resolution);
                    }
                  }
                }}
              />
            </div>
          </main>
        }
        rail={
          <NotebookRail
            projects={projects}
            activeProjectId={selectedProjectSlug}
            activeMode={selectedMode}
            onSelectMode={setSelectedMode}
            onGenerate={(modeId) => {
              setSelectedMode(modeId);
              if (modeId === "research") {
                void researchMutation.mutateAsync();
                return;
              }
              void generateArtifactMutation.mutateAsync(modeId);
            }}
            isGenerating={generateArtifactMutation.isPending || researchMutation.isPending}
          />
        }
      />

      <ThreadRenameDialog
        thread={renameTarget}
        open={renameOpen}
        onClose={() => {
          setRenameOpen(false);
          setRenameTarget(null);
        }}
        onSave={(threadId, title) => renameMutation.mutate({ threadId, title })}
      />

      {artifactPreviewOpen && activeArtifactView ? (
        <div className="artifact-lightbox" role="dialog" aria-modal="true" aria-label="Artifact version compare" onClick={() => setArtifactPreviewOpen(false)}>
          <div className="artifact-lightbox-panel" onClick={(event) => event.stopPropagation()}>
            <button className="artifact-lightbox-close" type="button" aria-label="Close preview" onClick={() => setArtifactPreviewOpen(false)}>
              X
            </button>
              <div className="artifact-lightbox-header">
                <div>
                  <div className="artifact-lightbox-kicker">Version history</div>
                  <div className="artifact-lightbox-title">{activeArtifactView.title}</div>
                  <div className="artifact-lightbox-subtitle">Compare the latest render with an earlier version side by side.</div>
                </div>
                <div className="artifact-lightbox-actions">
                  <button
                    className="ghost-button artifact-link"
                    type="button"
                    onClick={() => void downloadArtifactFile(activeArtifactView.id, `${activeArtifactView.title || "artifact"}.png`)}
                  >
                    Download latest
                  </button>
                  <button
                    className="ghost-button artifact-link"
                    type="button"
                    onClick={() => {
                      if (!selectedArtifactVersion) return;
                      void downloadArtifactFile(activeArtifactView.id, `${activeArtifactView.title || "artifact"}-v${selectedArtifactVersion.version_number}.png`);
                    }}
                  >
                    Download selected
                  </button>
                </div>
              </div>

            <div className="artifact-version-compare">
              <aside className="artifact-version-rail">
                <div className="artifact-version-rail-title">Versions</div>
                <div className="artifact-version-list">
                  {sortedArtifactVersions.length ? (
                    sortedArtifactVersions.map((version, index) => {
                      const isActive = version.id === (selectedArtifactVersion?.id || latestArtifactVersion?.id);
                      return (
                        <button
                          key={version.id}
                          type="button"
                          className={`artifact-version-item${isActive ? " active" : ""}`}
                          onClick={() => {
                            setSelectedArtifactVersionId(version.id);
                            setArtifactPreviewOpen(true);
                          }}
                        >
                          <div className="artifact-version-item-top">
                            <span>Version {version.version_number}</span>
                            <span>{index === 0 ? "Latest" : "Earlier"}</span>
                          </div>
                          <div className="artifact-version-item-body">
                            <span>{new Date(version.created_at).toLocaleString()}</span>
                            <span>{version.render_status}</span>
                          </div>
                        </button>
                      );
                    })
                  ) : (
                    <div className="admin-empty">No saved versions yet.</div>
                  )}
                </div>
              </aside>

              <section className="artifact-compare-grid">
                <div className="artifact-compare-card">
                  <div className="artifact-compare-label">
                    <span>Latest</span>
                    <button className="ghost-button artifact-link" type="button" onClick={() => void downloadArtifactFile(activeArtifactView.id, `${activeArtifactView.title || "artifact"}.png`)}>
                      Download
                    </button>
                  </div>
                  <div className="artifact-compare-preview">
                    {latestArtifactVersion?.preview_url || latestArtifactVersion?.download_url ? (
                      <img
                        src={latestArtifactVersion.preview_url || latestArtifactVersion.download_url || `/v1/artifacts/${activeArtifactView.id}/download`}
                        alt={`Latest version of ${activeArtifactView.title}`}
                      />
                    ) : (
                      <div className="artifact-compare-placeholder">Latest render preview will appear here.</div>
                    )}
                  </div>
                </div>

                <div className="artifact-compare-card">
                  <div className="artifact-compare-label">
                    <span>{selectedArtifactVersion?.id === latestArtifactVersion?.id ? "Selected = Latest" : "Selected version"}</span>
                    <button
                      className="ghost-button artifact-link"
                      type="button"
                      onClick={() => {
                        if (!selectedArtifactVersion) return;
                        void downloadArtifactFile(activeArtifactView.id, `${activeArtifactView.title || "artifact"}-v${selectedArtifactVersion.version_number}.png`);
                      }}
                    >
                      Download
                    </button>
                  </div>
                  <div className="artifact-compare-preview">
                    {selectedArtifactVersion?.preview_url || selectedArtifactVersion?.download_url ? (
                      <img
                        src={selectedArtifactVersion.preview_url || selectedArtifactVersion.download_url || `/v1/artifacts/${activeArtifactView.id}/download`}
                        alt={`Selected version ${selectedArtifactVersion.version_number} of ${activeArtifactView.title}`}
                      />
                    ) : (
                      <div className="artifact-compare-placeholder">Pick a version from the history rail.</div>
                    )}
                  </div>
                </div>
              </section>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
