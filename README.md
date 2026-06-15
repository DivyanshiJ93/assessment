# Scheme Finder — Jaagruk Bharat

**An end-to-end data pipeline and API platform that scrapes, enriches, and serves 3,500+ Indian government schemes across all 36 states and union territories, enabling citizens to discover welfare benefits they are eligible for.**

---

## Problem Statement

India runs thousands of central and state government welfare schemes, but most citizens never discover the ones they qualify for. Scheme information is scattered across dozens of portals, written in bureaucratic language, and lacks structured eligibility data. There is no unified, machine-readable dataset that maps schemes to demographic eligibility criteria.

**Scheme Finder solves this by building the dataset from scratch** — scraping raw scheme pages, using LLMs to extract structured eligibility fields, and exposing the enriched data through a production API with intelligent ranking.

## Why This Project Exists

- **3,500+ schemes** across central and state governments, each with unique eligibility rules
- No existing structured dataset maps schemes to demographic filters (age, caste, income, gender, occupation)
- Citizens miss benefits worth lakhs because they don't know what exists
- Manual data entry for 3,500 schemes across 30+ fields each is infeasible — LLM-powered extraction was the only scalable path

## Key Features

| Feature | Description |
|---|---|
| **Multi-stage web scraper** | Puppeteer-based engine that navigates eligibility check forms as decision trees, extracting every possible path |
| **LLM enrichment pipeline** | Batch-processes raw scheme JSON through Gemini/GPT with a 400-line extraction prompt, outputting 25+ structured fields per scheme |
| **Decision tree builder** | Recursively walks eligibility questionnaires, building complete decision trees with loop detection and modal result capture |
| **Dynamic scoring engine** | Rule-based temporal scoring (active months, deadlines, selection rates) without LLM calls — deterministic and fast |
| **Smart ranking service** | LLM-powered 5-dimension scoring (benefit size, recency, complexity, popularity, relevancy) with weighted final scores |
| **Production REST API** | FastAPI backend with async MongoDB, pagination, bulk endpoints, state stats, eligibility lookup, and reranking |
| **Sharded batch processing** | Scraper supports N-way sharding for parallel execution across machines |

## Scale

- **3,500+** government schemes scraped and processed
- **36** states and union territories covered
- **25+** structured eligibility fields extracted per scheme
- **All 50+** eligibility decision tree paths mapped per scheme (where available)
- **Batch LLM processing** with rate-limit retry, exponential backoff, and checkpoint/resume

## High-Level Architecture

```
  MyScheme.gov.in                Raw Scheme JSONs              Enriched Data
  ┌──────────────┐              ┌───────────────┐             ┌──────────────┐
  │  Web Portal  │──Puppeteer──▶│  Per-State     │──LLM──────▶│  Structured  │
  │  (3500+      │  Scraper     │  JSON Files    │  Pipeline   │  MongoDB     │
  │   schemes)   │              │  + Decision    │             │  Collections │
  └──────────────┘              │    Trees       │             └──────┬───────┘
                                └───────────────┘                    │
                                                               FastAPI REST API
                                                               ┌──────┴───────┐
                                                               │ /schemes     │
                                                               │ /eligibility │
                                                               │ /rerank      │
                                                               │ /stats       │
                                                               └──────────────┘
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for the full system design and data flow diagrams.

## Tech Stack

| Layer | Technology |
|---|---|
| **Scraping** | Node.js, Puppeteer (headless Chrome automation) |
| **LLM Extraction** | LangChain, Google Gemini / OpenAI GPT, custom prompt engineering |
| **Data Pipeline** | Python, parallel batch processing with ProcessPoolExecutor |
| **API** | FastAPI, Pydantic, async Python |
| **Database** | MongoDB Atlas (async via Motor) |
| **Search Upload** | Algolia (for frontend instant search) |
| **Scoring** | Rule-based temporal scoring + LLM-powered multi-dimension ranking |

## Repository Structure

```
jaagruk-bharat-showcase/
├── README.md                          # This file
├── ARCHITECTURE.md                    # System design & data flow
├── PROJECT_OVERVIEW.md                # Recruiter-facing summary
├── LICENSE
├── .gitignore
│
├── scraper/                           # Web scraping engine (Node.js)
│   ├── eligibility_engine/            # Core decision-tree scraper
│   │   ├── scraper_engine.js          # Puppeteer-based form walker
│   │   ├── scraper_batch.js           # Sharded batch runner
│   │   └── package.json
│   ├── scheme_name_scraper/           # Scheme name + slug collector
│   │   └── all_states_scraper.js
│   └── algolia_upload/                # Search index uploader
│       └── index.js
│
├── scheme_data_preparation/           # Data pipeline (Python)
│   ├── api/                           # Production REST API
│   │   ├── main.py                    # FastAPI app factory
│   │   ├── routes.py                  # API endpoints
│   │   ├── db.py                      # MongoDB data access layer
│   │   ├── models.py                  # Pydantic schemas
│   │   ├── config.py                  # Environment-based config
│   │   ├── reranking_service.py       # LLM-powered reranking
│   │   ├── smart_ranking_service.py   # 5-dimension scoring
│   │   ├── dynamic_scoring.py         # Rule-based temporal scoring
│   │   ├── .env.example
│   │   └── requirements.txt
│   ├── src/scheme_enricher/           # LLM enrichment package
│   │   ├── pipeline.py                # CSV processing with checkpointing
│   │   ├── llm_client.py              # Provider-agnostic LLM client
│   │   ├── llm_providers.py           # Gemini/OpenAI/Groq adapters
│   │   ├── prompts.py                 # Extraction prompt
│   │   └── models.py                  # Config models
│   ├── scripts/                       # Batch processing scripts
│   │   └── process_raw_state_jsons_with_llm.py
│   ├── prompts/                       # LLM prompt definitions
│   │   └── p2.py                      # 400-line eligibility extraction prompt
│   └── configs/
│       └── default.env.example
│
├── sample_data/                       # Sanitized sample data
│   └── sample_scheme.json
│
├── diagrams/                          # Architecture diagrams (Mermaid)
│   └── system_architecture.md
│
└── docs/                              # Additional documentation
    └── DEVELOPMENT_TIMELINE.md
```

## Installation

### Scraper (Node.js)

```bash
cd scraper/eligibility_engine
npm install

# Run single scheme scrape
node scraper_engine.js

# Run batch scrape (3 shards, shard 0)
node scraper_batch.js 3 0
```

### Data Pipeline & API (Python)

```bash
cd scheme_data_preparation

# Create virtual environment
python -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -r api/requirements.txt

# Configure environment
cp api/.env.example api/.env
# Edit api/.env with your MongoDB URI and LLM API key

# Run the API server
cd api && uvicorn main:app --reload
```

### LLM Enrichment Pipeline

```bash
# Process raw state JSONs through LLM extraction
python scripts/process_raw_state_jsons_with_llm.py \
  --input-dir data/raw/ \
  --output-dir data/processed/ \
  --provider gemini \
  --batch-size 20 \
  --workers 5
```

## Usage

### API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/v1/states` | List all states |
| `GET` | `/api/v1/states/{state}/schemes` | Paginated schemes for a state |
| `GET` | `/api/v1/states/{state}/schemes/{slug}` | Single scheme detail |
| `GET` | `/api/v1/states/{state}/stats` | Scheme statistics |
| `GET` | `/api/v1/check-eligibility/groups` | Eligibility check groups |
| `GET` | `/api/v1/check-eligibility/{group}/{slug}` | Decision tree for a scheme |
| `GET` | `/api/v1/bulk/states/{state}` | Bulk load (up to 5000) |
| `POST` | `/api/v1/rerank` | LLM-powered scheme reranking |

### Example: Fetch Jharkhand Schemes

```bash
curl http://localhost:8000/api/v1/states/jharkhand/schemes?page=1&page_size=10
```

### Example: Rerank Schemes

```bash
curl -X POST http://localhost:8000/api/v1/rerank \
  -H "Content-Type: application/json" \
  -d '{
    "schemes": [
      {"scheme_name": "PM Kisan Samman Nidhi", "remarks": "Active Jan-March, high approval probability"},
      {"scheme_name": "Mukhyamantri Sukanya Yojana", "remarks": "Deadline in July"}
    ]
  }'
```

## Screenshots

> Screenshots of the running API, Swagger docs, and sample data outputs can be added here.

## Future Improvements

- **Real-time scheme updates** — scheduled scrapers to detect new/modified schemes
- **Multi-language support** — Hindi and regional language extraction
- **Eligibility calculator API** — accept user profile, return matching schemes with scores
- **Frontend dashboard** — citizen-facing search and filter interface
- **Vector search** — semantic similarity matching for natural-language queries
- **Webhook notifications** — alert users when new matching schemes are published

## Author

**Divyanshi Jain**
Built as a production data engineering and AI system for making government welfare schemes discoverable and accessible to every Indian citizen.
