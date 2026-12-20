# Example run report (fictional)

This is what `run_logs/latest_run.md` looks like after `job-analyzer` runs with the example profile. All companies, titles and job IDs below are invented.

```markdown
# LinkedIn Job Collection

- Status: completed
- Search: {'queries': ['Junior Automation Engineer', 'AI Automation Engineer', 'Python Automation Developer', 'AI Engineer', 'Junior Penetration Tester', 'Web Application Security Engineer', 'Application Security Engineer'], 'keywords': [], 'location': 'Barcelona, Catalonia, Spain', 'max_results': 10, 'posted_within': 'past_24_hours', 'english_only': True, 'analysis': 'paused'}
- New postings requested per search: 10

Collected: 4 posting(s)

## 1. Junior Workflow Automation Engineer — Example Logistics SL
- Search: Junior Automation Engineer
- Location: Barcelona, Catalonia, Spain
- Status: collected
- URL: https://www.linkedin.com/jobs/view/1000000001/

## 2. AI Automation Intern — Sample Analytics
- Search: AI Automation Engineer
- Location: Sant Cugat del Vallès, Catalonia, Spain
- Status: collected
- URL: https://www.linkedin.com/jobs/view/1000000002/

## 3. Python Developer (Integrations) — Demo Retail Group
- Search: Python Automation Developer
- Location: Barcelona, Catalonia, Spain
- Status: collected
- URL: https://www.linkedin.com/jobs/view/1000000003/

## 4. Application Security Analyst — Placeholder Bank
- Search: Application Security Engineer
- Location: Barcelona, Catalonia, Spain
- Status: collected
- URL: https://www.linkedin.com/jobs/view/1000000004/

- Search 'Junior Automation Engineer': saved 1, language-filtered 2, failed 0, unseen candidates 3
- Search 'AI Automation Engineer': saved 1, language-filtered 0, failed 0, unseen candidates 1
- Search 'Python Automation Developer': saved 1, language-filtered 1, failed 0, unseen candidates 2
- Search 'AI Engineer': saved 0, language-filtered 0, failed 0, unseen candidates 0
- Search 'Junior Penetration Tester': saved 0, language-filtered 0, failed 0, unseen candidates 0
- Search 'Web Application Security Engineer': saved 0, language-filtered 0, failed 0, unseen candidates 0
- Search 'Application Security Engineer': saved 1, language-filtered 0, failed 0, unseen candidates 1
- Previously known postings skipped: 37
- Filtered out by language: 3
- Failed detail pages: 0
- Skipped job ID 1000000005 (detected es, confidence 1.00)
- Skipped job ID 1000000006 (detected es, confidence 0.99)
- Skipped job ID 1000000007 (detected ca, confidence 0.97)
- Note: [Junior Automation Engineer] Saved 1 of 10 posting(s); 3 unseen candidate card(s) were available.
- Note: [AI Engineer] LinkedIn shows 0 results for this search.
- Note: [Junior Penetration Tester] LinkedIn shows 0 results for this search.
```

The same data is written to `run_logs/latest_run.json`, and every saved posting (title, company, location, workplace type, employment type, date, salary when stated, description) is kept in `job_data/jobs.sqlite3`.
