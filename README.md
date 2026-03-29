# malisha-group-marketing-agent

Conversation-first AI creative platform for branded marketing generation.

This repository is organized as a monorepo with a FastAPI backend, a Next.js chat UI, and shared packages for types and config. The backend is currently implemented with SQLModel/SQLAlchemy async on PostgreSQL.

## What this system does

- ChatGPT-style threaded conversations
- Persistent memory across threads and brands
- Deterministic poster and infographic generation
- Gamma-like presentation generation up to 12 slides
- Research-backed article and speech generation
- Video pipeline with storyboard, ElevenLabs voiceover, and ffmpeg assembly
- Brand-aware generation for MalishaEdu, BRHC, EasyLink, Al-Barakah Restaurant, and Chimpex International

## How config works

- `apps/api/app/core/config.py` defines the typed settings contract used by the backend.
- `apps/api/.env` is the file you edit for local values.
- `apps/api/.env.example` is the template you copy from.
- You should not normally edit `config.py` just to change credentials or environment-specific values.
- If an environment variable is present in `.env`, it overrides the default in `config.py`.

## Repository structure

```text
malisha-group-marketing-agent/
  apps/
    api/
      app/
        api/          # FastAPI routers and dependencies
        assets/       # Template JSON for posters and other deterministic outputs
        core/         # Config, DB, queue, logging, seed data
        models/       # SQLModel entities
        providers/    # OpenAI / Zhipu provider abstraction
        schemas/      # Pydantic schemas for chat, memory, LLM output, research
        services/     # Business logic, renderers, memory, research, generation
        workers/      # Async job worker entrypoint
      pyproject.toml
      .env.example
    web/
      app/            # Next.js App Router shell
      components/     # Chat UI components
      lib/            # Client API helpers and types
      .env.example
  packages/
    config/
    shared/
    types/
    ui/
  infra/
    docker/           # Docker Compose for Postgres and Redis
  docs/
    architecture.md
  README.md
```

## Backend architecture

The backend is split into modular layers:

- `api`
  - HTTP routes for chat, memory, artifacts, generation, research, and admin
- `core`
  - settings, database lifecycle, queue helpers, logging, seed data
- `models`
  - SQLModel entities for users, brands, conversations, memory, artifacts, jobs, and research
- `schemas`
  - request and response validation with Pydantic
- `services`
  - all business logic, including memory assembly and deterministic renderers
- `providers`
  - unified LLM abstraction for OpenAI and Zhipu
- `workers`
  - async job execution for generation, research, and rendering

## Database layer

This codebase currently uses SQLModel/SQLAlchemy async with PostgreSQL.

- There is no Prisma setup in the current backend.
- Tables are created on startup when `AUTO_CREATE_TABLES=true`.
- Core brands are seeded automatically on startup and the operation is idempotent.

If you want Prisma later, that would be a separate migration path. The current implementation and runbook are SQLModel-based.

## Seeded brands

The API seeds these brands automatically:

- MalishaEdu
- BRHC
- EasyLink
- Al-Barakah Restaurant
- Healthcare
- Chimpex International

Each brand includes:

- colors
- logo placeholder
- contact info
- voice tone
- default language

The `/admin` UI lets you update those fields and upload the real logo and QR image per company. The renderers then compose the final poster, PPT, and video using those saved assets instead of relying on the model to invent them.
The `/admin` UI also has a website-research autofill flow that uses Scrapling plus the LLM provider to discover primary colors, phone, address, and social links from a company website. Logo and QR remain manual uploads by design.

## Local development

### Recommended setup on Windows

Use your local PostgreSQL instance for development and keep Redis on Railway, since Docker on Windows can be inconvenient for this stack.

You only need Docker if you want an optional local Postgres or Redis container for testing. The backend does not require Docker to run.

### 1. Configure the backend

Copy the example env file and fill in real values:

```bash
copy apps\api\.env.example apps\api\.env
```

Set at least:

- `DATABASE_URL` to your local PostgreSQL connection string
- `REDIS_URL` to your Railway Redis connection string
- `OPENAI_API_KEY`
- `ZHIPU_API_KEY` if you plan to use Zhipu
- `ELEVENLABS_API_KEY` if you plan to generate video voiceovers

### 2. Install and run the backend

From `apps/api`:

```bash
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .
malisha-api
```

Run the background worker in a second terminal:

```bash
cd apps/api
.venv\Scripts\Activate.ps1
malisha-worker
```

The API entrypoint runs on port `8000` by default.

### 3. Configure and run the web app

Copy the frontend env file:

```bash
copy apps\web\.env.example apps\web\.env
```

Install workspace dependencies and start the UI:

```bash
pnpm install
pnpm dev:web
```

The frontend expects the API at `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000`.

### Optional Docker

If you want local containers, the compose file is here:

```bash
docker compose -f infra/docker/docker-compose.yml up -d
```

## Environment variables

### Backend

- `APP_ENV`
- `APP_NAME`
- `API_PREFIX`
- `CORS_ORIGINS`
- `DATABASE_URL`
- `REDIS_URL`
- `AUTO_CREATE_TABLES`
- `DEFAULT_LLM_PROVIDER`
- `OPENAI_API_KEY`
- `OPENAI_MODEL_CHAT`
- `OPENAI_MODEL_REASONING`
- `OPENAI_MODEL_EMBEDDINGS`
- `OPENAI_BASE_URL`
- `ZHIPU_API_KEY`
- `ZHIPU_MODEL_CHAT`
- `ZHIPU_MODEL_REASONING`
- `ZHIPU_BASE_URL`
- `R2_BUCKET_ARTIFACTS`
- `R2_BUCKET_ASSETS`
- `R2_PUBLIC_BASE_URL`
- `POSTER_TEMPLATES_DIR`
- `POSTER_STORAGE_DIR`
- `BRAND_ASSETS_DIR`
- `MAX_PPT_SLIDES`
- `JOB_RETRY_MAX_ATTEMPTS`
- `RESEARCH_CACHE_TTL_SECONDS`
- `RESEARCH_MAX_QUERIES`
- `RESEARCH_MAX_RESULTS_PER_QUERY`
- `RESEARCH_SEARCH_TIMEOUT_SECONDS`
- `RESEARCH_FETCH_TIMEOUT_SECONDS`
- `VIDEO_STORAGE_DIR`
- `VIDEO_FRAMES_DIR`
- `VIDEO_FFMPEG_PATH`
- `ELEVENLABS_API_KEY`
- `ELEVENLABS_VOICE_ID_DEFAULT`
- `ELEVENLABS_API_BASE`

### Cloudflare R2 compatibility

The backend settings accept both the compact bucket-style fields and the Cloudflare-style fields you were already using:

- `R2_ACCOUNT_ID`
- `R2_ACCESS_KEY_ID`
- `R2_SECRET_ACCESS_KEY`
- `R2_API_TOKEN_VALUE`
- `R2_API_DEFAULT_VALUE`
- `R2_BUCKET`
- `R2_ENDPOINT`
- `R2_BUCKET_ARTIFACTS`
- `R2_BUCKET_ASSETS`
- `R2_PUBLIC_BASE_URL`

Current behavior:

- the renderers write deterministic files to local storage paths during development
- the worker uploads poster, PPT, and video bundles to R2 when `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, and `R2_ENDPOINT` are set
- the artifact records store R2 object keys, not local file paths
- `R2_PUBLIC_BASE_URL` is used to build public URLs when your bucket or custom domain is public
- `R2_API_TOKEN_VALUE` and `R2_API_DEFAULT_VALUE` are kept for compatibility, but the upload path itself uses the S3-compatible R2 access key, secret, and endpoint

Recommended production-style values:

- `R2_ENDPOINT=https://<account-id>.r2.cloudflarestorage.com`
- `R2_BUCKET_ARTIFACTS=malisha-group-ai-agent`
- `R2_BUCKET_ASSETS=malisha-group-ai-agent-assets`
- `R2_PUBLIC_BASE_URL=https://pub-xxxx.r2.dev` or your custom domain

### Frontend

- `NEXT_PUBLIC_API_BASE_URL`

## Key workflows

### Conversation flow

- User opens or creates a thread
- Message is stored in PostgreSQL
- Memory service extracts preferences and updates summary state
- Context assembler builds the prompt window
- Provider service calls OpenAI or Zhipu through a unified interface
- Assistant response is persisted and returned to the UI

### Poster and infographic flow

- Structured poster JSON is generated
- Deterministic Pillow renderer applies brand template rules
- Uploaded logo and QR assets are inserted during image composition
- PNG and thumbnail are written to storage
- Artifact version is recorded

### Presentation flow

- Structured PPT JSON is generated
- python-pptx renders a branded deck up to 12 slides
- PPTX output is stored and versioned

### Admin brand discovery flow

- Open `/admin`
- Select a company from the brand dropdown
- Upload the company logo and QR code manually
- Enter the company website
- Click `Research website`
- The backend scrapes and summarizes the website, then autofills brand colors, phone, address, social links, and voice tone
- Save the brand record so the discovered data persists in PostgreSQL

### Research flow

- Search queries are generated
- Pages are fetched and cleaned with Scrapling
- Sources and summaries are cached
- Structured research JSON is returned for article and speech generation

### Video flow

- Storyboard JSON is assembled
- Voice script is reused or modified in thread
- Uploaded company logo and footer assets are composited into the frame set
- ElevenLabs audio is generated when configured
- ffmpeg combines scenes, subtitles, and logo outro into MP4

## API and worker commands

- API: `malisha-api`
- Worker: `malisha-worker`

## Notes

- The backend is intentionally conversation-first, not a single-shot generator.
- Artifacts are versioned; revisions create new versions instead of overwriting history.
- Memory is layered: recent messages, rolling summary, structured preferences, artifact context, and brand knowledge.
- If you change brand or artifact instructions in a thread, those updates are carried forward through the memory pipeline.


##
Start the API
cd apps/api
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .
malisha-api

Start the worker in a second terminal
cd apps/api
.venv\Scripts\Activate.ps1
malisha-worker

Start the web app
pnpm install
pnpm dev:web