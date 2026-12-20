"""AI analysis tests with a fake Anthropic client: no network, no credentials."""
import json
from types import SimpleNamespace

import pytest

from job_analyzer import ai_analysis
from job_analyzer.store import JobStore


def _result(score, verdict, violations=()):
    return {"score": score, "verdict": verdict, "track": "AI and automation", "seniority": "junior",
            "summary": f"Summary {verdict}.", "reasons": ["Uses Python."], "gaps": ["No Go experience."],
            "flags": ["Hours not stated."], "hard_rule_violations": list(violations)}


class FakeClient:
    """Mimics client.beta.messages.create; replies are matched to postings by job title."""

    def __init__(self, replies):
        self.replies = replies  # title -> (stop_reason, result dict)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        job = json.loads(kwargs["messages"][0]["content"].split("<job_posting>\n", 1)[1].split("\n</job_posting>", 1)[0])
        stop_reason, result = self.replies[job["title"]]
        text = json.dumps(result) if result is not None else ""
        return SimpleNamespace(stop_reason=stop_reason, model=kwargs["model"],
                               content=[SimpleNamespace(type="text", text=text)])


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "jobs.sqlite3"
    store = JobStore(path)
    for job_id, title in (("1", "Automation Intern"), ("2", "Python Developer"), ("3", "Senior Architect"),
                          ("4", "Security Analyst")):
        store.save_card({"job_id": job_id, "url": f"https://www.linkedin.com/jobs/view/{job_id}/",
                         "title": title, "company": f"Company {job_id}"}, "q", "Barcelona")
        store.save_details(job_id, {"title": title, "company": f"Company {job_id}", "location": "Barcelona",
                                    "description": f"{title} role."})
    store.save_card({"job_id": "5", "url": "https://www.linkedin.com/jobs/view/5/", "title": "Pending"}, "q", "B")
    store.save_card({"job_id": "6", "url": "https://www.linkedin.com/jobs/view/6/", "title": "Broken"}, "q", "B")
    store.mark_failed("6", "detail page failed")
    return path


def test_pending_postings_only_unanalyzed_collected(db):
    assert {p["job_id"] for p in ai_analysis.pending_postings(db, 50)} == {"1", "2", "3", "4"}
    ai_analysis.save_analysis(db, "2", {**_result(6, "consider"), "model": "m"})
    assert {p["job_id"] for p in ai_analysis.pending_postings(db, 50)} == {"1", "3", "4"}
    assert {p["job_id"] for p in ai_analysis.pending_postings(db, 50, reanalyze=True)} == {"1", "2", "3", "4"}
    assert len(ai_analysis.pending_postings(db, 2)) == 2


def test_run_analysis_ranks_clamps_and_records_refusals(db, tmp_path):
    client = FakeClient({
        "Automation Intern": ("end_turn", _result(14, "apply")),         # score above 10 is clamped
        "Python Developer": ("end_turn", _result(6, "consider")),
        "Senior Architect": ("end_turn", _result(-3, "reject", ["Senior role."])),  # below 0 is clamped
        "Security Analyst": ("refusal", None),
    })
    progress = []
    results = ai_analysis.run_analysis(db, "PROFILE TEXT", client=client, progress=progress.append)

    assert [r["verdict"] for r in results["analyzed"]] == ["apply", "consider", "reject"]
    assert [r["score"] for r in results["analyzed"]] == [10, 6, 0]
    assert results["errors"] == [{"job_id": "4", "title": "Security Analyst",
                                  "error": "The model declined to analyze this posting."}]
    assert len(progress) == 4
    # Saved results are not analyzed again; the refused posting still is.
    assert [p["job_id"] for p in ai_analysis.pending_postings(db, 50)] == ["4"]

    report = tmp_path / "out" / "latest_analysis.md"
    ai_analysis.write_report(results, report)
    text = report.read_text(encoding="utf-8")
    assert "## Recommended" in text and "Automation Intern" in text and "Python Developer" in text
    assert "- Senior Architect — Company 3: Senior role." in text
    assert "## Not analyzed" in text and "Security Analyst" in text


def test_request_shape(db):
    client = FakeClient({"Automation Intern": ("end_turn", _result(8, "apply"))})
    posting = ai_analysis.pending_postings(db, 50)[-1]
    assert posting["title"] == "Automation Intern"
    result = ai_analysis.analyze_posting(client, "PROFILE TEXT", posting, model="claude-test", effort="low")
    assert result["model"] == "claude-test"

    request = client.calls[0]
    assert request["model"] == "claude-test"
    assert request["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in request["betas"]
    assert request["output_config"]["effort"] == "low"
    assert request["output_config"]["format"] == {"type": "json_schema", "schema": ai_analysis.ANALYSIS_SCHEMA}
    profile_block = request["system"][1]
    assert "PROFILE TEXT" in profile_block["text"]
    assert profile_block["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in request["messages"][0]


@pytest.mark.parametrize(("stop_reason", "text", "message"), [
    ("max_tokens", "{}", "cut off"),
    ("end_turn", "not json", "not valid JSON"),
])
def test_bad_responses_raise(stop_reason, text, message):
    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(
        create=lambda **_: SimpleNamespace(stop_reason=stop_reason, model="m",
                                           content=[SimpleNamespace(type="text", text=text)]))))
    with pytest.raises(ai_analysis.AnalysisError, match=message):
        ai_analysis.analyze_posting(client, "profile", {"title": "x"})


def test_empty_database_needs_no_client(tmp_path):
    path = tmp_path / "jobs.sqlite3"
    JobStore(path)
    assert ai_analysis.run_analysis(path, "profile") == {"analyzed": [], "errors": []}


def test_cli_analyze_and_list_saved(db, tmp_path, monkeypatch, capsys):
    from job_analyzer import cli

    monkeypatch.setenv("COLUMNS", "200")
    client = FakeClient({
        "Automation Intern": ("end_turn", _result(9, "apply")),
        "Python Developer": ("end_turn", _result(5, "consider")),
        "Senior Architect": ("end_turn", _result(2, "reject", ["Senior role."])),
        "Security Analyst": ("end_turn", _result(7, "consider")),
    })
    monkeypatch.setattr(cli, "STORE_PATH", db)
    monkeypatch.setattr(cli, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(cli, "load_env", lambda: None)
    monkeypatch.setattr(ai_analysis, "_make_client", lambda: (SimpleNamespace(), client))
    (tmp_path / "candidate_profile.example.md").write_text("# Example profile", encoding="utf-8")

    monkeypatch.setattr("sys.argv", ["job-analyzer", "--analyze"])
    cli.main()
    out = capsys.readouterr().out
    assert "fictional candidate_profile.example.md" in out
    assert "Analyzed: 4" in out and "Rejected by profile rules: 1" in out
    assert (tmp_path / "run_logs" / "latest_analysis.md").exists()
    assert "# Example profile" in client.calls[0]["system"][1]["text"]

    monkeypatch.setattr("sys.argv", ["job-analyzer", "--analyze"])
    cli.main()
    assert "No saved postings are waiting for analysis." in capsys.readouterr().out

    monkeypatch.setattr("sys.argv", ["job-analyzer", "--list-saved"])
    cli.main()
    out = capsys.readouterr().out
    assert "Score" in out and "Verdict" in out and "apply" in out


def test_cli_reports_missing_ai_extra(db, tmp_path, monkeypatch, capsys):
    from job_analyzer import cli

    def missing():
        raise ai_analysis.AnalysisError('AI analysis needs the optional "ai" extra: pip install -e ".[ai]"')

    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setattr(cli, "STORE_PATH", db)
    monkeypatch.setattr(cli, "load_env", lambda: None)
    monkeypatch.setattr(ai_analysis, "_make_client", missing)
    monkeypatch.setattr("sys.argv", ["job-analyzer", "--analyze"])
    with pytest.raises(SystemExit) as exit_info:
        cli.main()
    assert exit_info.value.code == 1
    assert 'pip install -e ".[ai]"' in capsys.readouterr().err
