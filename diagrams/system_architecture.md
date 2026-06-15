# System Architecture Diagrams

## End-to-End Pipeline

```mermaid
flowchart LR
    subgraph Collection["Data Collection"]
        A[MyScheme.gov.in] --> B[Puppeteer Scraper]
        B --> C[Slug Discovery]
        B --> D[Eligibility Trees]
    end

    subgraph Enrichment["LLM Enrichment"]
        C --> E[Raw State JSONs]
        E --> F[Batch LLM Pipeline]
        F --> G[Structured Data<br/>25+ fields/scheme]
    end

    subgraph Storage["Storage"]
        G --> H[(MongoDB Atlas)]
        D --> I[(Eligibility DB)]
    end

    subgraph API["API Layer"]
        H --> J[FastAPI]
        I --> J
        J --> K[REST Endpoints]
        J --> L[Scoring Engine]
        J --> M[LLM Reranker]
    end
```

## Scraping Engine - Decision Tree Walker

```mermaid
stateDiagram-v2
    [*] --> NavigateToForm
    NavigateToForm --> DetectFormType

    DetectFormType --> DecisionTree: Sequential questions
    DetectFormType --> LinearForm: All questions visible
    DetectFormType --> NoForm: No form detected

    DecisionTree --> ExtractCurrentStep
    ExtractCurrentStep --> CheckTerminal

    CheckTerminal --> CaptureResult: Terminal/no options
    CheckTerminal --> LoopDetected: Question seen before
    CheckTerminal --> IterateOptions: Has options

    IterateOptions --> ClickOption
    ClickOption --> WaitForChange
    WaitForChange --> ExtractCurrentStep: Recurse deeper

    LoopDetected --> SubmitForm
    CaptureResult --> SubmitForm
    SubmitForm --> ReadModal
    ReadModal --> SaveResult

    LinearForm --> ExtractAllGroups
    ExtractAllGroups --> GenerateCombinations
    GenerateCombinations --> TestEachCombo
    TestEachCombo --> SaveResult

    NoForm --> SaveResult
    SaveResult --> [*]
```

## LLM Enrichment Pipeline

```mermaid
flowchart TD
    A[Raw State JSON Files] --> B{Collect & Validate}
    B --> C[Create Worker Pool<br/>ProcessPoolExecutor]

    C --> D1[Worker 1: State A]
    C --> D2[Worker 2: State B]
    C --> D3[Worker N: State N]

    D1 --> E[Chunk into Batches<br/>20 schemes/batch]
    E --> F[Build LLM Prompt<br/>System + User]
    F --> G{LLM API Call}

    G -->|Success| H[Parse JSON Response]
    G -->|Rate Limited| I[Exponential Backoff]
    I --> G
    G -->|Quota Exhausted| J[Stop Early]

    H --> K[Validate & Sanitize]
    K --> L[Write Checkpoint]
    L --> M{More Batches?}
    M -->|Yes| E
    M -->|No| N[Write Final Output]
```

## Scoring System

```mermaid
flowchart LR
    subgraph Dynamic["Rule-Based Scoring"]
        A[Scheme Remarks] --> B[Parse Active Months]
        A --> C[Parse Deadline]
        A --> D[Parse Selection Rate]
        B & C & D --> E[Temporal Score<br/>0-100]
    end

    subgraph Smart["LLM Smart Ranking"]
        F[User Profile] --> G[LLM Scoring]
        G --> H[Benefit Size × 0.35]
        G --> I[Recency × 0.25]
        G --> J[Complexity × 0.20]
        G --> K[Popularity × 0.15]
        G --> L[Relevancy × 0.05]
        H & I & J & K & L --> M[Final Score]
    end

    subgraph Rerank["LLM Reranking"]
        N[Scheme + Remarks] --> O[LLM Analysis]
        O --> P[Adjustment Score<br/>-1.0 to +1.0]
    end
```

## API Request Flow

```mermaid
sequenceDiagram
    participant C as Client
    participant M as Middleware
    participant R as Router
    participant DB as MongoDB
    participant LLM as LLM Service

    C->>M: GET /api/v1/states/jharkhand/schemes
    M->>M: Generate Request ID
    M->>M: Log Request
    M->>R: Route to handler
    R->>DB: get_schemes_by_state("jharkhand")
    DB-->>R: [scheme documents]
    R->>R: Paginate + serialize
    R-->>C: ListResponse(data, total, page)

    C->>M: POST /api/v1/rerank
    M->>R: Route to rerank handler
    R->>LLM: Analyze schemes + remarks
    LLM-->>R: Adjustment scores
    R-->>C: ReRankingResponse
```
