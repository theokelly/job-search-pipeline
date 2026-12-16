# Job Search Pipeline: Quick Reference

*A conceptual overview for someone new to the project: what it does and how it works. For commands and setup, see `README.md`.*

---

## The concept in one paragraph

This is an agentic pipeline that automates the top of a job-search funnel. It continuously
**discovers** job postings from multiple sources, **filters and scores** them against one
person's profile using large language models (LLMs), and for the best matches **generates tailored application
materials** (a cover letter and a resume-tweak recommendation). A human then reviews the
results in a web UI, tracks which jobs they've applied to, and can trigger scoring or
generation on demand. The design goal is to spend expensive LLM calls only where they add
value: cheap filters weed out obvious non-matches first, and near-duplicate postings are
collapsed so each real opportunity is evaluated once.

---

## The funnel

The pipeline is a cost-descending funnel: each stage is more expensive per job than the
last, so each stage tries to pass as few jobs as possible to the next.
The README shows the same funnel as a text visual; the diagram under
"Rendered flow" below is the detailed version.

Once a stage's result is computed for the canonical job in a cluster, it is **replicated**
onto all the sibling postings for free, so the UI and queries treat each city's posting as
scored, but the LLM only paid once.

### Rendered flow

```mermaid
flowchart TD
    subgraph SRC[Sources]
        LI[LinkedIn search]
        GH[Greenhouse ATS]
        LV[Lever ATS]
        AS[Ashby ATS]
        WD[Workday ATS]
        RT[Recruitee ATS]
        TT[Teamtailor ATS]
        WK[Workable ATS]
        SR[SmartRecruiters ATS]
        FAN[Fanout sweep<br/><i>multi-ATS company sweep</i>]
        EM[Gmail job alerts]
        MAN[Manual entry]
        ING[URL ingest<br/><i>job-agent ingest</i>]
    end

    LI --> F
    GH --> F
    LV --> F
    AS --> F
    WD --> F
    RT --> F
    TT --> F
    WK --> F
    SR --> F
    FAN --> F
    EM --> F
    MAN --> F
    ING --> F

    F["1 · Pre-filter<br/><i>rules · free</i>"]
    CL["2 · Cluster<br/><i>company + title key</i>"]
    PS["3 · Prescreen<br/><i>Haiku · cheap gate</i>"]
    SC["4 · Score<br/><i>Sonnet · assign tier</i>"]
    GEN["5 · Generate<br/><i>evidence map · Sonnet/Opus · on demand</i>"]
    UI["6 · Review &amp; apply<br/><i>Streamlit · operator console</i>"]

    F -->|kept| CL
    F -.->|dropped: dealbreaker /<br/>role / geography| X1((discarded))
    CL -->|one canonical<br/>per cluster| PS
    PS -->|approved| SC
    PS -.->|rejected| X2((skipped))
    SC -->|Strong Fit| GEN
    SC -.->|Worth Reviewing /<br/>Long Shot / Skip| DB[(SQLite DB)]
    GEN -->|evidence map + ID edits + letter<br/>+ answers + grounding gate| UI

    CL -. "results replicate<br/>to sibling postings" .-> SIB[/sibling jobs/]

    F --> DB
    SC --> DB
    GEN --> DB
    UI <--> DB
    HK["Housekeeping<br/><i>sweep · prune-closed</i>"]
    HK -.->|mark expired / closed| DB
    UI -.->|on-demand override:<br/>score / generate now| SC

    classDef free fill:#e8f5e9,stroke:#2e7d32,color:#1b5e20;
    classDef cheap fill:#fff8e1,stroke:#f9a825,color:#7f6000;
    classDef mid fill:#fff3e0,stroke:#ef6c00,color:#7f3e00;
    classDef expensive fill:#fce4ec,stroke:#c2185b,color:#7a0c37;
    classDef human fill:#e3f2fd,stroke:#1565c0,color:#0d3c78;
    classDef store fill:#f3e5f5,stroke:#6a1b9a,color:#3e0764;

    class F,CL free;
    class PS cheap;
    class SC mid;
    class GEN expensive;
    class UI human;
    class DB store;
```

*Solid arrows are the happy path; dashed arrows are exits, configuration, and human control loops.
Node colours track cost, from free (green) → Haiku (yellow) → Sonnet (orange) → Opus (pink).*

---

## System architecture

The funnel above is the *processing* view, what happens to one posting. This is the
*system* view: two peer entry points (the Streamlit console and the CLI) over one
shared Python package, the profile acting as a control plane, and external systems
at the edges. There is no API service between the UI and the pipeline: both entry
points import the same code directly, and Streamlit additionally reads and writes
the database and `outputs/` itself for browsing, tracking, and downloads.

```mermaid
flowchart TD
    OP["Operator<br/><i>reviews · edits · submits</i>"]

    subgraph DRV[Google Drive]
        direction TB
        APP["Application packets<br/><i>tailored resume · cover letter</i>"]
        REF["Living Reference Docs<br/><i>profile · STAR stories · narrative · rubric</i>"]
        APP ~~~ REF
    end

    EMP["Employer ATS"]
    OP -.->|edits| APP
    APP -->|submitted manually| EMP

    subgraph VM["Host machine · Docker dev service"]
        direction TB
        UI["Streamlit operator console<br/><i>Jobs · Add Job · Stats</i>"]
        CLI["job-agent CLI<br/><i>run · discover · sweep · prune-closed · score · generate · ingest<br/>batch-fetch · status · doctor · init-user · drive-auth<br/>sync-profile · tailor-resume · refresh-recs</i>"]
        CRON["cron<br/><i>Mon 07:30 full run · Tue–Fri 07:30 email-only</i>"]
        PIPE["Pipeline package<br/><i>discovery · scoring · generation · tailor<br/>queries · mutations · drive sync</i>"]
        DB[("SQLite DB<br/>jobs · scores · applications")]
        OUT["Application packet<br/><i>drafts in outputs/</i>"]
        CRON -->|scheduled| CLI
    end

    OP --> UI
    OP --> CLI

    UI --> PIPE
    CLI --> PIPE

    SRC["Job sources<br/><i>LinkedIn · ATS boards · Gmail</i>"]
    ANT["Anthropic API<br/><i>Haiku · Sonnet · Opus</i>"]
    SRC --> PIPE
    ANT --> PIPE
    REF -.->|configures| PIPE

    PIPE --> DB
    PIPE --> OUT
    DB -.->|materials_path| OUT
    UI <-->|browse · edit · track| DB
    OUT -->|final documents| APP

    classDef mid fill:#fff3e0,stroke:#ef6c00,color:#7f3e00;
    classDef human fill:#e3f2fd,stroke:#1565c0,color:#0d3c78;
    classDef store fill:#f3e5f5,stroke:#6a1b9a,color:#3e0764;

    class PIPE mid;
    class OP,UI human;
    class DB,OUT,APP store;
```

### Component view

The system picture treats the package as one box. Inside it, the split that
matters: the CLI drives everything through the stage entry points, while the
UI also reads through `queries.py`, writes through `mutations.py`, and calls
the builder modules directly.

```mermaid
flowchart TD
    subgraph ENTRY[Entry points]
        CLI["job-agent CLI<br/><i>cli.py · Typer</i>"]
        UI["Streamlit UI<br/><i>app/streamlit_app.py</i>"]
    end

    subgraph PKG[Shared package — src/job_agent]
        PIPE["pipeline.py<br/><i>stage re-exports</i>"]
        STAGES["stages/<br/><i>discover · ingest · score · generate<br/>housekeeping · single-job</i>"]
        DISC["discovery/<br/><i>one module per source + fetch</i>"]
        SCORING["scoring/<br/><i>prescreen · score prompts</i>"]
        GEN["generation/<br/><i>cover letter · resume rec · answers<br/>claim check · truthfulness</i>"]
        QUERIES["queries.py<br/><i>UI read models</i>"]
        MUT["mutations.py<br/><i>UI write actions</i>"]
        BUILD["Builders<br/><i>tailor.py + layout_check.py<br/>cover_letter_doc.py</i>"]
        DBM["db.py<br/><i>SQLModel schema</i>"]
        OUT["output.py<br/><i>application packet writer</i>"]
        CFG["config.py + profile/<br/><i>control plane</i>"]
        DRV["drive_sync.py<br/><i>Drive services · profile sync</i>"]
        BATCH["batches.py<br/><i>Anthropic Batches API</i>"]
    end

    CLI --> PIPE
    UI -->|single-job actions| PIPE
    UI --> QUERIES
    UI --> MUT
    UI --> BUILD

    PIPE --> STAGES
    STAGES --> DISC
    STAGES --> SCORING
    STAGES --> GEN
    STAGES --> DBM
    STAGES --> OUT
    SCORING --> BATCH
    QUERIES --> DBM
    MUT --> DBM
    BUILD --> DRV
    CFG -.->|configures| STAGES
    STAGES -.->|profile freshness| DRV
```

---

## Key ideas that make it work

**Clustering (dedupe by opportunity, not by posting).** The same role is often posted across
4–6 cities with distinct IDs. A `cluster_key` derived from *company + title* (deliberately
ignoring location) groups them. The pipeline picks one "canonical" posting per cluster,
preferring the best-located variant, scores/generates for it once, and copies the outcome to
its siblings. This is the single biggest cost saver.

**Cheapest-model-first gating.** Rules → Haiku → Sonnet → Opus. Each layer removes work from
the more expensive layer above it. Opus (materials generation) only ever sees a small,
pre-vetted slice of the original pool.

**Evidence before drafting.** On-demand generation is not truncated: the full cleaned job description and career sources produce a supported/partial/gap map with exact quotes and withheld claims. Score notes are unverified hypotheses. Resume edits are optional, ID-based, and grounded per edit; cover claims are checked and revised once. Failed grounding blocks tailoring without an explicit override.

**Batch API by default.** Prescreening and scoring submit their LLM calls through Anthropic's
Batches API, which is ~50% cheaper than synchronous calls (at the cost of latency, results
may take minutes). Synchronous fallback exists for the UI's on-demand "score/generate now"
buttons and when a batch errors or times out.

**Profile-driven.** One person's preferences live in `profile/`, a YAML of target companies,
dealbreakers, geography, and scoring rubric, plus supporting docs (resume versions, narrative
guidance, voice examples, accomplishments). The prompts template themselves from this profile,
so the pipeline's judgment is entirely configurable without code changes.

**Human-in-the-loop.** Nothing is auto-submitted anywhere. The pipeline produces *drafts and
recommendations*; a person reviews them in the Streamlit UI, tracks application status, and can
override any automated decision (e.g. re-score a job the prescreen rejected).

**Blast-radius limit.** Everything runs inside one Docker container: the CLI, the UI, and
the Claude Code sessions that build and maintain the project. The container is a deliberate
safety boundary. An AI coding agent can be unleashed inside it (install packages, run the
test suite, rewrite files) with no path to the rest of the machine, where personal files
live. Any machine that runs Docker works; the author's instance runs the container on an
always-on VM, but the container is the boundary, not the VM.

---

## Data model (SQLite)

A single SQLite database is the shared state between the CLI pipeline and the UI.

| Table | Represents |
|---|---|
| **User** | The profile owner (this build is single-user, but keyed for multi-user). |
| **Job** | One posting: source, company, title, location, URL, job description text, `status` (active / expired / closed / out_of_scope, a deliberate user-side hide). |
| **Score** | An LLM scoring result for a job: tier, sub-scores, gaps, positioning, rationale. |
| **Application** | A generated application: points at the folder of materials on disk. |
| **UserJobMeta** | Per-job/user state: prescreen decision and application tracking status (applied / interviewing / offer / rejected / not_pursuing). |

The same model as a diagram:

```mermaid
erDiagram
    USER ||--o{ SCORE : "owns"
    USER ||--o{ APPLICATION : "owns"
    USER ||--o{ USERJOBMETA : "owns"
    JOB ||--o{ SCORE : "scored as"
    JOB ||--o{ APPLICATION : "materials for"
    JOB ||--o{ USERJOBMETA : "tracked via"
    JOB }o--o{ JOB : "cluster siblings — shared company + title key"

    USER {
        int id PK
        string slug
        string profile_path
    }
    JOB {
        string id PK
        string source
        string company
        string title
        string location
        string status "active | expired | closed | out_of_scope"
    }
    SCORE {
        int id PK
        string job_id FK
        int user_id FK
        string tier
        int skill_fit
        int preference_alignment
    }
    APPLICATION {
        int id PK
        string job_id FK
        int user_id FK
        string materials_path
        string outcome
    }
    USERJOBMETA {
        int id PK
        string job_id FK
        int user_id FK
        string app_status "applied | interviewing | offer | rejected | not_pursuing"
        string prescreen_status "approved | rejected | manual_override"
    }
    FANOUTDEADURL {
        string url PK
        datetime last_seen
    }
```

Generated materials are written to disk under `outputs/{user}/{date}_{company}_{role}/`
(`cover_letter.md`, `resume_recommendation.md`, `score.json`, `job.md`), while the DB tracks
where they live and what state each application is in.

---

## The two entry points

Both are built on the **same** shared package. The batch stages are the entry
points re-exported from `src/job_agent/pipeline.py` (implementations in
`src/job_agent/stages/`); the UI additionally uses the package's read models,
write actions, and builder modules directly:

- **CLI (`job-agent`)**: the batch path. `job-agent run` does sweep → discover →
  prune closed → score. Generation is separate (`job-agent generate`, or per-job from
  the UI). Plus `ingest` (add jobs by URL through the standard gate) and utilities:
  `status`, `doctor`, `sync-profile`, `tailor-resume`, `batch-fetch`, `refresh-recs`,
  `init-user`, `drive-auth`. The stages also exist as standalone commands:
  `discover`, `sweep`, `prune-closed`, `score`, for partial runs and recovery.
- **Streamlit UI**: the operator console: browse and filter jobs, add a job by URL,
  read scores and drafts, trigger single-job score/generate/tailor/cover-letter-Doc
  synchronously, mark a posting out of scope (a deliberate, sticky hide that discovery does not revive), track outcomes, and view pipeline stats. It reaches the shared code
  four ways: the pipeline's single-job functions (`score_one`, `generate_one`),
  `queries.py` for read models, `mutations.py` for write actions, and the builder
  modules (`tailor.py`, `cover_letter_doc.py`) directly.


### One scheduled run

What `job-agent run` does, in order, including the batch lifecycle
the funnel diagram leaves out:

```mermaid
sequenceDiagram
    participant Cron
    participant CLI as job-agent CLI
    participant Stages
    participant Sources as Job sources
    participant Batch as Anthropic Batches API
    participant DB as SQLite DB

    Cron->>CLI: run --email (--fanout on Mondays)
    CLI->>Stages: sweep — mark stale jobs expired
    CLI->>Stages: discover
    Stages->>Sources: fetch postings (ATS APIs · LinkedIn · Gmail)
    Sources-->>Stages: raw postings
    Stages->>DB: pre-filter → cluster → save kept postings
    CLI->>Stages: prune-closed — LinkedIn "no longer accepting" → closed
    CLI->>Stages: score unscored active jobs
    Stages->>Batch: submit prescreen + score batches
    alt batch completes
        Batch-->>Stages: results
        Stages->>DB: persist scores, replicate to cluster siblings
    else batch errors or times out
        Stages->>Stages: synchronous fallback, same prompts
        Stages->>DB: persist scores, replicate to cluster siblings
    end
    Note over CLI,DB: A submitted batch can also be collected later with<br/>job-agent batch-fetch. Generation never runs here —<br/>it is on demand, per job or via job-agent generate.
```
---

## Housekeeping

Postings don't stay open forever, so two maintenance passes keep the pool honest:

- **Sweep**: flips jobs not re-seen within N days to `expired`.
- **Prune closed**: checks active LinkedIn postings for a "no longer accepting applications"
  notice and flips those to `closed`.

Only `active` jobs flow through scoring and generation. The UI loads `active` jobs by default; closed, expired, and out-of-scope postings appear only when the operator opts in with 'Include closed / expired / out of scope postings'.

---

## Repo orientation

| Path | What lives there |
|---|---|
| `src/job_agent/pipeline.py` | Re-export shim over `stages/`, the shared stage entry points. |
| `src/job_agent/stages/` | Stage implementations: discover, ingest, housekeeping, score (split into prescreen filter, planning, and batch modules), generate, single-job. |
| `src/job_agent/discovery/` | One module per source (LinkedIn, Greenhouse, Lever, Ashby, Workday, Recruitee, Teamtailor, Workable, SmartRecruiters, email alerts, fanout sweep, single-URL fetch, manual). |
| `src/job_agent/filter.py` | The free rule-based pre-filter. |
| `src/job_agent/clustering.py` | Cluster-key derivation and canonical selection. |
| `src/job_agent/scoring/` | Prescreen (Haiku) + score (Sonnet) prompts and logic. |
| `src/job_agent/generation/` | Full-evidence context, evidence map, zero-to-six ID-based resume edits, cover letter, deterministic standard answers, and structured claim/grounding gates. |
| `src/job_agent/batches.py` | Anthropic Batches API submit/poll/collect helpers. |
| `src/job_agent/anthropic_response.py` | Shared Anthropic response parsing: joins text blocks and ignores thinking/tool blocks. |
| `src/job_agent/db.py` | SQLModel schema + session helpers. |
| `src/job_agent/queries.py` | Pure DB queries behind the UI's read models (job list, job detail, stats), unit-tested; the app renders and caches them. |
| `src/job_agent/mutations.py` | The UI's write actions: application-status tracking (applied cluster-wide, so siblings stay consistent) and manual job saves. |
| `src/job_agent/tailor.py` + `layout_check.py` | Fail-closed resume tailoring: stable IDs, exact expected text, explicit reorders, layout checks, read-back verification, and upload blocking on failure. |
| `src/job_agent/cover_letter_doc.py` | Builds the styled Google Doc of a cover letter in the monthly Drive folder. |
| `src/job_agent/drive_sync.py` | Google Drive services, and the profile source sync (STAR stories, brag sheet) behind the generation entry points' freshness step. |
| `src/job_agent/tiers.py` / `settings.py` / `doctor.py` / `resume_mirror.py` / `version.py` | The shared vocabulary and runtime plumbing: the tier names, runtime config read from the profile (models, limits, batch behavior), the `doctor` health checks, the base-resume Markdown mirror, and the running-code version shown by doctor and the UI. |
| `app/streamlit_app.py` | The Streamlit operator console (Jobs / Add Job / Stats). |
| `profile/` | The person's config, rubric, and source documents (gitignored). |
| `outputs/` | Generated application materials (gitignored). |
| Diagrams | The five Mermaid diagrams are embedded in this file and live nowhere else; the README links to them instead of embedding copies. `tests/test_docs_diagrams.py` asserts the README stays embed-free. |
```
