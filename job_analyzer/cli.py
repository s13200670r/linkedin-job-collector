from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from rich import box
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from . import ai_analysis
from .config import ROOT_DIR, load_env
from .linkedin import LinkedInAccessError, LinkedInBrowser
from .language import detect_language, is_confidently_english
from .profile import load_profile, resolve_profile_path, titles_for_track
from .store import JobStore


STORE_PATH = ROOT_DIR / "job_data" / "jobs.sqlite3"


def _query_text(title: str | None, keywords: list[str]) -> str:
    return " ".join(part.strip() for part in [title or "", *keywords] if part and part.strip())


def _write_run_log(metadata: dict, status: str, report: dict | None = None, error: str | None = None) -> None:
    log_dir = ROOT_DIR / "run_logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    record = {**metadata, "status": status,
              "updated_at": datetime.now(timezone.utc).isoformat(),
              "error": error, "report": report}
    (log_dir / "latest_run.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    lines = ["# LinkedIn Job Collection", "", f"- Status: {status}",
             f"- Search: {metadata['search_request']}",
             f"- New postings requested per search: {metadata['search_request']['max_results']}"]
    if report:
        lines += ["", f"Collected: {len(report['jobs'])} posting(s)", ""]
        for index, job in enumerate(report["jobs"], start=1):
            lines += [f"## {index}. {job.get('title') or 'Title not found'} — {job.get('company') or 'Company not found'}",
                      f"- Search: {job.get('query') or 'n/a'}",
                      f"- Location: {job.get('location') or 'Not found'}",
                      f"- Status: {job.get('status', 'collected')}",
                      f"- URL: {job.get('url', '')}"]
            if job.get("error"):
                lines.append(f"- Collection error: {job['error']}")
            lines.append("")
        for summary in report.get("searches", []):
            lines.append(f"- Search '{summary['query']}': saved {summary['collected']}, "
                         f"language-filtered {summary['filtered_by_language']}, failed {summary['failed']}, "
                         f"unseen candidates {summary['candidates']}")
        lines += [f"- Previously known postings skipped: {report.get('previously_seen_skipped', 0)}",
                  f"- Filtered out by language: {len(report.get('filtered_by_language', []))}",
                  f"- Failed detail pages: {len(report.get('failures', []))}"]
        for item in report.get("filtered_by_language", []):
            lines.append(f"- Skipped job ID {item['job_id']} (detected {item['language']}, confidence {item['confidence']:.2f})")
        for warning in report.get("warnings", []):
            lines.append(f"- Note: {warning}")
    elif error:
        lines += ["", "## Error", "", error]
    if report and error:
        lines += ["", f"Run stopped early: {error}"]
    (log_dir / "latest_run.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _saved_analyses() -> dict[str, tuple[int, str]]:
    """Score and verdict per job ID from earlier AI analyses, if any were run."""
    if not STORE_PATH.exists():
        return {}
    with sqlite3.connect(STORE_PATH) as db:
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='job_analyses'").fetchone()
        if not exists:
            return {}
        return {str(job_id): (score, verdict)
                for job_id, score, verdict in db.execute("SELECT job_id, score, verdict FROM job_analyses")}


def _print_jobs(jobs: list[dict], console: Console, title: str = "Collected postings",
                analyses: dict[str, tuple[int, str]] | None = None) -> None:
    table = Table(title=title, box=box.ROUNDED, show_lines=True)
    table.add_column("#", style="dim", width=3)
    table.add_column("Job", style="bold", min_width=22)
    table.add_column("Company", min_width=14)
    table.add_column("Location", min_width=14)
    table.add_column("Status", width=12)
    if analyses:
        table.add_column("Score", justify="right", width=5)
        table.add_column("Verdict", width=8)
    for index, item in enumerate(jobs, start=1):
        details = item.get("details") or {}
        row = [str(index), details.get("title") or item.get("title") or "Unknown",
               details.get("company") or item.get("company") or "Unknown",
               details.get("location") or item.get("location") or "Unknown",
               item.get("status", "collected")]
        if analyses:
            score, verdict = analyses.get(str(item.get("job_id")), ("", ""))
            row += [str(score), verdict]
        table.add_row(*row)
    console.print(table)
    for item in jobs:
        details = item.get("details") or {}
        console.print(f"[link={item['url']}]{item['url']}[/link]", style="dim")
        if details.get("warnings"):
            console.print(" · ".join(details["warnings"]), style="yellow dim")


def _load_profile_text(parser: argparse.ArgumentParser) -> tuple[str, str]:
    """The personal profile if present, otherwise the fictional example (with a note)."""
    profile_path, is_example = resolve_profile_path(ROOT_DIR)
    if is_example:
        print(f"Note: candidate_profile.md not found; using the fictional {profile_path.name}. "
              "Copy it to candidate_profile.md and add your own details.")
    try:
        return load_profile(profile_path), profile_path.name
    except FileNotFoundError as exc:
        parser.error(str(exc))


VERDICT_STYLE = {"apply": "bold green", "consider": "yellow", "reject": "red"}


def _run_ai_analysis(args: argparse.Namespace, parser: argparse.ArgumentParser, console: Console) -> None:
    """Score saved postings that have no analysis yet with Claude, then print and save a ranked report."""
    load_env()
    profile_text, profile_name = _load_profile_text(parser)
    console.print(f"AI analysis with [bold]{escape(args.model)}[/] (effort {args.effort}) against {profile_name}; "
                  f"up to {args.analysis_limit} posting(s).", style="cyan")
    status = console.status("Preparing AI analysis…", spinner="dots")
    status.start()
    try:
        results = ai_analysis.run_analysis(STORE_PATH, profile_text, model=args.model, limit=args.analysis_limit,
                                           reanalyze=args.reanalyze, effort=args.effort, progress=status.update)
    except ai_analysis.AnalysisError as exc:
        status.stop()
        Console(stderr=True).print(f"AI analysis stopped: {escape(str(exc))}", style="bold red")
        raise SystemExit(1) from exc
    status.stop()
    if not results["analyzed"] and not results["errors"]:
        console.print("No saved postings are waiting for analysis.")
        return
    table = Table(title="AI analysis (best first)", box=box.ROUNDED, show_lines=True)
    for name, options in (("Score", {"justify": "right", "width": 5}), ("Verdict", {"width": 8}),
                          ("Job", {"style": "bold", "min_width": 18}), ("Company", {"min_width": 12}),
                          ("Location", {"min_width": 12}), ("Summary", {"min_width": 30}), ("Link", {})):
        table.add_column(name, **options)
    for item in results["analyzed"]:
        verdict = item["verdict"]
        table.add_row(str(item["score"]), f"[{VERDICT_STYLE.get(verdict, '')}]{verdict}[/]",
                      *(escape(text) for text in (
                          item.get("title") or "", item.get("company") or "",
                          " · ".join(filter(None, [item.get("location"), item.get("workplace_type")])),
                          item["summary"], item.get("url") or "")))
    console.print(table)
    rejected = sum(item["verdict"] == "reject" for item in results["analyzed"])
    console.print(f"Analyzed: [bold]{len(results['analyzed'])}[/] · Rejected by profile rules: {rejected} · "
                  f"Errors: {len(results['errors'])}")
    for error in results["errors"]:
        console.print(escape(f"Not analyzed: {error.get('title') or error['job_id']}: {error['error']}"), style="yellow")
    report_path = ROOT_DIR / "run_logs" / "latest_analysis.md"
    ai_analysis.write_report(results, report_path)
    console.print(f"Analysis report: [cyan]{report_path.relative_to(ROOT_DIR)}[/]")


def _resolve_queries(args: argparse.Namespace, parser: argparse.ArgumentParser) -> tuple[list[str], str]:
    """Build one search query per title. Without titles or keywords, use every profile title."""
    keywords = [word.strip() for word in args.keywords if word.strip()]
    titles = [title.strip() for title in (args.title or []) if title.strip()]
    if not titles and not keywords:
        profile, profile_name = _load_profile_text(parser)
        try:
            for track in ("ai_automation", "cybersecurity"):
                for title in titles_for_track(profile, track):
                    if title.casefold() not in {t.casefold() for t in titles}:
                        titles.append(title)
        except ValueError as exc:
            parser.error(str(exc))
        print(f"Using {len(titles)} title(s) from {profile_name}: {', '.join(titles)}")
    queries = [_query_text(title, keywords) for title in titles] if titles else [_query_text(None, keywords)]
    queries = list(dict.fromkeys(query for query in queries if query))
    if not queries:
        parser.error("Provide a title or keywords.")
    location = (args.location or "Barcelona, Catalonia, Spain").strip()
    return queries, location


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Collect LinkedIn job postings, save them locally, and skip known postings on later runs."
    )
    parser.add_argument("--title", nargs="+",
                        help="One or more job titles, each searched separately (default: all titles in the candidate profile)")
    parser.add_argument("--keywords", nargs="*", default=[], help="Search keywords added to every title")
    parser.add_argument("--location", help="LinkedIn Jobs location (default: Barcelona, Catalonia, Spain)")
    parser.add_argument("--max-results", type=int, default=10,
                        help="Maximum new postings to collect per title (hard capped at 10)")
    parser.add_argument("--posted-within", choices=("past_month", "past_week", "past_24_hours", "any"),
                        default="past_24_hours", help="Only include postings from this time range (default: past_24_hours)")
    parser.add_argument("--include-non-english", action="store_true",
                        help="Disable the default English-only filter and save postings in other languages too")
    parser.add_argument("--list-saved", action="store_true", help="List locally saved postings without opening Chrome")
    parser.add_argument("--retry-failed", action="store_true",
                        help="Explicitly retry detail collection for previously failed postings in these searches")
    ai = parser.add_argument_group("AI analysis with Claude (optional; needs pip install -e \".[ai]\")")
    ai.add_argument("--analyze", action="store_true",
                    help="Score saved postings that have no analysis yet against the candidate profile, without opening Chrome")
    ai.add_argument("--with-analysis", action="store_true",
                    help="Collect as usual, then analyze the new (and any other unanalyzed) postings")
    ai.add_argument("--model", default=ai_analysis.DEFAULT_MODEL,
                    help=f"Claude model for analysis (default: {ai_analysis.DEFAULT_MODEL})")
    ai.add_argument("--effort", choices=("low", "medium", "high"), default=ai_analysis.DEFAULT_EFFORT,
                    help=f"Reasoning effort for analysis (default: {ai_analysis.DEFAULT_EFFORT})")
    ai.add_argument("--analysis-limit", type=int, default=50,
                    help="Maximum postings to analyze in one run, newest first (default: 50)")
    ai.add_argument("--reanalyze", action="store_true", help="Analyze postings again even if they already have a result")
    args = parser.parse_args()
    if args.analysis_limit < 1:
        parser.error("--analysis-limit must be at least 1.")
    store = JobStore(STORE_PATH)
    console = Console()
    if args.list_saved:
        saved = store.all_jobs()
        if saved:
            _print_jobs(saved, console, "All saved postings", analyses=_saved_analyses())
        else:
            console.print("No postings have been saved yet.")
        console.print(f"Local history: [cyan]{STORE_PATH.relative_to(ROOT_DIR)}[/]")
        return
    if args.analyze:
        _run_ai_analysis(args, parser, console)
        return
    if args.max_results < 1:
        parser.error("--max-results must be at least 1.")

    queries, location = _resolve_queries(args, parser)
    posted_within = args.posted_within
    limit = min(args.max_results, 10)
    metadata = {
        "run_id": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "search_request": {"queries": queries, "keywords": args.keywords, "location": location,
                           "max_results": limit, "posted_within": posted_within,
                           "english_only": not args.include_non_english,
                           "analysis": "after collection" if args.with_analysis else "not requested"},
    }
    _write_run_log(metadata, "running")
    console.print(Panel.fit(
        f"[bold]Searches:[/] {len(queries)} ({'; '.join(queries)})\n[bold]Location:[/] {location}\n"
        f"[bold]New postings:[/] up to {limit} per search\n"
        f"[bold]Posted within:[/] {posted_within.replace('_', ' ')}\n"
        f"[bold]English only:[/] {'no' if args.include_non_english else 'yes'}\n[bold]AI analysis:[/] "
        f"{'after collection (' + args.model + ')' if args.with_analysis else 'off (use --with-analysis)'}",
        title="LinkedIn Job Collection", border_style="cyan", box=box.ROUNDED
    ))
    console.print("The Playwright Extension will ask which Chrome tabs to share. Select your LinkedIn tab.", style="dim")

    warnings: list[str] = []
    failures: list[dict] = []
    collected: list[dict] = []
    language_filtered: list[dict] = []
    per_search: list[dict] = []
    previously_seen_skipped = 0

    def build_report() -> dict:
        return {
            "jobs": collected, "failures": failures, "warnings": warnings,
            "filtered_by_language": language_filtered,
            "previously_seen_skipped": previously_seen_skipped,
            "new_saved_count": sum(1 for job in collected if job.get("new_this_run") and job.get("status") == "collected"),
            "searches": per_search,
        }

    progress = console.status("Connecting to Chrome…", spinner="dots")
    progress.start()
    try:
        with LinkedInBrowser(progress_callback=progress.update) as browser:
            for query_index, query in enumerate(queries, start=1):
                search_key = f"{query}|posted_within={posted_within}"
                progress.update(f"Search {query_index}/{len(queries)}: {query}")
                pending = store.pending_jobs(search_key, location)
                retrying = store.failed_jobs(search_key, location) if args.retry_failed else []
                resumed_ids = {job["job_id"] for job in pending + retrying}
                # Recomputed per search so postings handled by an earlier title are not reopened.
                excluded = store.seen_ids() - resumed_ids
                result = browser.search_jobs(None, [query], location, limit, exclude_job_ids=excluded,
                                             posted_within=posted_within, candidate_pool=limit * 3)
                warnings.extend(f"[{query}] {warning}" for warning in result.get("warnings", []))
                diagnostics = result.get("collection_diagnostics", {})
                previously_seen_skipped += diagnostics.get("previouslySeenCardsObserved", 0)
                fresh_jobs = [job for job in result["jobs"] if job["job_id"] not in excluded]

                summary = {"query": query, "collected": 0, "filtered_by_language": 0, "failed": 0,
                           "candidates": len(fresh_jobs), "resumed": len(resumed_ids),
                           "diagnostics": diagnostics}
                per_search.append(summary)
                queue: list[dict] = []
                for item in pending + retrying + fresh_jobs:
                    if item["job_id"] not in {job["job_id"] for job in queue}:
                        queue.append(item)

                for job in queue:
                    is_resumed = job["job_id"] in resumed_ids
                    # Resumed postings always finish; fresh ones stop once enough English postings are saved.
                    if not is_resumed and summary["collected"] >= limit:
                        break
                    is_new = store.save_card(job, search_key, location)
                    progress.update(f"[{query_index}/{len(queries)}] Collecting {job.get('title') or job['job_id']}…")
                    try:
                        details = browser.get_job_details(job["url"], job["job_id"])
                        language, confidence = detect_language(details.get("description"))
                        details["language_detection"] = {"language": language, "confidence": confidence}
                        if not args.include_non_english and language == "unknown":
                            # Usually an extraction problem, not a language: keep it retryable.
                            raise RuntimeError("Language could not be detected (description missing or too short).")
                        if not args.include_non_english and not is_confidently_english(language, confidence):
                            store.mark_filtered_by_language(job["job_id"], language, confidence)
                            language_filtered.append({"job_id": job["job_id"], "language": language,
                                                      "confidence": confidence, "query": query})
                            summary["filtered_by_language"] += 1
                            continue
                        store.save_details(job["job_id"], details)
                        collected.append({"job_id": job["job_id"], "url": job["url"], "query": query,
                                          "title": details.get("title") or job.get("title"),
                                          "company": details.get("company") or job.get("company"),
                                          "location": details.get("location") or job.get("location"),
                                          "status": "collected", "details": details,
                                          "new_this_run": is_new})
                        summary["collected"] += 1
                    except LinkedInAccessError:
                        raise
                    except Exception as exc:
                        error = str(exc)
                        store.mark_failed(job["job_id"], error)
                        failures.append({"job_id": job["job_id"], "url": job["url"], "error": error, "query": query})
                        collected.append({**job, "query": query, "status": "failed", "error": error,
                                          "new_this_run": is_new})
                        summary["failed"] += 1
                if summary["collected"] < limit:
                    warnings.append(f"[{query}] Saved {summary['collected']} of {limit} posting(s); "
                                    f"{len(fresh_jobs)} unseen candidate card(s) were available.")
    except Exception as exc:
        progress.stop()
        message = str(exc)
        _write_run_log(metadata, "failed", report=build_report(), error=message)
        Console(stderr=True).print(f"Collection stopped: {escape(message)}", style="bold red")
        if args.with_analysis:
            Console(stderr=True).print("No AI analysis was run because collection stopped.", style="dim")
        raise SystemExit(1) from exc

    progress.stop()
    report = build_report()
    _write_run_log(metadata, "completed", report=report)
    _print_jobs(collected, console)
    for summary in per_search:
        console.print(f"[bold]{summary['query']}[/]: saved {summary['collected']}, "
                      f"language-filtered {summary['filtered_by_language']}, failed {summary['failed']}")
    console.print(f"New postings saved: [bold]{report['new_saved_count']}[/] · Previously seen postings skipped: {previously_seen_skipped}")
    if failures:
        console.print(f"Detail collection failed for {len(failures)} posting(s). They are saved as failed; pass --retry-failed to try them again.", style="yellow")
    console.print(f"Filtered by language: [bold]{len(language_filtered)}[/]")
    console.print(f"Persistent history: [cyan]{STORE_PATH.relative_to(ROOT_DIR)}[/]")
    console.print("Run report: [cyan]run_logs/latest_run.md[/] · [cyan]run_logs/latest_run.json[/]")
    if args.with_analysis:
        _run_ai_analysis(args, parser, console)


if __name__ == "__main__":
    main()
