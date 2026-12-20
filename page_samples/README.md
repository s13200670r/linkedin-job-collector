# LinkedIn page samples for selector tuning

Run the dedicated, API-free capture command from the project environment to collect up to 10 pages from one LinkedIn Jobs search:

```bash
.venv/bin/python -m job_analyzer.sample_pages --query "AI automation" --location "Spain" --max-results 5
```

The Playwright Extension will ask which Chrome tabs to share. The capture saves a job-card snippet plus candidate HTML elements for the title, company, job header, and description. It tries to expand a "More" button inside the description before capturing it. It does not save the full page, cookies, browser storage, or profile area. Captures go under `page_samples/captures/` and are excluded from Git.

The supplied split-view HTML shows that left-column cards can be clickable `role="button"` elements with `componentkey="job-card-component-ref-{id}"`, without a direct `/jobs/view/` link. The collector reads that job ID from `componentkey`, uses the left-column order, and builds the canonical detail URL from the ID.

Each search is capped at 10 new pages. Job IDs already saved in earlier capture folders are skipped, so repeated queries won't reopen the same job. If the results do not include enough new layouts, use a different role query or location. Review the saved snippets before using them to tune selectors.

