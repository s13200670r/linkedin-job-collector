from __future__ import annotations

import re
from pathlib import Path


TRACK_TERMS = {
    "ai_automation": ("ai", "automation", "python", "n8n", "fastapi", "llm", "machine learning"),
    "cybersecurity": ("cybersecurity", "security", "penetration", "application security", "bug bounty", "vulnerability"),
}


def infer_track(query: str) -> str | None:
    text = query.casefold()
    scores = {track: sum(term in text for term in terms) for track, terms in TRACK_TERMS.items()}
    if scores["ai_automation"] == scores["cybersecurity"]:
        return None
    return max(scores, key=scores.get)


def _sections(markdown: str) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    title = ""
    body: list[str] = []
    for line in markdown.splitlines():
        if line.startswith("## ") or line.startswith("### "):
            if title:
                result.append((title, "\n".join(body).strip()))
            title, body = line.lstrip("# ").strip(), []
        else:
            body.append(line)
    if title:
        result.append((title, "\n".join(body).strip()))
    return result


PROFILE_FILE = "candidate_profile.md"
EXAMPLE_PROFILE_FILE = "candidate_profile.example.md"


def resolve_profile_path(root: Path) -> tuple[Path, bool]:
    """Return the profile to use and whether it is the fictional example.

    The personal ``candidate_profile.md`` (ignored by Git) wins; without it the
    committed ``candidate_profile.example.md`` is used.
    """
    personal = root / PROFILE_FILE
    if personal.exists():
        return personal, False
    return root / EXAMPLE_PROFILE_FILE, True


def load_profile(path: Path) -> str:
    if not path.exists():
        raise FileNotFoundError(f"Candidate profile not found: {path}")
    return path.read_text(encoding="utf-8")


def default_title_for_track(markdown: str, track: str) -> str:
    headings = {
        "ai_automation": "AI and automation track",
        "cybersecurity": "Cybersecurity track",
    }
    heading = headings.get(track)
    if not heading:
        raise ValueError(f"Unsupported candidate track: {track}")
    pattern = rf"(?m)^- \*\*{re.escape(heading)}:\*\*\s*(.+)$"
    match = re.search(pattern, markdown)
    if not match:
        raise ValueError(f"Could not find the {heading} roles in the candidate profile")
    first_title = match.group(1).split(",", 1)[0].strip()
    if not first_title:
        raise ValueError(f"No default job title is listed for {heading}")
    return first_title


def titles_for_track(markdown: str, track: str) -> list[str]:
    """All target titles listed for a track, in profile order, without duplicates."""
    headings = {
        "ai_automation": "AI and automation track",
        "cybersecurity": "Cybersecurity track",
    }
    heading = headings.get(track)
    if not heading:
        raise ValueError(f"Unsupported candidate track: {track}")
    match = re.search(rf"(?m)^- \*\*{re.escape(heading)}:\*\*\s*(.+)$", markdown)
    if not match:
        raise ValueError(f"Could not find the {heading} roles in the candidate profile")
    # Only the role list: drop any note sentence after the first ". " on the same line.
    roles_text = re.split(r"\.\s", match.group(1), maxsplit=1)[0]
    titles: list[str] = []
    for title in roles_text.split(","):
        # Bracketed notes such as "(simple workflow/process automation)" are not part of the search title.
        title = re.sub(r"\s*\([^)]*\)", "", title).strip().rstrip(".").strip()
        if title and title.casefold() not in {t.casefold() for t in titles}:
            titles.append(title)
    if not titles:
        raise ValueError(f"No job titles are listed for {heading}")
    return titles


def profile_for_track(markdown: str, track: str) -> str:
    if track not in TRACK_TERMS:
        raise ValueError(f"Unsupported candidate track: {track}")
    tokens = TRACK_TERMS[track]
    selected: list[str] = []
    for heading, body in _sections(markdown):
        h = heading.casefold()
        b = body.casefold()
        if any(key in h for key in ("location and work", "job-fit priorities", "languages", "profile completeness")):
            selected.append(f"## {heading}\n{body}")
        elif heading == "Target roles":
            lines = [line for line in body.splitlines() if any(token in line.casefold() for token in tokens)]
            selected.append(f"## {heading}\n" + "\n".join(lines))
        elif heading == "Professional summary":
            selected.append(f"## {heading}\n{body}")
        elif heading == "Experience":
            continue
        elif heading in ("AI, automation, and software", "Cybersecurity and web application security"):
            relevant = (track == "ai_automation" and heading.startswith("AI,")) or (
                track == "cybersecurity" and heading.startswith("Cybersecurity")
            )
            if relevant:
                selected.append(f"### {heading}\n{body}")
        elif heading in ("Education and certifications", "Projects and portfolio", "Guidance for job analysis"):
            selected.append(f"## {heading}\n{body}")

    # Keep only experience entries whose headings match the selected track.
    experience_match = re.search(r"(?ms)^## Experience\s*\n(.*?)(?=^## )", markdown)
    if experience_match:
        entries = re.split(r"(?m)(?=^### )", experience_match.group(1).strip())
        filtered = []
        for entry in entries:
            if not entry.strip():
                continue
            haystack = entry.casefold()
            ai_entry = any(term in haystack for term in ("automation", "n8n", "ai chatbot", "machine learning", "web scraping", "trading bot", "antenna"))
            cyber_entry = any(term in haystack for term in ("security", "bug bounty", "vulnerability"))
            if (track == "ai_automation" and ai_entry) or (track == "cybersecurity" and cyber_entry):
                filtered.append(entry)
        if filtered:
            selected.insert(3, "## Relevant experience\n" + "\n".join(filtered))
    return "\n\n".join(selected)
