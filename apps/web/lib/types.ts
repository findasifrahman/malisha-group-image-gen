export type Thread = {
  id: string;
  user_id: string;
  brand_id: string;
  title: string | null;
  status: "active" | "archived" | "deleted";
  last_message_at: string | null;
};

export type MessageRole = "user" | "assistant" | "system" | "tool";

export type Message = {
  id: string;
  conversation_id: string;
  role: MessageRole;
  message_type: string;
  content: string;
  created_at: string;
  content_json?: Record<string, unknown>;
};

export type AttachmentRecord = {
  id: string;
  file_name: string;
  mime_type: string;
  size_bytes?: number | null;
  public_url?: string | null;
  thumbnail_url?: string | null;
  storage_object_key: string;
  thumbnail_object_key?: string | null;
  uploaded?: boolean;
  conversation_id?: string | null;
};

export type Brand = {
  id: string;
  slug: string;
  name: string;
  primary_color?: string | null;
  secondary_color?: string | null;
  logo_placeholder?: string | null;
  contact_info?: Record<string, unknown>;
  description?: string | null;
  voice_tone?: string | null;
  default_language?: string | null;
};

export type BrandDiscoverySource = {
  url: string;
  title?: string | null;
  snippet?: string | null;
  cleaned_text?: string | null;
  theme_colors?: string[];
};

export type BrandDiscoveryResult = {
  brand_id: string;
  website_url?: string | null;
  primary_color?: string | null;
  secondary_color?: string | null;
  phone?: string | null;
  address?: string | null;
  social_links?: string[];
  voice_tone?: string | null;
  notes?: string[];
  sources?: BrandDiscoverySource[];
};

export type BrandAsset = {
  id: string;
  brand_id: string;
  asset_type: "logo" | "qr" | "reference" | "social" | string;
  file_name: string;
  mime_type: string;
  storage_object_key?: string | null;
  public_url?: string | null;
  local_path?: string | null;
  metadata_json?: Record<string, unknown>;
};

export type NotebookCompany = {
  slug: string;
  title: string;
  website: string;
  category: string;
  summary: string;
  accent: string;
  accentSecondary: string;
  qrHint: string;
  startPrompt: string;
};

export type DeliverableMode = {
  id: "poster" | "ppt" | "research" | "video";
  label: string;
  description: string;
  promptHint: string;
};

export type ImageGenerationModel = "gpt-image-1.5" | "seedream_4.5";

export type Artifact = {
  id: string;
  title: string;
  artifact_type: "poster" | "ppt" | "article" | "script" | "video";
  status: "draft" | "generating" | "ready" | "failed" | "archived";
  current_version_id?: string | null;
  context_json?: Record<string, unknown>;
};

export type ArtifactVersion = {
  id: string;
  artifact_id: string;
  version_number: number;
  checksum: string;
  render_status: string;
  created_at: string;
  preview_url?: string | null;
  download_url?: string | null;
  generation_prompt?: string | null;
  quality_mode?: string | null;
  image_model?: string | null;
  image_aspect_ratio?: string | null;
  image_resolution?: string | null;
  overlay_zones?: Record<string, unknown> | null;
  asset_context?: Record<string, unknown> | null;
  raw_hero_url?: string | null;
  final_image_url?: string | null;
  provider?: string | null;
  model?: string | null;
  requested_size?: string | null;
  actual_canvas_size?: Record<string, unknown> | null;
  optimized_prompt?: string | null;
  negative_prompt?: string | null;
  footer_text?: string | null;
  asset_preprocessing?: Record<string, unknown> | null;
  backing_plate_added?: boolean | null;
  logo_backing_plate_added?: boolean | null;
  qr_backing_plate_added?: boolean | null;
  db_contact_defaults_used?: boolean | null;
};

export type MemoryHint = {
  key: string;
  value: string;
};

export type SendMessageRequest = {
  user_id: string;
  conversation_id: string;
  content: string;
  message_type?: string;
  parent_message_id?: string | null;
  attachment_ids?: string[];
  requested_size?: string;
  quality_mode?: string;
  image_model?: ImageGenerationModel;
  image_aspect_ratio?: string | null;
  image_resolution?: string | null;
  image_size?: string | null;
  use_prompt_optimizer?: boolean;
  use_db_contact_defaults?: boolean;
  template_id?: string | null;
  company_context?: string | null;
};
