from pydantic import BaseModel, Field


class PosterContentBlock(BaseModel):
    block_type: str
    text: str
    priority: int = 0


class PosterSection(BaseModel):
    id: str
    type: str
    order: int
    text: str | None = None
    data: dict | None = None


class PosterLayout(BaseModel):
    template_id: str
    sections: list[PosterSection]


class PosterVisualStyle(BaseModel):
    palette: list[str]
    typography: dict = Field(default_factory=dict)
    image_style: str


class PosterOverlayZone(BaseModel):
    x: float
    y: float
    w: float
    h: float
    gravity: str = "top-left"
    padding: int = 0
    backing: str | None = None


class PosterOverlayZones(BaseModel):
    logo_zone: PosterOverlayZone
    qr_zone: PosterOverlayZone


class PosterPromptOptimizationPlan(BaseModel):
    optimized_image_prompt: str
    optimized_negative_prompt: str
    footer_text: str | None = None
    inferred_title: str | None = None
    inferred_subtitle: str | None = None
    campaign_notes: list[str] = Field(default_factory=list)
    requested_size: str | None = None
    quality_mode: str | None = None


class PosterPlan(BaseModel):
    title: str
    subtitle: str | None = None
    audience: str
    brand_id: str
    format: str = "poster"
    size: str = "1024x1024"
    requested_size: str | None = None
    image_model: str | None = None
    image_aspect_ratio: str | None = None
    image_resolution: str | None = None
    layout: PosterLayout
    content_blocks: list[PosterContentBlock]
    visual_style: PosterVisualStyle
    hero_image: dict | None = None
    background_image: dict | None = None
    overlay_zones: PosterOverlayZones | None = None
    quality_mode: str = "standard"
    asset_context: dict | None = None
    footer_text: str | None = None
    use_prompt_optimizer: bool = True
    use_db_contact_defaults: bool = True
    cta: str | None = None
    notes: list[str] = Field(default_factory=list)


class PPTBlock(BaseModel):
    type: str
    content: dict


class PPTSlide(BaseModel):
    slide_number: int
    layout_type: str
    title: str
    subtitle: str | None = None
    blocks: list[PPTBlock]
    speaker_notes: str | None = None


class PPTTheme(BaseModel):
    template_id: str
    colors: list[str] = Field(default_factory=list)
    fonts: dict = Field(default_factory=dict)


class PPTPlan(BaseModel):
    title: str
    brand_id: str
    language: str | None = None
    audience: str | None = None
    slide_count: int = Field(le=12)
    theme: PPTTheme | None = None
    slides: list[PPTSlide]


class ResearchClaimSource(BaseModel):
    source_url: str
    quote: str | None = None


class ResearchClaim(BaseModel):
    claim: str
    supporting_sources: list[ResearchClaimSource] = Field(default_factory=list)


class ResearchSection(BaseModel):
    heading: str
    points: list[str] = Field(default_factory=list)


class ResearchCitation(BaseModel):
    source_url: str
    title: str
    retrieved_at: str | None = None


class ResearchArticlePlan(BaseModel):
    title: str
    subtitle: str | None = None
    thesis: str
    tone: str | None = None
    audience: str | None = None
    word_count_target: int | None = None
    outline: list[ResearchSection]
    claims: list[ResearchClaim] = Field(default_factory=list)
    citations: list[ResearchCitation] = Field(default_factory=list)


class ScriptDialogueLine(BaseModel):
    speaker: str
    text: str


class ScriptSection(BaseModel):
    scene_id: str
    purpose: str
    dialogue: list[ScriptDialogueLine]
    visual_notes: str | None = None
    timing_seconds: int | None = None


class ScriptPlan(BaseModel):
    title: str
    audience: str
    goal: str
    tone: str | None = None
    duration_minutes: float | None = None
    sections: list[ScriptSection]


class VoiceoverPlan(BaseModel):
    provider: str
    voice: str
    script: str
    pace: str | None = None


class VideoScene(BaseModel):
    scene_id: str
    duration_seconds: int
    visuals: list[dict] = Field(default_factory=list)
    caption: str
    animation_notes: str | None = None


class VideoStoryboardPlan(BaseModel):
    title: str
    brand_id: str
    aspect_ratio: str = "16:9"
    target_duration_seconds: int | None = None
    voiceover: VoiceoverPlan
    scenes: list[VideoScene]
    music: dict | None = None
    cta: str | None = None
