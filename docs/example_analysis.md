# Example AI analysis (fictional)

This is what `run_logs/latest_analysis.md` looks like after `job-analyzer --analyze` with the example profile. All companies, titles, job IDs and model answers below are invented for illustration.

```markdown
# AI job analysis, 2026-12-20

## Recommended

| Score | Verdict | Title | Company | Location | Summary | Gaps / flags | Link |
|---|---|---|---|---|---|---|---|
| 9 | apply | Junior Workflow Automation Engineer | Example Logistics SL | Barcelona, Catalonia, Spain · Hybrid | Junior role building n8n and Python workflows between the CRM and email; matches the candidate's freelance automation work directly. | Weekly hours not stated; check against the 30 h/week limit. | https://www.linkedin.com/jobs/view/1000000001/ |
| 7 | consider | AI Automation Intern | Sample Analytics | Sant Cugat del Vallès, Catalonia, Spain · On-site | Six-month internship on LLM prototypes; strong fit on Python and RAG, but asks for cloud experience the profile does not show. | No AWS or Azure experience in the profile.; Stipend not stated. | https://www.linkedin.com/jobs/view/1000000002/ |
| 5 | consider | Application Security Analyst | Placeholder Bank | Barcelona, Catalonia, Spain · Hybrid | Security role centred on code review and SAST tooling; the candidate has web testing labs but no code-review experience. | No SAST or secure code review experience.; Mentions on-call rotation; confirm schedule. | https://www.linkedin.com/jobs/view/1000000004/ |

## Rejected

- Senior Python Developer (Integrations) — Demo Retail Group: Explicitly senior (6+ years required); the profile excludes senior roles.; Requires fluent Spanish.

## Not analyzed

- Data Platform Engineer: The analysis was cut off before it finished.
```

The terminal shows the same ranking as a table, and every result (including the reasons list, which the report leaves out) is stored as JSON in the `job_analyses` table of `job_data/jobs.sqlite3`. `job-analyzer --list-saved` then shows each posting's score and verdict.
