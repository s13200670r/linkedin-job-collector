"""Optional AI analysis of collected postings with Claude (Anthropic API).

Collection never calls an AI service. This module runs only when the user asks for it
(`job-analyzer --analyze` or `--with-analysis`), with their own Anthropic credentials.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "medium"

SYSTEM_INSTRUCTIONS = """You review one LinkedIn job posting for one job seeker and decide how well it fits them.

The candidate profile below is the source of truth. Apply its rules exactly as written: location and remote rules, languages, seniority, working hours, travel, salary floor and priorities. When the posting does not state something (salary, hours, office days), say it is unknown instead of guessing.

If the profile describes separate career tracks, keep them separate: never credit experience from one track to a role in another.

Scoring, 0 to 10:
- 8-10: a strong fit; apply now.
- 5-7: worth considering; real gaps or open questions.
- 0-4: a poor fit, or it breaks a hard rule from the profile.

Use verdict "reject" whenever the posting breaks a hard rule from the profile, and name each broken rule in hard_rule_violations. Use "apply" for scores of 8 or more without violations, otherwise "consider".

Write every reason, gap and flag as one short plain sentence that cites something concrete from the posting or the profile."""

ANALYSIS_SCHEMA = {
    "type": "object",
    "properties": {
        "score": {"type": "integer", "description": "Fit score from 0 to 10."},
        "verdict": {"type": "string", "enum": ["apply", "consider", "reject"]},
        "track": {"type": "string", "description": "Which profile track the role belongs to, or 'other'."},
        "seniority": {"type": "string", "enum": ["internship", "junior", "mid", "senior", "unknown"]},
        "summary": {"type": "string", "description": "One or two sentences on what the role is and why it fits or not."},
        "reasons": {"type": "array", "items": {"type": "string"}},
        "gaps": {"type": "array", "items": {"type": "string"}},
        "flags": {"type": "array", "items": {"type": "string"},
                  "description": "Things to check before applying: hours, schedule, salary, office days."},
        "hard_rule_violations": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["score", "verdict", "track", "seniority", "summary", "reasons", "gaps", "flags",
                 "hard_rule_violations"],
    "additionalProperties": False,
}

POSTING_FIELDS = ("title", "company", "location", "workplace_type", "employment_type", "date_posted",
                  "salary", "url", "description")


class AnalysisError(RuntimeError):
    pass


def _make_client():
    try:
        import anthropic
    except ImportError as exc:
        raise AnalysisError('AI analysis needs the optional "ai" extra: pip install -e ".[ai]"') from exc
    return anthropic, anthropic.Anthropic()


def analyze_posting(client, profile_text: str, posting: dict, model: str = DEFAULT_MODEL,
                    effort: str = DEFAULT_EFFORT) -> dict:
    """Ask Claude for a structured fit assessment of one posting."""
    job = {field: posting.get(field) for field in POSTING_FIELDS}
    response = client.beta.messages.create(
        model=model,
        max_tokens=16000,
        # Server-side fallback: if the model declines for policy reasons, the API retries on its
        # default fallback model inside the same call.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=[
            {"type": "text", "text": SYSTEM_INSTRUCTIONS},
            # The profile is identical for every posting in a run, so cache it.
            {"type": "text", "text": f"<candidate_profile>\n{profile_text}\n</candidate_profile>",
             "cache_control": {"type": "ephemeral"}},
        ],
        messages=[{
            "role": "user",
            "content": f"<job_posting>\n{json.dumps(job, ensure_ascii=False, indent=1)}\n</job_posting>\n"
                       "Assess this posting for the candidate.",
        }],
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": ANALYSIS_SCHEMA}},
    )
    if response.stop_reason == "refusal":
        raise AnalysisError("The model declined to analyze this posting.")
    if response.stop_reason == "max_tokens":
        raise AnalysisError("The analysis was cut off before it finished.")
    text = "".join(block.text for block in response.content if block.type == "text")
    try:
        result = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AnalysisError("The model returned an analysis that is not valid JSON.") from exc
    result["score"] = max(0, min(10, int(result.get("score", 0))))
    result["model"] = response.model
    return result


def _connect(db_path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(db_path, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("""
        CREATE TABLE IF NOT EXISTS job_analyses (
            job_id TEXT PRIMARY KEY,
            model TEXT NOT NULL,
            score INTEGER NOT NULL,
            verdict TEXT NOT NULL,
            result_json TEXT NOT NULL,
            analyzed_at TEXT NOT NULL
        )
    """)
    return db


def pending_postings(db_path: Path, limit: int, reanalyze: bool = False) -> list[dict]:
    """Collected postings that have no analysis yet (or all of them with reanalyze)."""
    with _connect(db_path) as db:
        query = """
            SELECT j.job_id, j.url, j.title, j.company, j.details_json FROM jobs j
            LEFT JOIN job_analyses a ON a.job_id = j.job_id
            WHERE j.status = 'collected' AND j.details_json IS NOT NULL
        """
        if not reanalyze:
            query += " AND a.job_id IS NULL"
        query += " ORDER BY j.first_seen_at DESC, j.rowid DESC LIMIT ?"
        rows = db.execute(query, (int(limit),)).fetchall()
    postings = []
    for row in rows:
        details = json.loads(row["details_json"])
        postings.append({**details, "job_id": row["job_id"], "url": row["url"],
                         "title": details.get("title") or row["title"],
                         "company": details.get("company") or row["company"]})
    return postings


def save_analysis(db_path: Path, job_id: str, result: dict) -> None:
    with _connect(db_path) as db:
        db.execute("""
            INSERT OR REPLACE INTO job_analyses (job_id, model, score, verdict, result_json, analyzed_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (str(job_id), result.get("model", ""), int(result["score"]), result["verdict"],
              json.dumps(result, ensure_ascii=False), datetime.now(timezone.utc).isoformat()))


def run_analysis(db_path: Path, profile_text: str, model: str = DEFAULT_MODEL, limit: int = 50,
                 reanalyze: bool = False, effort: str = DEFAULT_EFFORT,
                 progress: Callable[[str], None] | None = None, client=None) -> dict:
    """Analyze pending postings one by one, saving each result as soon as it arrives."""
    postings = pending_postings(db_path, limit, reanalyze)
    if not postings:
        return {"analyzed": [], "errors": []}
    anthropic = None
    if client is None:
        anthropic, client = _make_client()
    analyzed, errors = [], []
    for index, posting in enumerate(postings, start=1):
        if progress:
            progress(f"Analyzing {index}/{len(postings)}: {posting.get('title') or posting['job_id']}…")
        try:
            result = analyze_posting(client, profile_text, posting, model=model, effort=effort)
        except AnalysisError as exc:
            errors.append({"job_id": posting["job_id"], "title": posting.get("title"), "error": str(exc)})
            continue
        except Exception as exc:
            if anthropic is not None and isinstance(exc, anthropic.AuthenticationError):
                raise AnalysisError("Anthropic credentials are missing or invalid. Sign in with "
                                    "`ant auth login`, or set ANTHROPIC_API_KEY.") from exc
            if anthropic is not None and isinstance(exc, anthropic.APIError):
                errors.append({"job_id": posting["job_id"], "title": posting.get("title"), "error": str(exc)})
                continue
            raise
        save_analysis(db_path, posting["job_id"], result)
        analyzed.append({**result, "job_id": posting["job_id"], "title": posting.get("title"),
                         "company": posting.get("company"), "location": posting.get("location"),
                         "workplace_type": posting.get("workplace_type"), "url": posting.get("url")})
    analyzed.sort(key=lambda item: ({"apply": 0, "consider": 1, "reject": 2}.get(item["verdict"], 3),
                                    -item["score"]))
    return {"analyzed": analyzed, "errors": errors}


def write_report(results: dict, path: Path) -> None:
    """Ranked Markdown report of one analysis run."""
    path.parent.mkdir(parents=True, exist_ok=True)
    date = datetime.now().strftime("%Y-%m-%d")
    lines = [f"# AI job analysis, {date}", ""]
    recommended = [r for r in results["analyzed"] if r["verdict"] != "reject"]
    rejected = [r for r in results["analyzed"] if r["verdict"] == "reject"]
    lines += ["## Recommended", "", "| Score | Verdict | Title | Company | Location | Summary | Gaps / flags | Link |",
              "|---|---|---|---|---|---|---|---|"]
    for r in recommended:
        cells = [str(r["score"]), r["verdict"], r.get("title") or "", r.get("company") or "",
                 " · ".join(filter(None, [r.get("location"), r.get("workplace_type")])), r["summary"],
                 "; ".join(r["gaps"] + r["flags"]), r.get("url") or ""]
        lines.append("| " + " | ".join(cell.replace("|", "/").replace("\n", " ") for cell in cells) + " |")
    if not recommended:
        lines.append("| | | No recommended postings in this run. | | | | | |")
    lines += ["", "## Rejected", ""]
    for r in rejected:
        why = "; ".join(r["hard_rule_violations"]) or r["summary"]
        lines.append(f"- {r.get('title')} — {r.get('company')}: {why}")
    if results["errors"]:
        lines += ["", "## Not analyzed", ""]
        lines += [f"- {e.get('title') or e['job_id']}: {e['error']}" for e in results["errors"]]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
