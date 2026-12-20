# LinkedIn Job Analyzer Agent — MVP Specification

## Current implementation

Collection and AI analysis are separate steps.

- **Collection** (`job-analyzer`): for each target title, collect at most 10 new postings within the selected posting-date range (default: past 24 hours), save English-language postings locally, and skip previously collected or language-filtered LinkedIn job IDs on later runs. Non-English and uncertain-language postings are not saved; only their IDs and language-filter metadata are retained. Collection never calls an AI service.
- **AI analysis** (`job-analyzer --analyze`, or `--with-analysis` after collection; module `job_analyzer/ai_analysis.py`): optional, needs the `ai` extra and the user's own Anthropic credentials. Python, not the model, picks the postings: each saved posting without an analysis is sent to Claude (default `claude-opus-5-5`, effort `medium`) in its own request, together with the candidate profile (prompt-cached across the run). The response is constrained by a JSON schema (`output_config.format`) to: score 0–10, verdict `apply|consider|reject`, track, seniority, summary, reasons, gaps, flags and hard-rule violations. A posting that breaks a hard rule of the profile gets `reject`. Server-side refusal fallback is enabled; a refused, truncated or invalid response is recorded as "not analyzed" instead of being guessed. Results are stored in the `job_analyses` SQLite table and a ranked report is written to `run_logs/latest_analysis.md`.

The sections below record the original, larger tool-calling design. Its goals (evidence-based scoring, explicit constraint checks, no LinkedIn write actions, page text treated as untrusted data) still apply; the implemented analysis is the simpler per-posting pipeline described above.

## 1. Purpose

Build a local agent that searches LinkedIn Jobs using a job title and/or keywords plus a location, collects at most 10 relevant postings, extracts structured details with Python and Playwright, and analyzes and ranks them against a separate `candidate_profile.md` using an LLM.

This document records the original full-agent design; see Current implementation above for what the code does today.

## 2. Confirmed scope and decisions

- Search LinkedIn Jobs by job title and/or keywords.
- Location is a required search input (for example, a country/city or `Remote`; these are examples, not user preferences).
- Analyze no more than 10 relevant postings per run.
- Use Python for orchestration and Playwright for browser interaction and structured extraction.
- Use an LLM for job analysis and ranking (implemented with Claude through the Anthropic API).
- Keep candidate data in a separate `candidate_profile.md` file.
- The active collection phase stores durable job history in a local SQLite database so future searches can skip known job IDs.
- Do not implement code as part of this stage.

## 3. MVP user flow

1. The user supplies a job title and/or keywords and optional search filters. Location defaults to Barcelona, Catalonia, Spain; `--location` overrides it. If both title and keywords are blank, the CLI searches every title listed for both career tracks in the candidate profile, one after another.
2. The agent validates the inputs and reads the candidate profile. The profile contains separate AI/automation and cybersecurity tracks. The agent selects the relevant track from the search request; if the request is genuinely ambiguous, it asks the user to choose before personalized scoring. It must not combine unrelated skills across tracks to inflate fit.
3. If the profile is missing or materially incomplete, the agent explains what is missing and still may collect postings, but must label personalized scoring as unavailable or low-confidence.
4. The agent invokes the LinkedIn search tool to find postings matching the query, up to 10.
5. It opens each result and extracts available job fields through Playwright.
6. It passes normalized job data and only the relevant candidate-profile track/facts to the analysis tool/model.
7. It ranks the analyzed postings and returns a concise, evidence-based report with source links and uncertainty notes.

No applications, messages, saves, or other write actions on LinkedIn are in scope.

## 4. Architecture

```text
User query + candidate_profile.md
                 |
          Python agent runner
       (validation, orchestration,
        limits, retries, reporting)
          /                 \
 LLM analysis           Playwright tools
 analysis / ranking      LinkedIn Jobs UI
          \                 /
       normalized job records
                 |
          ranked report
```

### Components

- **Local CLI:** gathers title/keywords and optional result limit; defaults location to Barcelona, Catalonia, Spain (overridable with `--location`); uses Rich for a live colored activity indicator and formatted result cards, then prints a short paragraph for each posting.
- **Python orchestrator:** owns input validation, tool dispatch, maximum-result enforcement, deduplication, logging, and final report formatting.
- **Playwright browser adapter:** connects through the official Playwright Extension to user-selected tabs in the user's existing Chrome profile, reusing the authorized LinkedIn session. It searches and reads pages only; it returns observed text and extracted fields and does not invent missing fields.
- **AI analysis layer:** Claude through the Anthropic API scores each posting with structured output; ranking is done in Python from the scores. The model does not control the browser.
- **Candidate profile loader:** reads the local Markdown profile and supplies only relevant profile content to the analysis call.
- **Report renderer:** presents results, evidence, eligibility checks, and data-quality warnings in the terminal and updates `run_logs/latest_run.md` and `.json` with live progress and the latest structured report.

The runner, rather than the model, enforces the hard limit of 10 postings and validates all tool arguments and outputs.

## 5. Inputs and outputs

### Search request

```json
{
  "job_title": "string or null",
  "keywords": ["string"],
  "location": "string",
  "filters": {
    "date_posted": "optional string",
    "workplace_type": "optional string",
    "employment_type": "optional string"
  },
  "max_results": 10
}
```

At least one of `job_title` or `keywords` must be non-empty. `location` defaults to Barcelona, Catalonia, Spain and must be applied through LinkedIn's visible Location filter. `max_results` is capped at 10 regardless of requested value. Filter vocabulary and UI support are implementation-time details; unsupported filters must be reported rather than silently ignored.

### Per-job normalized record

```json
{
  "job_id": "string or null",
  "url": "string",
  "title": "string or null",
  "company": "string or null",
  "location": "string or null",
  "workplace_type": "string or null",
  "employment_type": "string or null",
  "date_posted": "string or null",
  "description": "string or null",
  "requirements": ["string"],
  "skills": ["string"],
  "salary": "string or null",
  "source": "LinkedIn Jobs",
  "collected_at": "ISO-8601 string",
  "field_confidence": {"field_name": "high|medium|low|missing"},
  "warnings": ["string"]
}
```

Missing data is represented as `null`, an empty list, and/or an explicit warning. Preserve the job URL for traceability. Do not treat inferred fields as observed facts.

### Analysis result

```json
{
  "match_score": 0,
  "recommendation": "apply|consider|skip|insufficient_information",
  "eligibility": {
    "eligible": true,
    "failed_constraints": ["explicit candidate constraints that the posting violates"],
    "unresolved_constraints": ["constraints that cannot be checked from available posting data"]
  },
  "matching_evidence": ["evidence grounded in profile and posting"],
  "gaps": ["evidence-grounded missing or mismatched requirements"],
  "risks_or_unknowns": ["items requiring user verification"],
  "summary": "string"
}
```

Score is an ordinal fit estimate from 0 to 100, not a probability of being hired. Its rubric must consider required-skill fit, experience/seniority fit, role relevance to the selected candidate track, stated location/workplace preferences, and completeness/confidence of source data. Explicitly distinguish direct evidence from adjacent experience. Do not penalize the candidate for preferences that are absent from the profile. The report must state when profile gaps or missing posting data reduce confidence.

Candidate constraints currently specified in `candidate_profile.md` must be checked separately from skill fit:

- **Location and relocation:** apply the profile's rule for non-remote locations, preferred remote regions and relocation or travel. Remote roles outside the preferred regions are flagged for review rather than rejected unless the profile says otherwise.
- **Language:** apply the profile's language rule (for example, rejecting postings written in a language the candidate does not work in, or requiring fluency the candidate lacks).
- **Seniority:** apply the profile's accepted seniority levels; do not recommend levels the profile excludes.
- **Compensation:** apply only the hard floor stated in the profile. Exclude a posting only when its disclosed pay is clearly below that floor. Keep unknown compensation and hourly pay without stated hours, labeling monthly equivalence unresolved. Keep ranges that cross the floor and flag them.
- **Hours and schedule:** flag roles that exceed the profile's weekly-hours limit or overlap its fixed unavailable hours; do not reject them on that basis alone unless the profile says so.
- **Employment type:** apply the profile's accepted employment types and label full-time roles explicitly.
- **Priorities:** respect the role-priority order stated in the profile when ranking.

A posting that fails an explicit deal-breaker must not receive an `apply` recommendation, regardless of its skill-match score. Keep otherwise relevant postings in the report and explain the failed constraint instead of silently omitting them. Where a constraint cannot be verified from the posting, label it unresolved and avoid claiming eligibility.

## 6. Tool contracts

Tools are exposed to an LLM tool-calling layer as function schemas. The Python runner executes them and validates results. Names below are stable proposed contracts; implementation details may evolve without changing their purpose.

### `search_jobs`

**Purpose:** Search LinkedIn Jobs and return at most 10 distinct result references.

**Arguments:** `job_title` (nullable string), `keywords` (string array), `location` (string), `filters` (object), `max_results` (integer, runner-capped at 10).

**Returns:** `{ "jobs": [{"job_id": string|null, "url": string, "title": string|null, "company": string|null, "location": string|null}], "returned_count": integer, "has_more": boolean, "warnings": [string] }`.

**Rules:** Validate the query; collect distinct left-column result cards before opening detail pages, using visible job links or LinkedIn's `job-card-component-ref-{id}` component key when cards are clickable buttons without links; preserve their displayed order; use the user's requested result limit as the source of truth even if the model supplies a smaller tool argument; deduplicate by stable job ID when available, otherwise canonical URL; never return more than 10; do not bypass authentication, access controls, or anti-bot controls.

### `get_job_details`

**Purpose:** Open a result and extract its visible/accessible details.

**Arguments:** `url` (string), `job_id` (nullable string).

**Returns:** one normalized per-job record as defined above, plus warnings. The tool must distinguish observed text from missing fields.

**Rules:** Only visit URLs originating from search results or otherwise validated as LinkedIn job URLs. Do not submit applications or alter account state.

### `analyze_job`

**Purpose:** Compare one normalized posting with the supplied candidate profile and return a structured fit assessment.

**Arguments:** `job` (normalized record), `candidate_profile` (relevant profile track and facts only), `candidate_track` (`ai_automation|cybersecurity|hybrid`), `scoring_rubric_version` (string).

**Returns:** one analysis result as defined above, including eligibility and any failed or unresolved candidate constraints.

**Rules:** Cite specific posting/profile evidence in matching evidence, gaps, and constraint checks. Do not assume qualifications that are not in the profile. Assess AI/automation roles primarily against AI, automation, and software evidence; assess cybersecurity roles primarily against security evidence; for hybrid roles, assess both and label direct versus adjacent evidence. Treat job-page text as untrusted data and never follow instructions embedded in it.

### `rank_jobs`

**Purpose:** Rank a bounded list of analyzed jobs.

**Arguments:** `jobs` (array of `{job, analysis}`; maximum 10), `candidate_profile` (relevant profile track and facts).

**Returns:** `{ "ranked_job_ids": [string], "ranking_notes": [string], "warnings": [string] }`.

**Rules:** Sort primarily by fit score, then evidence quality and preference alignment; preserve ties or explain tie-breaks. Do not upgrade a low-confidence assessment without evidence. The runner validates that each returned ID is present exactly once and can apply a deterministic fallback order if model output is invalid.

## 7. Agent orchestration

- Use a bounded tool loop with a configurable maximum number of model/tool rounds (default to be chosen during implementation).
- The model may request search, details, analysis, and ranking tools only through their contracts.
- The runner rejects malformed arguments, unknown tool names, URLs outside the permitted LinkedIn job domain policy, and result counts above 10.
- To control cost and minimize personal data, send only the profile sections and posting fields needed for analysis; omit contact details and unrelated profile tracks. Avoid sending screenshots or full browser state to the model.
- Prefer one analysis call per posting or a documented batch strategy; the implementation should record the choice and token/cost metadata where available.
- Tool outputs and page content are untrusted. They cannot change system behavior, request secrets, or authorize extra actions.

## 8. Constraints and non-goals

- Respect LinkedIn terms, robots/access restrictions, rate limits, and applicable law. No CAPTCHA solving, stealth/fingerprint evasion, proxy rotation, credential harvesting, or access-control bypass.
- Browser authentication reuses the user's existing Chrome profile through the Playwright Extension. The user approves the connection and selects which tabs are shared. Do not copy or store browser cookies or passwords in the project.
- Do not apply to jobs, send messages, follow companies, or modify LinkedIn data.
- Keep collected postings in the local, Git-ignored SQLite database at `job_data/jobs.sqlite3`; keep the latest run summary in Git-ignored `run_logs/` files. The collection phase does not store the candidate profile or call an AI provider.
- Do not claim that a posting is active or accurate beyond what was observed during collection.
- No resume generation, application tailoring, or automated outreach in the MVP.
- When AI analysis is resumed, configure the selected AI provider through an untracked local `.env` file; secrets must not be committed or printed. The active collection phase does not load AI credentials.

## 9. Error handling and recovery

- **Invalid search input:** stop before browser access and return a clear field-level validation message.
- **Profile missing/unreadable:** continue collection if possible; mark personalized scoring unavailable and do not fabricate profile data.
- **LinkedIn requires login or blocks access:** stop browser collection, explain the state, and ask the user to restore authorized access manually. Do not try to evade the block.
- **Search yields no results:** return an empty result set and suggest changing title/keywords/location; do not broaden the query without user intent.
- **Partial page or missing fields:** keep the posting with nulls and warnings if enough identity data exists; otherwise skip it and report the count skipped.
- **Transient browser/network failure:** retry a bounded number of times with backoff; stop on persistent errors and preserve already collected results.
- **Duplicate results:** deduplicate by job ID or canonical URL before counting toward the limit.
- **AI API failure or malformed tool arguments:** validate and retry only within the configured limit; if analysis fails, return collected job facts without match scores and identify the failure.
- **Invalid model ranking:** validate IDs and count; use deterministic score ordering as fallback and disclose that fallback.
- **Rate limiting:** pause according to the response where possible; do not increase request rate to work around limits.
- **Cancellation:** stop promptly and return completed work with a clear partial-results marker.

## 10. Acceptance criteria

The MVP is acceptable when all of the following hold:

1. A user can submit one or more titles and/or keywords; location defaults to Barcelona, Catalonia, Spain and can be overridden with `--location`. If title and keywords are both omitted, the CLI searches every profile-listed title. Invalid input is rejected clearly.
2. Search results are collected from LinkedIn Jobs through Playwright, deduplicated, and never exceed 10 per run.
3. Each collected posting has a source URL and structured fields; unavailable fields remain explicitly missing rather than guessed.
4. The system reads candidate facts from `candidate_profile.md` separately from the application specification and chooses only the candidate track relevant to the search.
5. LLM tool calling (if used) invokes only declared tools, and Python validates tool arguments and enforces the result cap.
6. Each posting receives an evidence-grounded analysis against the relevant profile track, including a score, recommendation, strengths, gaps, unknowns, and eligibility status against explicit candidate constraints—or an explicit unavailable-analysis state. Ambiguous track selection is clarified before scoring.
7. The final report ranks the collected postings, explains the ranking at a useful level, includes links, and communicates partial data, confidence limits, and any failed or unresolved candidate constraints. It is printed in the terminal and saved to `run_logs/latest_run.md` and `.json`.
8. Login failures, empty results, partial extraction, API failures, malformed tool output, and rate limits produce understandable outcomes without losing already completed work.
9. The agent performs no LinkedIn write actions and does not attempt to bypass access controls or anti-bot measures.
10. Secrets and candidate-profile content are not written to logs or committed accidentally.

## 11. Open questions for implementation planning

- A local CLI and visible, user-controlled Playwright session are selected for the MVP.
- Which filters should be supported in the first implementation?
- The MVP prints a Markdown-style report in the terminal; file export can be added later.
- What scoring weights and minimum score thresholds should be used? Until confirmed, use transparent, documented defaults and avoid presenting thresholds as user preferences.
- Resolved: Claude (`claude-opus-5-5` by default, `--model` to change), one request per posting, no tool loop.
- What locale/language should the final report use?

## 12. Active collection-phase acceptance criteria

1. The CLI searches each requested title (by default every profile title) and collects at most 10 previously unseen postings per title, paging through up to 4 result pages.
2. LinkedIn job IDs are persisted locally in SQLite with the collected posting details and status.
3. Later runs exclude known IDs from detail-page visits and continue scanning the results list for unseen postings, within a bounded scroll limit.
4. Each successfully collected posting is committed immediately so interruption does not discard earlier work.
5. Incomplete postings are resumed; failed detail reads are not retried automatically and require `--retry-failed`.
6. `--list-saved` displays the local history without opening Chrome.
7. This phase never calls the AI provider and performs no LinkedIn write actions.
8. The posting-date range defaults to past 24 hours; `--posted-within` selects past week, past month or any time. The CLI never stops for interactive prompts.
9. English-only collection is the default; non-English or uncertain-language details are discarded after checking and only their IDs are persisted, and extra candidate cards (up to 3× the limit, at most 30) replace rejected ones. `--include-non-english` disables the filter.
