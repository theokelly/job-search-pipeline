# Job Search Pipeline

Agentic pipeline for job discovery, fit scoring, and application-material generation. The job search is a funnel (finding postings, reading them, scoring fit, drafting letters), and most of it is toil. This automates the toil. The judgment stays human: nothing submits an application.

The pipeline is a cost-descending funnel: each stage is more expensive per job than the last, so each stage passes as few jobs as possible to the next.

```
   SOURCES                     A stage's job is to
 ┌─────────────────────┐       shrink the pool cheaply
 │ LinkedIn search     │       before the pool hits a
 │ Greenhouse ATS      │       more expensive stage.
 │ Lever ATS           │
 │ Ashby ATS           │
 │ Workday ATS         │
 │ Recruitee ATS       │
 │ Teamtailor ATS      │
 │ Workable ATS        │
 │ SmartRecruiters ATS │
 │ Fanout sweep        │
 │ Gmail job alerts    │
 │ Manual entry        │
 │ URL ingest          │
 └────────┬────────────┘
          │  raw postings
          ▼
 ┌──────────────────────────────┐   Rule-based, FREE.
 │ 1. PRE-FILTER                │   Drops on dealbreaker keywords,
 │    (rules, no LLM)           │   wrong role type, or location
 └────────┬─────────────────────┘   outside target geography.
          │  kept postings → saved to DB
          ▼
 ┌──────────────────────────────┐   Collapses near-duplicate postings
 │ 2. CLUSTER                   │   (same role broadcast across many
 │    (company + title key)     │   cities) into ONE canonical job.
 └────────┬─────────────────────┘   Siblings inherit results later.
          │  one canonical per cluster
          ▼
 ┌──────────────────────────────┐   Haiku (cheapest LLM). A fast
 │ 3. PRESCREEN                 │   yes/no gate. Rejects obvious
 │    (Haiku)                   │   non-fits before real scoring.
 └────────┬─────────────────────┘
          │  approved jobs
          ▼
 ┌──────────────────────────────┐   Sonnet. Assigns a fit TIER +
 │ 4. SCORE                     │   skill/preference scores, gaps,
 │    (Sonnet)                  │   positioning notes, rationale.
 └────────┬─────────────────────┘   Tiers: Strong Fit / Worth
          │  scored jobs            Reviewing / Long Shot / Skip.
          ▼
 ┌──────────────────────────────┐   Evidence-first. On demand only,
 │ 5. GENERATE                  │   never in the scheduled run. Strong Fit
 │    (Sonnet/Opus)             │   by default. Produces cover letter,
 └────────┬─────────────────────┘   resume rec, answers, grounding check.
          │  application materials
          ▼
 ┌──────────────────────────────┐   Human reviews, edits, applies,
 │ 6. REVIEW (Streamlit UI)     │   and tracks outcome. Can override
 │    (human in the loop)       │   filters / score / generate on demand.
 └──────────────────────────────┘
```

Rendered diagrams of the whole system are in [OVERVIEW.md](OVERVIEW.md): the [funnel in detail](OVERVIEW.md#the-funnel), [system architecture](OVERVIEW.md#system-architecture), a [component diagram](OVERVIEW.md#component-view), the [data model](OVERVIEW.md#data-model-sqlite), and a [scheduled-run sequence](OVERVIEW.md#one-scheduled-run).

## How it works

**Discover.** Pulls postings from LinkedIn, Gmail job alerts, manual adds, and the applicant tracking systems (ATS) companies post jobs on: Greenhouse, Lever, Ashby, Workday, Recruitee, Teamtailor, Workable, and SmartRecruiters. A weekly fan-out sweep also walks the configured companies' ATS boards directly, which catches postings the alert channels miss. Postings are deduplicated as they are saved, so re-running discovery never creates copies.

**Pre-filter.** Deterministic rules from your profile drop obvious non-fits before any large language model (LLM) call is spent: dealbreaker keywords, wrong role types, locations outside your target geography. The cut is free and instant, and it is the highest-volume cut in the funnel.

**Cluster.** The same role posted in ten cities arrives as ten postings but is one opportunity. Postings that share a company + title key collapse into one canonical job; everything downstream happens once, for the canonical, and the result is replicated to the sibling postings for free.

**Prescreen.** Haiku does a cheap binary fit check on everything that survives the filters. The decision and its reason are stored per job, and a rejection is not final: you can override it in the UI, and the override sticks.

**Score.** Sonnet scores fit structurally: skill fit and preference alignment as separate subscores, plus gaps, positioning notes, and a recommended resume version. The output is a tier: Strong Fit, Worth Reviewing, Long Shot, Skip. Runs through the Batches API at a 50% discount. The scoring prompts are calibrated against a golden-case eval set, so a prompt change that moves scores shows up as an eval diff first.

**Generate.** On demand, per job. Generation first maps each material requirement to supported, partial, or gap evidence from the full job description, resume, STAR stories, brag sheet, narrative, and canonical constraints. It may then propose zero to six resume edits against stable paragraph IDs; zero is valid. Resume generation uses Sonnet, or Opus for Strong Fit. Cover letters use the same evidence map. Standard form answers are deterministic, salary stays a TODO, and a model handles only explicit job-specific questions. Deterministic quote and number checks plus structured per-edit and per-claim grounding gate the packet; flagged edits are retried once or dropped.

**Review.** Everything lands in the Streamlit UI: browse by tier, read the score rationale and the drafts, mark jobs applied, interviewing, or rejected, mark a posting out of scope (a deliberate, sticky hide that discovery does not revive), and trigger scoring, generation, tailoring, or the cover-letter Doc per job. The pipeline stops at drafts; submitting is always a human action.

## Output packet

Every generated application lands in `outputs/<user>/{date}_{company}_{role}/`:

| File | Contents |
|---|---|
| `job.md` | Source, URL, scores, and a job description preview; the quick-glance summary |
| `cover_letter.md` | Draft letter; edit, then paste |
| `resume_recommendation.md` | Evidence map plus zero to six ID-based edits and machine-readable schema |
| `answers.md` | Pre-drafted application-form answers; `TODO` where the profile can't answer |
| `grounding_check.md` | Structured per-edit and cover-claim verdicts; failed checks block tailoring |
| `score.json` | Tier, scores, rationale, gaps, positioning notes |

## Resume tailoring

`job-agent tailor-resume` applies only v2 ID-based edits whose expected original text matches exactly. Ambiguous or mismatched targets fail closed, legacy free-text recommendations must be regenerated, and the saved deck is read back to verify that only intended shapes changed. Matching, layout, grounding, or read-back failure blocks Drive upload while retaining the local PPTX and report.

Two layers, kept in sync: `profile/resume_base.md` is the generated text mirror with stable targets and budgets; the PPTX is the layout layer. `job-agent doctor` verifies the two match.

## Quickstart

Prerequisites: Docker and an Anthropic API key.

```bash
git clone https://github.com/theokelly/job-search-pipeline.git
cd job-search-pipeline
cp .env.example .env                          # add your ANTHROPIC_API_KEY
cp profile_template/example.yaml profile/theo.yaml   # your profile (gitignored)
docker compose build
docker compose run --rm --service-ports dev
```

The container builds a venv and installs dependencies on first start. Inside it:

```bash
job-agent run --linkedin --email --email-days 14   # discover new jobs, score the unscored
job-agent generate                         # materials for Strong Fit jobs
job-agent tailor-resume outputs/<user>/<date>_<company>_<role>
job-agent doctor                            # health check: profile, env, file sync
```

Bulk generate skips jobs you've already marked applied / rejected / not pursuing. Pass `--force-all-status` to include them.

Prefer a UI? `bash run_ui.sh` starts Streamlit at http://localhost:8501: review scores, generate materials per job, and tailor resumes from the browser.

## Commands

| Group | Command | What it does |
|---|---|---|
| Core pipeline | `run` | One full pass: sweep → discover → prune-closed → score. Generation is not part of it. |
| Core pipeline | `discover` | Fetch new postings: ATS APIs, optionally LinkedIn search, Gmail alerts, or fan-out. |
| Core pipeline | `score` | Score unscored active jobs (Haiku prescreen, then Sonnet). |
| Core pipeline | `generate` | Generate application materials, Strong Fit by default. |
| Housekeeping | `sweep` | Mark jobs not re-seen within `--days` as expired. |
| Housekeeping | `prune-closed` | Mark active LinkedIn postings showing "No longer accepting applications" as closed. |
| On demand | `ingest` | Add individual posting URLs through the standard gate; `--score` also scores just those. |
| On demand | `batch-fetch` | Collect results from a previously submitted Anthropic batch and persist them. |
| On demand | `tailor-resume` | Apply a `resume_recommendation.md` to a copy of the base resume PPTX. |
| On demand | `refresh-recs` | Regenerate resume recommendations with the current prompt. |
| On demand | `status` | Job counts, tier breakdown, last activity. |
| On demand | `doctor` | Read-only health check: env, profile validity, source staleness. |
| Setup & sync | `init-user` | Create the user record in the database (once, at setup). |
| Setup & sync | `drive-auth` | One-time Google Drive OAuth setup. |
| Setup & sync | `sync-profile` | Sync profile source files from Google Drive (dry-run by default). |

## Operations

The author's own production deployment (one instance's setup, not a requirement) runs on an always-on VM: the Docker `dev` service hosts both the scheduled CLI runs and the Streamlit UI (port 8501). A cron wrapper runs the pipeline at 07:30 Mon–Fri (Europe/Amsterdam): Monday is the full run (`run --email --fanout`), Tue–Fri are email-only (`run --email`). Logs are kept per day. Nothing auto-submits applications; generation and submission stay human-triggered.

Ad-hoc additions go through the same gate as discovered jobs: `job-agent ingest <url> [<url> …]` fetches and stores postings, and `--score` also prescreens and scores them. `job-agent prune-closed` (also part of `run`) marks postings that have closed or expired so they leave the active pool.

## The profile

Everything personal lives in gitignored `profile/`: resume mirror, canonical constraints, STAR stories (structured accomplishment examples: situation, task, action, result), cover-letter principles, target roles and geography, scoring preferences, and vetted application answers. `profile_template/example.yaml` documents the full schema. Copy it and fill in your own. (It was generated from a real profile by `scripts/build_profile_template.py`, which redacts identity, secrets, and personal answers; re-run it after changing your profile.)

## Cost

Measured costs with batching:

| Operation | Model | Est. cost |
|---|---|---|
| Prescreen 1 job | Haiku | ~$0.0005 |
| Score 1 job | Sonnet | ~$0.005 |
| Cover letter (Strong Fit) | Opus | ~$0.07 |
| Cover letter (Worth Reviewing) | Sonnet | ~$0.04 |
| Grounding checks | Haiku | varies with full evidence |

Materials generate for Strong Fit only by default; Worth Reviewing letters are per-job from the UI. That cuts generation volume ~8x.

## Design notes

- **Human in the loop.** The pipeline drafts; you review, edit, and submit. End-to-end automation is deliberately off the table.
- **Batches API for scoring.** 50% cheaper than synchronous calls. Prompt-cache hits inside a batch are best-effort (concurrent requests usually miss), so the discount, not caching, is the real saving.
- **Drive as source of truth (optional).** STAR stories and brag sheet can sync from Google Docs; generation entry points sync first (an explicit step with a 15-minute staleness guard) and never break when Drive is unreachable.
- **Contained blast radius.** Everything runs in one Docker container, including the Claude Code sessions that build and maintain the project. The boundary is deliberate: an AI coding agent can be unleashed inside the container (install packages, run the test suite, rewrite files) with no path to the rest of the computer.

The full design-principles list is in [OVERVIEW.md](OVERVIEW.md#key-ideas-that-make-it-work), which also has the architecture quick reference.

## Eval harness

A golden-case harness guards scoring quality: `evals/run_evals.py` replays 13 curated postings (job description text, expected prescreen decision, expected tier and subscores) through the live prescreen and scoring prompts. Prescreen must match exactly; scoring is banded (±15 per subscore) and misses are warnings. Results are committed to `evals/results/`; the series is the variance record. The case set lives in `evals/golden_cases.json` (gitignored; build it with `scripts/build_golden_cases.py`).

## License

MIT. See [LICENSE](LICENSE).
