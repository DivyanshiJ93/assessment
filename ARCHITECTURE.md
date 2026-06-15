# Architecture

## System Overview

Scheme Finder is a multi-stage data pipeline that transforms unstructured government scheme web pages into a structured, queryable dataset served through a production REST API. The system has four major layers:

1. **Scraping Layer** — Automated web scraping of scheme portals
2. **Enrichment Layer** — LLM-powered structured data extraction
3. **Storage Layer** — MongoDB with state-wise collections
4. **API Layer** — FastAPI REST backend with scoring and ranking

---

## System Architecture Diagram

```mermaid
graph TB
    subgraph "Data Collection"
        A[MyScheme.gov.in] -->|Puppeteer| B[Scheme Name Scraper]
        A -->|Puppeteer + Form Walking| C[Eligibility Engine]
        B --> D[State-wise Slug Lists]
        C --> E[Decision Trees JSON]
    end

    subgraph "Data Enrichment"
        D --> F[Raw State JSONs]
        F -->|Batch LLM Processing| G[Scheme Enricher Pipeline]
        G -->|Gemini / GPT| H[Structured Eligibility Data]
        H --> I[25+ Fields per Scheme]
    end

    subgraph "Storage"
        I --> J[(MongoDB Atlas)]
        E --> K[(Check Eligibility DB)]
        J --- L[State-wise Collections]
        K --- M[Decision Tree Collections]
    end

    subgraph "API Layer"
        J --> N[FastAPI Application]
        K --> N
        N --> O[REST Endpoints]
        N --> P[Dynamic Scoring]
        N --> Q[LLM Reranking]
        N --> R[Smart Ranking]
    end
```

---

## Data Flow

### Phase 1: Scheme Discovery

```mermaid
sequenceDiagram
    participant S as Scraper
    participant W as MyScheme Portal
    participant FS as File System

    S->>W: Navigate to state schemes page
    W-->>S: HTML with scheme cards
    S->>S: Extract scheme names + slugs
    S->>W: Paginate through all pages
    S->>FS: Write state JSON (slug list)
    Note over S: Covers all 36 states/UTs
```

The scheme name scraper uses Puppeteer to navigate the MyScheme portal state by state. For each state, it extracts all scheme names and their URL slugs, producing a per-state JSON file. Duplicate detection runs across states to identify central schemes listed under multiple states.

### Phase 2: Eligibility Decision Tree Extraction

```mermaid
sequenceDiagram
    participant B as Batch Runner
    participant E as Scraper Engine
    participant W as Eligibility Portal
    participant FS as File System

    B->>B: Load slug list from CSV
    B->>B: Shard slugs (N-way split)

    loop For each slug in shard
        B->>E: scrapeSlug(page, slug)
        E->>W: Navigate to eligibility form
        E->>E: Detect form type (linear vs decision-tree)

        alt Decision Tree Form
            E->>E: buildDecisionTree(recursive)
            loop For each question
                E->>W: Click option
                E->>W: Wait for step change
                E->>E: Recurse into child paths
            end
            E->>W: Submit + capture modal result
        else Linear Form
            E->>E: Extract all question groups
            E->>E: Generate all combinations
            loop For each combination
                E->>W: Reset form
                E->>W: Apply all answers
                E->>W: Submit + capture result
            end
        end

        E-->>B: Scheme payload (tree + metadata)
        B->>FS: Write slug.json
    end
```

The scraper engine is the most technically complex component. It:

- **Navigates eligibility check forms** using Puppeteer in a headless browser
- **Detects form type** — decision-tree (sequential questions) vs linear (all questions visible)
- **Builds complete decision trees** by recursively exploring every option at every question
- **Handles loop detection** — prevents infinite recursion when questions repeat
- **Captures eligibility results** from modal dialogs after form submission
- **Supports N-way sharding** for parallel execution across multiple machines

### Phase 3: LLM Enrichment Pipeline

```mermaid
sequenceDiagram
    participant R as Runner Script
    participant P as Pipeline
    participant L as LLM Client
    participant G as Gemini/GPT API
    participant FS as File System

    R->>R: Collect state JSON files
    R->>R: Create parallel worker pool

    par For each state (parallel)
        R->>P: process_state_job(state)
        P->>P: Load raw scheme JSONs
        P->>P: Chunk into batches of 20

        loop For each batch
            P->>L: invoke(system_prompt + schemes)
            L->>G: API call with retry logic
            G-->>L: Structured JSON response
            L-->>P: Parsed eligibility fields
            P->>P: Validate + sanitize output
            P->>FS: Write checkpoint
        end

        P->>FS: Write final state output
    end
```

The enrichment pipeline:

- **Processes raw scheme JSONs** through a 400+ line system prompt that defines extraction rules for 25+ fields
- **Batch processing** — groups schemes into batches of 20 for efficient LLM calls
- **Rate-limit handling** — exponential backoff with server-suggested retry delays
- **Checkpoint/resume** — writes progress after every batch, can resume interrupted runs
- **Evidence-based validation** — cross-references LLM outputs against source text
- **Parallel execution** — ProcessPoolExecutor processes multiple state files concurrently

### Phase 4: API Serving

```mermaid
graph LR
    subgraph "FastAPI Application"
        A[Request] --> B[CORS Middleware]
        B --> C[Request Context Middleware]
        C --> D{Route}

        D --> E[GET /states]
        D --> F[GET /schemes]
        D --> G[GET /scheme/:slug]
        D --> H[GET /stats]
        D --> I[GET /eligibility/:slug]
        D --> J[POST /rerank]

        J --> K[Dynamic Scoring]
        J --> L[LLM Reranking]
        J --> M[Smart Ranking]
    end

    subgraph "MongoDB"
        E --> N[(State Collections)]
        F --> N
        G --> N
        H --> N
        I --> O[(Eligibility DB)]
    end
```

---

## Scraping Pipeline Details

### Decision Tree Builder Algorithm

The core scraping algorithm recursively walks eligibility forms:

1. **Navigate** to the eligibility check URL for a scheme
2. **Detect form context** — find the active form frame (may be in an iframe)
3. **Extract current step** — get the active question, options, and terminal indicators
4. **For each option:**
   - Record the choice
   - Click the option in the browser
   - Wait for the form to advance
   - **Recurse** into the next step
   - Reset the form to try the next option
5. **Terminal detection** — recognize eligibility results from modal dialogs, alerts, or result text
6. **Loop detection** — track seen question keys to prevent infinite recursion (max depth: 30)

### Sharding Strategy

For parallel scraping across machines:

```
Total slugs: [slug_0, slug_1, slug_2, ..., slug_N]

Shard 0 (of 3): slug_0, slug_3, slug_6, ...
Shard 1 (of 3): slug_1, slug_4, slug_7, ...
Shard 2 (of 3): slug_2, slug_5, slug_8, ...
```

Run with: `node scraper_batch.js <shard_count> <shard_index>`

---

## Data Cleaning Pipeline

### LLM Extraction Fields

Each scheme is enriched with these structured fields:

| Field | Type | Description |
|---|---|---|
| `slug` | string | Unique scheme identifier |
| `scheme_name` | string | Official scheme name |
| `age_general`, `age_sc`, `age_st`, `age_obc`, `age_ews`, `age_bpl` | string | Age ranges by category |
| `age_female`, `age_widowed` | string | Gender-specific age ranges |
| `marriage_status` | string[] | Eligible marriage statuses |
| `eligible_caste` | string[] | Eligible social categories |
| `eligible_BPL` | bool | Below Poverty Line targeting |
| `income_range` | string | Income eligibility threshold |
| `area_type` | string | Rural / Urban / Both |
| `occupation` | object[] | Eligible occupations with specifics |
| `gender` | string[] | Gender eligibility |
| `scheme_type` | string | Individual / Institutional / Both |
| `is_pwd_scheme` | bool | Disability-targeted |
| `is_minority_scheme` | bool | Minority-targeted |
| `youth_only` | bool | Youth-only scheme |
| `llm_confidence_score` | float | Extraction confidence (0-100) |
| `scheme_popularity_score` | float | Real-world adoption (0-100) |
| `relevance_score` | float | Broad user appeal (0-100) |

### Validation & Sanitization

Post-LLM extraction, every field goes through:

1. **Type coercion** — booleans, numbers, and strings normalized
2. **Evidence checking** — values cross-referenced against source text
3. **Consistency enforcement** — e.g., if `female_only=true` and `male_only=true`, both reset to null
4. **Age range validation** — parsed from text with fallback inference rules
5. **Caste-age coupling** — if a caste isn't in `eligible_caste`, its age field becomes "0-0"

---

## Scoring & Ranking

### Dynamic Scoring (Rule-Based)

Deterministic temporal scoring without LLM calls:

- Parses "Active Jan-March" into month ranges
- Detects application deadlines
- Identifies selection rate signals
- Outputs a 0-100 temporal relevance score

### Smart Ranking (LLM-Powered)

5-dimension scoring for user-specific ranking:

```
final_score = benefit_size * 0.35
            + recency * 0.25
            + application_complexity * 0.20
            + popularity * 0.15
            + relevancy * 0.05
```

### Reranking Service

Takes scheme remarks and produces adjustment scores (-1.0 to +1.0) that modify base relevance scores for personalized ordering.

---

## Storage Layer

### MongoDB Schema

- **Database: `jb_schemes`** — One collection per state (e.g., `jharkhand`, `bihar`, `delhi`)
- **Database: `check_eligibility_database`** — Decision tree data per group

Each scheme document contains all 25+ enriched fields plus raw source fields (`eligibilityText`, `briefDescription`, `tags`, etc.).

### Data Volume

| Metric | Value |
|---|---|
| States/UTs | 36 |
| Total schemes | 3,500+ |
| Fields per scheme | 25+ structured + raw |
| Decision trees | Complete paths for eligible schemes |

---

## Automation & Operational Design

- **Batch scraping** with configurable sharding for horizontal scale-out
- **Checkpoint/resume** on the LLM pipeline — safe to kill and restart
- **Rate-limit retry** with exponential backoff and server-hint parsing
- **Structured logging** per batch and per state with detailed run summaries
- **Health checks** (`/health`, `/ready`) for deployment monitoring
- **Docker-ready** with docker-compose configuration
