# LinkedIn Job Collector

A local Python command-line tool that runs a daily LinkedIn Jobs search for every target title in a candidate profile, opens only postings it has not seen before, keeps them in a local SQLite history, and (optionally) asks Claude to score each new posting against the candidate's profile. It drives the Chrome you already use (through the official Playwright Extension), so it works with your normal LinkedIn sign-in and never handles credentials.

One command does a full daily check:

```bash
job-analyzer                    # collect today's new postings
job-analyzer --with-analysis    # collect, then score them with Claude
```

## How it works

1. **Titles.** With no `--title` or `--keywords`, the tool reads every title listed under the two tracks (AI/automation and cybersecurity) in `candidate_profile.md` and searches each one separately, in the same Chrome tab.
2. **Search.** Each search uses LinkedIn's visible search and Location filter (default `Barcelona, Catalonia, Spain`) and the date filter (default: past 24 hours). It waits for the results or LinkedIn's "0 results" message instead of using fixed delays, and reports an empty search as such.
3. **Cards.** It gathers unseen job cards from the results list, paging through up to 4 result pages (about 100 results). Job IDs already in the history, or found by an earlier title in the same run, are skipped without opening them.
4. **Details.** It opens each new posting once and extracts the title, company, location, workplace type, employment type, posting date, description and, when the text clearly states one, the salary. Missing fields are recorded as missing, not guessed.
5. **Language filter.** The description's language is detected locally (`langdetect`). By default only English postings are saved; for the others only the job ID and detected language are remembered so they are not opened again. To still reach 10 postings per title, it gathers up to 3× as many candidate cards (at most 30), so a rejected posting is replaced by the next card.
6. **Storage.** Each posting is saved to `job_data/jobs.sqlite3` as soon as it is read, so an interrupted run keeps its progress and resumes unfinished postings next time.
7. **Report.** A summary of the run (per-title counts, language-filtered IDs, warnings) is written to `run_logs/latest_run.md` and `run_logs/latest_run.json`. See [docs/example_run.md](docs/example_run.md) for a fictional example.
8. **AI analysis (optional).** Claude scores each saved posting against the profile and the tool prints a ranked shortlist; see [AI analysis with Claude](#ai-analysis-with-claude).

## Requirements

- Python 3.11 or newer.
- Google Chrome with the [official Playwright Extension](https://chromewebstore.google.com/detail/playwright-extension/mmlmfjhmonkocbjadbfplnigmagldckm). The tool connects to your existing Chrome; it does not download or launch a separate browser.
- A LinkedIn account, signed in in that Chrome.
- Optional, for AI analysis: a Claude Console (Anthropic API) account.

## Setup

```bash
git clone <this repository> && cd <repository folder>
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
cp candidate_profile.example.md candidate_profile.md   # then edit it with your own titles
```

`candidate_profile.md` is ignored by Git, so your personal profile stays on your computer. If it is missing, the tool falls back to the fictional `candidate_profile.example.md` and prints a note. Only the two `- **… track:**` lines are needed for searching; the rest of the profile is for job-fit analysis.

On each run, Chrome asks you to approve the extension connection and pick the LinkedIn tab to share. If LinkedIn asks you to sign in or verify, do it yourself in that tab and run the command again.

## Usage

```bash
job-analyzer                                              # every profile title, past 24 hours, 10 new postings per title
job-analyzer --title "AI Automation Engineer" "Junior Penetration Tester"
job-analyzer --title "Python Developer" --keywords n8n     # keywords are added to every title
job-analyzer --location "Madrid, Community of Madrid, Spain" --posted-within past_week
job-analyzer --list-saved                                 # show the saved history (with AI scores, if any) without opening Chrome
job-analyzer --analyze                                    # score saved postings with Claude, no Chrome needed
```

| Option | Meaning |
| --- | --- |
| `--title T [T …]` | One or more titles, each searched separately (default: all profile titles). |
| `--keywords W [W …]` | Extra words added to every search. |
| `--location L` | LinkedIn location (default `Barcelona, Catalonia, Spain`). |
| `--max-results N` | New postings to save per title (default and hard cap: 10). |
| `--posted-within` | `past_24_hours` (default), `past_week`, `past_month` or `any`. |
| `--include-non-english` | Turn off the English-only filter. |
| `--retry-failed` | Retry postings whose detail page failed before. Failed postings are otherwise skipped on later runs. |
| `--list-saved` | List saved postings (with score and verdict once analyzed) and exit. |
| `--analyze` | Score saved postings that have no analysis yet with Claude; does not open Chrome. |
| `--with-analysis` | Collect as usual, then analyze the new postings (and any other unanalyzed ones). |
| `--model M` | Claude model for analysis (default `claude-opus-5-5`). |
| `--effort` | `low`, `medium` (default) or `high` reasoning effort for analysis. |
| `--analysis-limit N` | Most postings to analyze in one run, newest first (default 50). |
| `--reanalyze` | Analyze postings again even if they already have a result. |

`job-analyzer-capture` saves limited HTML snippets of up to 10 LinkedIn job pages under `page_samples/captures/` (ignored by Git) for debugging the extractors when LinkedIn changes its layout.

## Tests

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

The tests cover salary extraction (including amounts that are not salaries, such as funding, budgets, referral bonuses and meal vouchers), parsing titles from the profile, and the AI analysis pipeline. The AI tests use a fake client, so they need no API key and make no network requests.

## AI analysis with Claude

Collection is deterministic and never calls an AI service. Analysis is a separate, optional step that uses Claude through the Anthropic API (`job_analyzer/ai_analysis.py`):

- Every saved posting without an analysis is sent to Claude in its own request, together with your candidate profile.
- Claude answers in a fixed JSON format (structured output): a **score from 0 to 10**, a **verdict** (`apply`, `consider` or `reject`), the matching profile track, the seniority, a short summary, **reasons**, **gaps**, **flags** to check before applying (hours, salary, office days) and any **hard-rule violations**. A posting that breaks a hard rule in your profile (for example language, location or seniority) is always `reject`.
- Results are saved in the `job_analyses` table of `job_data/jobs.sqlite3`, so a posting is analyzed only once (unless you pass `--reanalyze`). The terminal shows a ranked table, and a ranked Markdown report is written to `run_logs/latest_analysis.md`. See [docs/example_analysis.md](docs/example_analysis.md) for a fictional example.
- If the model declines, runs out of tokens or returns something invalid for a posting, that posting is listed as "not analyzed" and tried again next time; nothing is guessed.

**Setup.** Install the optional extra and sign in once:

```bash
python -m pip install -e ".[ai]"
ant auth login     # browser sign-in to the Claude Console; or set ANTHROPIC_API_KEY (also read from an untracked .env)
```

**Run.**

```bash
job-analyzer --analyze            # analyze what is already saved
job-analyzer --with-analysis      # daily run: collect, then analyze
```

The default model is `claude-opus-5-5` at `medium` effort; change them with `--model` and `--effort`.

**Cost.** Each posting is one API request, billed to your own Anthropic account. The profile is the same for every posting, so it is prompt-cached across a run. Claude Opus 5.5 costs $4 per million input tokens and $20 per million output tokens at the time of writing; check Anthropic's current pricing. `--analysis-limit` caps how many postings one run analyzes.

**Privacy.** The job posting text and your candidate profile are sent to Anthropic only when you run `--analyze` or `--with-analysis`. Keep contact details out of the profile.

## Responsible use

- This is a personal tool for your own job search. It reads only pages that your signed-in browser can already see, one tab and one page at a time.
- It never applies, messages, saves, follows or changes anything on LinkedIn, and it stops instead of trying to get around a sign-in, verification or block.
- LinkedIn's User Agreement restricts automated access and scraping. Using this tool is your responsibility: keep runs small and personal, and do not use it to collect or republish data at scale.
- Collected postings, analyses and run logs stay on your computer (`job_data/`, `run_logs/`, both ignored by Git).

## Limitations

- LinkedIn changes its page structure often; selectors may need updating, and missing fields are reported as missing.
- Salary is only recorded when the description states it in a recognisable way; some postings list several regions' salaries and the first one is taken.
- Language detection can be wrong on very short descriptions; those are marked as failed so `--retry-failed` can try again.

## License

[MIT](LICENSE)
