# Development Timeline

## Phase 1: Foundation (June 2025)

- Built the initial MyScheme scraper prototype
- Implemented Puppeteer-based navigation for scheme card extraction
- Created the decision tree viewer for visualizing eligibility flows
- Added Google Sheets integration for data dump and review
- Implemented duplicate prevention across states
- Set up Algolia search index upload pipeline

## Phase 2: Multi-State Scraping (June - July 2025)

- Extended scraper to support all Indian states and union territories
- Added pagination handling for states with 100+ schemes
- Implemented stability checks for dynamically rendered scheme content
- Built the West Bengal scraper as a template for state-specific handling
- Added scripts for finding and rescraping duplicate scheme pages

## Phase 3: Eligibility Engine (April 2026)

- Designed and built the decision tree scraper engine
- Implemented recursive form walking with loop detection (max depth: 30)
- Added support for both decision-tree and linear form types
- Built the modal result capture system for eligibility outcomes
- Implemented the sharded batch runner for parallel scraping (N-way split)
- Added robust error handling and per-slug logging

## Phase 4: Data Enrichment Pipeline (April - May 2026)

- Designed the 400+ line LLM extraction prompt covering 25+ fields
- Built the batch processing pipeline with checkpoint/resume
- Implemented rate-limit handling with exponential backoff
- Added evidence-based validation and field sanitization
- Created the parallel state processing system using ProcessPoolExecutor
- Processed all 36 states through the enrichment pipeline

## Phase 5: Production API & Scoring (May - June 2026)

- Built the FastAPI REST API with async MongoDB backend
- Implemented state-wise data model with dedicated collections
- Added pagination, bulk loading, filtering, and statistics endpoints
- Designed the dynamic scoring engine (rule-based temporal scoring)
- Built the LLM-powered reranking service
- Implemented the 5-dimension smart ranking system
- Added health checks, request middleware, and CORS configuration
- Set up Docker-ready deployment with docker-compose
