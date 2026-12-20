# LinkedIn Job Collector

A local Python command-line tool that runs a daily LinkedIn Jobs search for every target title in a candidate profile, opens only postings it has not seen before, and keeps them in a local SQLite history. It drives the Chrome you already use (through the official Playwright Extension), so it works with your normal LinkedIn sign-in and never handles credentials.

One command does a full daily check:

```bash
job-analyzer
```

## How it works

1. **Titles.** With no `--title` or `--keywords`, the tool reads every title listed under the two tracks (AI/automation and cybersecurity) in `candidate_profile.md` and searches each one separately, in the same Chrome tab.
2. **Search.** Each search uses LinkedIn's visible search and Location filter (default `Barcelona, Catalonia, Spain`) and the date filter (default: past 24 hours). It waits for the results or LinkedIn's "0 results" message instead of using fixed delays, and reports an empty search as such.
3. **Cards.** It gathers unseen job cards from the results list, paging through up to 4 result pages (about 100 results). Job IDs already in the history, or found by an earlier title in the same run, are skipped without opening them.
4. **Details.** It opens each new posting once and extracts the title, company, location, workplace type, employment type, posting date, description and, when the text clearly states one, the salary. Missing fields are recorded as missing, not guessed.
5. **Language filter.** The description's language is detected locally (`langdetect`). By default only English postings are saved; for the others only the job ID and detected language are remembered so they are not opened again. To still reach 10 postings per title, it gathers up to 3× as many candidate cards (at most 30), so a rejected posting is replaced by the next card.
6. **Storage.** Each posting is saved to `job_data/jobs.sqlite3` as soon as it is read, so an interrupted run keeps its progress and resumes unfinished postings next time.
7. **Report.** A summary of the run (per-title counts, language-filtered IDs, warnings) is written to `run_logs/latest_run.md` and `run_logs/latest_run.json`. See [docs/example_run.md](docs/example_run.md) for a fictional example.

## Requirements

- Python 3.11 or newer.
- Google Chrome with the [official Playwright Extension](https://chromewebstore.google.com/detail/playwright-extension/mmlmfjhmonkocbjadbfplnigmagldckm). The tool connects to your existing Chrome; it does not download or launch a separate browser.
- A LinkedIn account, signed in in that Chrome.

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
job-analyzer --list-saved                                 # show the saved history without opening Chrome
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
| `--list-saved` | List saved postings and exit. |

`job-analyzer-capture` saves limited HTML snippets of up to 10 LinkedIn job pages under `page_samples/captures/` (ignored by Git) for debugging the extractors when LinkedIn changes its layout.

## Tests

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

The tests cover salary extraction (including amounts that are not salaries, such as funding, budgets, referral bonuses and meal vouchers) and parsing titles from the profile.

## AI analysis (paused)

`job_analyzer/agent.py` and [AGENT_SPEC.md](AGENT_SPEC.md) describe a planned step that scores each posting against the candidate profile with an LLM through tool calling. It is not used by the CLI at the moment and no AI service is called. To experiment with it, install the optional extra (`pip install -e ".[ai]"`) and copy `.env.example` to `.env` with your own API key; `.env` is ignored by Git.

## Responsible use

- This is a personal tool for your own job search. It reads only pages that your signed-in browser can already see, one tab and one page at a time.
- It never applies, messages, saves, follows or changes anything on LinkedIn, and it stops instead of trying to get around a sign-in, verification or block.
- LinkedIn's User Agreement restricts automated access and scraping. Using this tool is your responsibility: keep runs small and personal, and do not use it to collect or republish data at scale.
- Collected postings and run logs stay on your computer (`job_data/`, `run_logs/`, both ignored by Git).

## Limitations

- LinkedIn changes its page structure often; selectors may need updating, and missing fields are reported as missing.
- Salary is only recorded when the description states it in a recognisable way; some postings list several regions' salaries and the first one is taken.
- Language detection can be wrong on very short descriptions; those are marked as failed so `--retry-failed` can try again.

## License

[MIT](LICENSE)
