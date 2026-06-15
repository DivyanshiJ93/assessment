# Project Overview — For Recruiters & Hiring Managers

## What This Project Is

**Scheme Finder** is a production data engineering system I built that scrapes, processes, and serves structured data for 3,500+ Indian government welfare schemes. It makes government benefits discoverable by transforming unstructured web content into a queryable API with intelligent ranking.

## The Problem

India's government runs thousands of welfare schemes across central and state levels — scholarships, pensions, subsidies, skill programs, housing grants, and more. But:

- Scheme information is spread across dozens of government portals with no unified access
- Eligibility criteria are written in dense bureaucratic text, not structured data
- There is **no machine-readable dataset** mapping schemes to demographic filters (age, income, caste, gender, occupation)
- Citizens — especially in rural areas — miss benefits they qualify for simply because they can't find them

Manual data entry for 3,500 schemes, each with 25+ eligibility fields, would take months and require continuous updates. This project automates the entire pipeline.

## Business Impact

- **3,500+ schemes** made searchable and filterable across all 36 states and union territories
- **25+ structured eligibility fields** extracted per scheme — enabling precise citizen-scheme matching
- **Complete eligibility decision trees** captured — every possible path through the government's eligibility check forms
- **Production API** serving the data with sub-second response times, pagination, bulk loading, and LLM-powered ranking

## What I Built — Technical Breakdown

### 1. Web Scraping Engine (Node.js + Puppeteer)

Built a headless browser automation system that navigates government eligibility check forms — not just reading HTML, but interacting with dynamic JavaScript-rendered forms:

- **Decision tree walker** that recursively explores every question and every answer option, building complete eligibility trees
- **Form type detection** — automatically distinguishes between sequential (decision-tree) and parallel (linear) eligibility forms
- **Loop detection and depth limiting** — prevents infinite recursion in circular form flows
- **Modal result capture** — detects and reads eligibility outcomes from JavaScript popup dialogs
- **N-way sharding** — splits work across multiple machines for parallel scraping

This isn't a simple HTML scraper — it's a stateful browser automation engine that plays through government forms the way a human would, but exhaustively explores every path.

### 2. LLM Enrichment Pipeline (Python + LangChain)

Raw scraped data contains unstructured text fields. I built a batch processing pipeline that uses large language models to extract structured eligibility data:

- **400+ line system prompt** with detailed extraction rules covering age ranges, income thresholds, caste categories, occupation taxonomies, and 20+ other fields
- **Batch processing** with configurable chunk sizes for efficient API usage
- **Rate-limit handling** with exponential backoff and server-hint parsing
- **Checkpoint/resume architecture** — writes progress after every batch, safe to interrupt and restart
- **Evidence-based validation** — post-LLM sanitization cross-references extracted values against source text
- **Parallel execution** across state files using Python's ProcessPoolExecutor

### 3. Production REST API (FastAPI + MongoDB)

A full production API serving the enriched data:

- **Async MongoDB** access via Motor driver with lazy connection pooling
- **State-wise data model** — one collection per state for query isolation
- **Pagination, bulk loading, filtering, and statistics** endpoints
- **Dynamic scoring** — rule-based temporal relevance without LLM calls (parses "Active Jan-March" into scores)
- **LLM-powered reranking** — takes scheme remarks and produces adjustment scores for personalized ordering
- **Smart ranking** — 5-dimension weighted scoring (benefit size, recency, complexity, popularity, relevancy)
- **Production middleware** — request IDs, structured logging, CORS, health checks

### 4. Scoring & Ranking System

Three complementary ranking approaches:

| Approach | Speed | Use Case |
|---|---|---|
| Rule-based dynamic scoring | Instant | Temporal relevance (active months, deadlines) |
| LLM reranking | ~2-5s | Personalized adjustment based on remarks |
| Smart 5-dimension ranking | ~3-8s | Full multi-factor scoring against user profile |

## Technical Complexity

This project demonstrates:

- **Browser automation at scale** — not just HTTP requests, but stateful form interaction with dynamic content
- **LLM integration in production pipelines** — prompt engineering, output validation, retry logic, checkpoint/resume
- **Data pipeline architecture** — multi-stage processing with parallelism, fault tolerance, and incremental progress
- **API design** — async Python, proper error handling, middleware patterns, health probes
- **System design thinking** — sharding strategy, evidence-based validation, scoring system design

## Relevance to AI, Data Engineering, Automation, and Systems Roles

| Skill Area | Demonstrated By |
|---|---|
| **Data Engineering** | End-to-end pipeline: scrape → enrich → store → serve |
| **AI/LLM Integration** | Production prompt engineering, output validation, multi-provider support |
| **Web Automation** | Puppeteer-based stateful form interaction, not just static scraping |
| **API Development** | FastAPI with async DB, middleware, scoring services |
| **Systems Thinking** | Sharding, checkpointing, retry logic, fault tolerance |
| **Scale** | 3,500+ entities across 36 states, batch processing with parallelism |

## Timeline

| Period | Milestone |
|---|---|
| Jun 2025 | Initial scraper prototype — scheme name extraction |
| Jun-Jul 2025 | Google Sheets integration, Algolia upload for search |
| Apr 2026 | Eligibility decision tree scraper — recursive form walker |
| Apr 2026 | Multi-state batch scraping with sharding |
| Apr-May 2026 | LLM enrichment pipeline — structured field extraction |
| May 2026 | Production API with MongoDB backend |
| Jun 2026 | Dynamic scoring, smart ranking, and reranking services |

## Running the Project

See the [README.md](README.md) for installation and usage instructions.
