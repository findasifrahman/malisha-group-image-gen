import type { DeliverableMode, NotebookCompany } from "./types";

export const CURRENT_USER_ID = "00000000-0000-0000-0000-000000000001";

export const COMPANY_BLUEPRINTS: NotebookCompany[] = [
  {
    slug: "malishaedu",
    title: "MalishaEdu",
    website: "https://malishaedu.com/",
    category: "Education",
    summary: "Scholarship, admissions, academic trust, and student growth campaigns.",
    accent: "#2F80ED",
    accentSecondary: "#56CCF2",
    qrHint: "Admissions, scholarship, and educational conversion assets.",
    startPrompt: "Create a poster for MalishaEdu with a clean educational tone, logo top, QR footer, and blue theme."
  },
  {
    slug: "brhc",
    title: "BRHC",
    website: "https://www.chinahealthcare.center/",
    category: "Healthcare",
    summary: "Hospital, clinic, and patient care communications.",
    accent: "#1F6E8C",
    accentSecondary: "#99C2D4",
    qrHint: "Healthcare awareness, appointments, and clinic services.",
    startPrompt: "Create a healthcare poster for BRHC with calming colors, logo at the top, QR at the bottom, and professional copy."
  },
  {
    slug: "easylink",
    title: "EasyLink",
    website: "https://www.gzeasylink.com/",
    category: "Business",
    summary: "Lead generation, conversion, and service promotion campaigns.",
    accent: "#00A86B",
    accentSecondary: "#8DE1B7",
    qrHint: "Lead capture, contact, and service inquiry assets.",
    startPrompt: "Create a conversion-focused poster for EasyLink with bold green brand tones and a clean call to action."
  },
  {
    slug: "al-barakah",
    title: "Al-Barakah Restaurant",
    website: "https://www.facebook.com/albarakahrestaurantguangzhou",
    category: "Food & Hospitality",
    summary: "Restaurant promos, menu highlights, Ramadan/festival campaigns, and community posts.",
    accent: "#7C5C3D",
    accentSecondary: "#D8C3A5",
    qrHint: "Menu, delivery, location, and social follow-up assets.",
    startPrompt: "Create a warm restaurant poster for Al-Barakah with logo top, QR footer, and earthy hospitality colors."
  },
  {
    slug: "chimpex-international",
    title: "Chimpex International",
    website: "https://ychimpex.vercel.app/",
    category: "Import / Export",
    summary: "Global trade, company profile, and business development communication.",
    accent: "#4C1D95",
    accentSecondary: "#A78BFA",
    qrHint: "Corporate profile, business intro, and international trust assets.",
    startPrompt: "Create a polished corporate infographic for Chimpex International with premium purple branding."
  }
];

export const DELIVERABLE_MODES: DeliverableMode[] = [
  {
    id: "poster",
    label: "Poster / Infographic",
    description: "Branded one-pagers with deterministic layout, logo header, QR footer, and contact block.",
    promptHint: "Use when you want a sales poster, event notice, scholarship sheet, or social graphic."
  },
  {
    id: "ppt",
    label: "PPT Deck",
    description: "Gamma-like presentation planning capped at 12 slides with clean card-based layouts.",
    promptHint: "Use when you want an executive presentation, pitch deck, or training deck."
  },
  {
    id: "research",
    label: "Research Notebook",
    description: "Search, scrape, summarize, and save citations into project memory.",
    promptHint: "Use when you need sources, market context, competitive notes, or brand discovery."
  },
  {
    id: "video",
    label: "Video Story",
    description: "Storyboard, voice script, ElevenLabs narration, and ffmpeg assembly for MP4 output.",
    promptHint: "Use when you want a social video, ad reel, or explainers with narration."
  }
];
