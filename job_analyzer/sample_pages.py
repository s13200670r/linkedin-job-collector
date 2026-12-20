from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

from .config import ROOT_DIR
from .linkedin import LinkedInBrowser


CAPTURE_JS = r"""() => {
  const clean = el => (el?.innerText || '').trim();
  const unique = (els) => [...new Set(els)].filter(Boolean);
  const visible = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const groups = {
    title: ['h1', '[class*="job-title"]'],
    company: ['[class*="company-name"]', '[class*="companyName"]'],
    top_card: ['[class*="unified-top-card"]', '[class*="job-details-jobs-unified-top-card"]'],
    description: ['[class*="jobs-description"]', '[class*="show-more-less-html"]', '[class*="description__text"]']
  };
  const pageJobTitle = (document.title || '').split('|')[0].trim();
  const allVisible = [...document.querySelectorAll('h1,h2,h3,[role="heading"],span,p,div,section,article,main')].filter(visible);
  const titleNode = allVisible.filter(el => pageJobTitle && clean(el) === pageJobTitle)
    .sort((a,b) => clean(a).length - clean(b).length)[0] || null;
  const aboutNode = allVisible.filter(el => /^about the job$/i.test(clean(el)))
    .sort((a,b) => clean(a).length - clean(b).length)[0] || null;
  let jobRoot = null;
  if (titleNode && aboutNode) {
    let node = titleNode;
    for (let i=0; node && i<12; i++, node=node.parentElement) {
      const text = clean(node);
      if (node.contains(aboutNode) && text.length > 500 && text.length < 40000) { jobRoot = node; break; }
    }
  }
  if (!jobRoot) {
    jobRoot = [...document.querySelectorAll('main,article,section,[role="main"],div')]
      .filter(visible).filter(el => { const t=clean(el).toLowerCase(); return t.length>500 && t.length<30000 && t.includes('about the job'); })
      .sort((a,b) => clean(a).length-clean(b).length)[0] || null;
  }
  const result = {url: location.href, page_title: document.title, expanded: false, sections: {},
    job_root_tag: jobRoot?.tagName.toLowerCase() || null,
    job_root_classes: typeof jobRoot?.className === 'string' ? jobRoot.className : '',
    job_text: clean(jobRoot).slice(0, 20000)};
  const descRoots = unique(groups.description.flatMap(s => [...document.querySelectorAll(s)])).slice(0, 3);
  const candidates = [...document.querySelectorAll('button,[role="button"],a')].filter(el => {
    const label = (el.getAttribute('aria-label') || clean(el)).trim();
    return /more/i.test(label) && (/^(show\s+)?more(?:\s+of\s+the\s+description)?\s*$/i.test(label) || /(?:…|\.\.\.)\s*more/i.test(label));
  });
  const more = candidates.find(el => (jobRoot && jobRoot.contains(el)) || descRoots.some(root => root.contains(el)));
  if (more) { more.click(); result.expanded = true; }
  if (jobRoot) result.job_root_html = jobRoot.outerHTML.slice(0, 30000);
  for (const [name, selectors] of Object.entries(groups)) {
    const nodes = unique(selectors.flatMap(s => [...document.querySelectorAll(s)])).slice(0, 4);
    result.sections[name] = nodes.map(el => ({
      tag: el.tagName.toLowerCase(),
      classes: typeof el.className === 'string' ? el.className : '',
      text: clean(el).slice(0, 5000),
      html: el.outerHTML.slice(0, 12000)
    }));
  }
  return result;
}"""


def capture_samples(query: str, location: str, max_results: int) -> Path:
    limit = min(max(int(max_results), 1), 10)
    params = urlencode({"keywords": query, "location": location})
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    out_dir = ROOT_DIR / "page_samples" / "captures" / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    captures_root = ROOT_DIR / "page_samples" / "captures"
    previously_captured: set[str] = set()
    for index_file in captures_root.glob("*/index.json"):
        try:
            previous_index = json.loads(index_file.read_text(encoding="utf-8"))
            for entry in previous_index.get("samples", []):
                previous_url = entry.get("url", "")
                match = re.search(r"/jobs/view/(\d+)", previous_url)
                if match:
                    previously_captured.add(match.group(1))
        except (OSError, json.JSONDecodeError):
            continue
    samples: list[dict] = []
    skipped_duplicates: list[dict] = []

    with LinkedInBrowser() as browser:
        browser.page.goto(f"https://www.linkedin.com/jobs/search/?{params}", wait_until="domcontentloaded", timeout=45000)
        browser.page.wait_for_timeout(1800)
        browser._ensure_access()
        browser.page.evaluate("""async () => {
          const preferred = ['.scaffold-layout__list', '.jobs-search-results-list', '[role="list"]']
            .flatMap(s => [...document.querySelectorAll(s)]);
          const scrollable = [...document.querySelectorAll('div')]
            .filter(el => el.scrollHeight > el.clientHeight + 150)
            .sort((a,b) => (b.scrollHeight-b.clientHeight) - (a.scrollHeight-a.clientHeight));
          const target = preferred[0] || scrollable[0];
          if (!target) return;
          let previous = -1;
          for (let i=0; i<6; i++) {
            target.scrollTop = target.scrollHeight;
            await new Promise(resolve => setTimeout(resolve, 350));
            if (target.scrollHeight === previous && target.scrollTop + target.clientHeight >= target.scrollHeight) break;
            previous = target.scrollHeight;
          }
        }""")
        anchors = browser.page.locator('a[href*="/jobs/view/"]').evaluate_all(
            "els => els.map(a => ({url:a.href, title:(a.innerText||a.getAttribute('aria-label')||'').trim(), card:(a.closest('li')||a.parentElement)?.outerHTML?.slice(0,7000)||''}))"
        )
        unique: dict[str, dict] = {}
        duplicate_ids_seen: set[str] = set()
        for item in anchors:
            url = re.sub(r"\?.*$", "", item.get("url", ""))
            match = re.search(r"/jobs/view/(\d+)", url)
            if match:
                if match.group(1) in previously_captured:
                    if match.group(1) not in duplicate_ids_seen:
                        skipped_duplicates.append({"url": url, "title": item.get("title") or None})
                        duplicate_ids_seen.add(match.group(1))
                else:
                    unique.setdefault(url, {**item, "url": url})
        for item in list(unique.values())[:limit]:
            browser.page.goto(item["url"], wait_until="domcontentloaded", timeout=45000)
            browser.page.wait_for_timeout(1000)
            browser._ensure_access()
            snapshot = browser.page.evaluate(CAPTURE_JS)
            sample = {
                "search_title": item.get("title") or None,
                "search_card_html": item.get("card", ""),
                **snapshot,
            }
            samples.append(sample)

    for index, sample in enumerate(samples, start=1):
        (out_dir / f"job_{index:02d}.json").write_text(
            json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    (out_dir / "index.json").write_text(json.dumps({
        "query": query, "location": location, "requested_max": limit,
        "captured_count": len(samples), "captured_at": datetime.now(timezone.utc).isoformat(),
        "skipped_duplicate_count": len(skipped_duplicates), "skipped_duplicates": skipped_duplicates,
        "note": "Only job cards and job-detail candidate elements were captured; browser cookies, storage, and the full page were not saved.",
        "samples": [{"file": f"job_{i:02d}.json", "url": s.get("url"), "title": s.get("search_title")} for i, s in enumerate(samples, start=1)]
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_dir


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture limited LinkedIn job HTML snippets for selector review (maximum 10).")
    parser.add_argument("--query", required=True, help="Job title or keywords")
    parser.add_argument("--location", required=True, help="LinkedIn Jobs location")
    parser.add_argument("--max-results", type=int, default=5, help="Maximum sample pages (hard capped at 10)")
    args = parser.parse_args()
    folder = capture_samples(args.query, args.location, args.max_results)
    index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
    print(f"Captured {index['captured_count']} new job page(s); skipped {index['skipped_duplicate_count']} previously captured page(s).")
    print(f"Samples saved in: {folder}")


if __name__ == "__main__":
    main()
