from pathlib import Path

import pytest

from job_analyzer.profile import infer_track, resolve_profile_path, titles_for_track

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = (ROOT / "candidate_profile.example.md").read_text(encoding="utf-8")


def test_ai_titles_from_example():
    assert titles_for_track(EXAMPLE, "ai_automation") == [
        "Junior Automation Engineer", "AI Automation Engineer", "Python Automation Developer", "AI Engineer",
    ]


def test_cyber_titles_from_example():
    assert titles_for_track(EXAMPLE, "cybersecurity") == [
        "Junior Penetration Tester", "Web Application Security Engineer", "Application Security Engineer",
    ]


def test_titles_are_deduplicated_and_notes_dropped():
    md = "- **AI and automation track:** n8n Developer (workflows), N8N developer, AI Engineer. A note, with commas."
    assert titles_for_track(md, "ai_automation") == ["n8n Developer", "AI Engineer"]


def test_missing_track_raises():
    with pytest.raises(ValueError):
        titles_for_track("# empty", "cybersecurity")


def test_unknown_track_raises():
    with pytest.raises(ValueError):
        titles_for_track(EXAMPLE, "marketing")


def test_infer_track():
    assert infer_track("Junior Penetration Tester") == "cybersecurity"
    assert infer_track("Python Automation Developer") == "ai_automation"


def test_resolve_profile_prefers_personal_file(tmp_path):
    (tmp_path / "candidate_profile.example.md").write_text("example")
    assert resolve_profile_path(tmp_path) == (tmp_path / "candidate_profile.example.md", True)
    (tmp_path / "candidate_profile.md").write_text("mine")
    assert resolve_profile_path(tmp_path) == (tmp_path / "candidate_profile.md", False)
