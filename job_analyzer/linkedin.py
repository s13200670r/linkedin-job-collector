from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urlencode

from playwright.sync_api import BrowserContext, Page, TimeoutError as PlaywrightTimeoutError, sync_playwright

# LinkedIn shows 25 results per page, so 4 pages cover about 100 results.
MAX_RESULT_PAGES = 4

# LinkedIn page text that follows the posting itself; anything after these is sidebar or footer content.
DESCRIPTION_END_MARKERS = (
    "About the company", "Set alert for similar jobs", "Similar jobs", "People also viewed",
    "Job search faster with Premium", "More jobs", "Looking for talent?",
)

_CURRENCY = r"(?:(?<![A-Za-z])(?:USD|EUR|GBP|CAD|AUD)(?![A-Za-z])|[$€£])"
# "52 700" (space, no-break space or thin space between thousand groups) is one number; groups must be 3 digits.
_AMOUNT = (r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?![\d.,])|\d[\d.,]*\d(?:\s?[kK](?![A-Za-z]))?|\d(?:\s?[kK](?![A-Za-z]))?")
_MONEY = rf"(?:{_CURRENCY}\s?(?:{_AMOUNT})|(?:{_AMOUNT})\s?(?:{_CURRENCY}|euros?(?![A-Za-z])))"
_PERIOD = r"(?:\s*(?:gross|net)?\s*(?:per|a|/)\s*(?:year|annum|month|hour|yr|mo|hr)\b|\s*(?:annually|monthly|hourly)\b)?"
SALARY_PATTERN = re.compile(rf"{_MONEY}(?:\s*(?:-|–|to)\s*(?:{_MONEY}|{_AMOUNT}))?{_PERIOD}", re.I)
# Words that make an amount look like pay, and words that mark it as something else (funding, budgets, perks).
SALARY_CONTEXT = re.compile(
    r"salar|compensation|remuneration|\bpay\b|\bgross\b|\bbrut|annual|per year|per annum|/\s*year|a year|"
    r"per month|/\s*month|monthly|per hour|/\s*hour|hourly|\bbase\b|\brange\b|\bwage|stipend|\bOTE\b", re.I)
NON_SALARY_CONTEXT = re.compile(
    r"budget|funding|funded|series [a-f]\b|raised|assets|revenue|turnover|valuation|investment|bonus|referral|"
    r"training|learning|development|course|certification|home office|discount|reward|"
    r"ticket|restaurant|meal|voucher|lunch|food|transport|gym|insurance|flex", re.I)
# A pay word right next to the amount ("Salary: €40,000", "€40K - €60K Gross annual") outweighs perk words nearby.
STRONG_SALARY_WORD = re.compile(r"salar|compensation|remuneration|\bgross\b|\bpay\b|\bwage|stipend", re.I)
LARGE_UNIT_AFTER = re.compile(r"^\s*(?:m|mn|mm|million|b|bn|billion)\b", re.I)


def trim_description(text: str) -> str:
    """Cut LinkedIn sidebar/footer text that sometimes follows the posting's own description."""
    cut = len(text)
    for marker in DESCRIPTION_END_MARKERS:
        index = text.find(marker)
        if 0 < index < cut:
            cut = index
    return text[:cut].strip()


def extract_salary(text: str | None) -> str | None:
    """Return the most salary-like amount in a posting, or None when no amount looks like pay."""
    if not text:
        return None
    best: tuple[int, int, str] | None = None
    for match in SALARY_PATTERN.finditer(text):
        start, end = match.span()
        if LARGE_UNIT_AFTER.match(text[end:end + 12]):
            continue  # "$150M Series D", "€60 billion"
        near_before, near_after = text[max(0, start - 40):start], text[end:end + 45]
        adjacent = STRONG_SALARY_WORD.search(text[max(0, start - 20):start]) or STRONG_SALARY_WORD.search(text[end:end + 15])
        if not adjacent and (NON_SALARY_CONTEXT.search(near_before) or NON_SALARY_CONTEXT.search(near_after)):
            continue
        context = text[max(0, start - 60):start] + " " + match.group(0) + " " + text[end:end + 40]
        score = 2 * min(len(SALARY_CONTEXT.findall(context)), 3)
        if score == 0:
            continue  # an amount with no pay wording nearby
        if re.search(r"-|–|\bto\b", match.group(0)):
            score += 1
        if best is None or score > best[0]:
            best = (score, start, match.group(0).strip())
    return best[2] if best else None


class LinkedInAccessError(RuntimeError):
    pass


class LinkedInBrowser:
    """Visible, user-controlled browser session. This adapter does not bypass access controls."""

    def __init__(self, progress_callback=None):
        self._playwright = None
        self._browser = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._progress_callback = progress_callback

    def _progress(self, message: str) -> None:
        if self._progress_callback:
            self._progress_callback(message)

    def __enter__(self) -> "LinkedInBrowser":
        self._progress("Connecting to the shared Chrome tab through the Playwright Extension…")
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.connect_over_cdp(
            "extension://chrome", timeout=120000,
            headers={
                "x-playwright-extension-client-name": "LinkedIn Job Analyzer",
                "x-playwright-extension-tab-group-title": "LinkedIn Job Analyzer",
                "x-playwright-extension-close-tabs-on-disconnect": "false",
            },
        )
        if not self._browser.contexts:
            raise LinkedInAccessError("No Chrome tab was shared with the Playwright Extension.")
        self._context = self._browser.contexts[0]
        self._page = next((p for p in self._context.pages if "linkedin.com" in p.url), None)
        if self._page is None:
            self._page = self._context.new_page()
        self._progress("Connected to Chrome. Checking LinkedIn access…")
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._browser:
            self._browser.close()
        if self._playwright:
            self._playwright.stop()

    @property
    def page(self) -> Page:
        if self._page is None:
            raise RuntimeError("Browser has not been started")
        return self._page

    def _ensure_access(self) -> None:
        url = self.page.url.casefold()
        if "linkedin.com" not in url:
            return
        if any(part in url for part in ("/login", "/checkpoint", "/authwall")):
            raise LinkedInAccessError("LinkedIn needs sign-in or verification. Complete it in your Chrome tab, then rerun the search.")
        page_text = (self.page.title() + " " + self.page.locator("body").inner_text()[:1000]).casefold()
        if any(phrase in page_text for phrase in ("join linkedin", "sign in to linkedin", "verify it's you", "security verification")):
            raise LinkedInAccessError("LinkedIn needs sign-in or verification. Complete it in your Chrome tab, then rerun the search.")
        try:
            self.page.get_by_role("textbox", name=re.compile("search", re.I)).first.wait_for(timeout=1200)
        except PlaywrightTimeoutError:
            if "linkedin.com/jobs" not in url:
                raise LinkedInAccessError("LinkedIn access was not available. The agent will not try to bypass the restriction.")

    def search_jobs(self, job_title: str | None, keywords: list[str], location: str,
                    max_results: int = 10, exclude_job_ids: set[str] | None = None,
                    posted_within: str = "past_24_hours", candidate_pool: int | None = None) -> dict:
        query_parts = [job_title or "", *keywords]
        query = " ".join(part.strip() for part in query_parts if part and part.strip())
        if not query:
            raise ValueError("Provide a job title and/or at least one keyword.")
        if not location.strip():
            raise ValueError("Location is required.")
        limit = min(max(int(max_results), 1), 10)
        # Collect extra unseen cards so postings rejected later (e.g. by language) can be replaced.
        pool = min(max(int(candidate_pool or limit), limit), 30)
        date_ranges = {
            "past_month": "r2592000", "past_week": "r604800",
            "past_24_hours": "r86400", "any": None,
        }
        if posted_within not in date_ranges:
            raise ValueError(f"Unsupported posting date filter: {posted_within}")
        search_params = {"keywords": query}
        if date_ranges[posted_within]:
            search_params["f_TPR"] = date_ranges[posted_within]
        params = urlencode(search_params)
        self._progress(f"Searching LinkedIn Jobs for {query!r} in {location.strip()}…")
        self.page.goto(f"https://www.linkedin.com/jobs/search/?{params}", wait_until="domcontentloaded", timeout=45000)
        self.page.wait_for_timeout(1800)
        self._ensure_access()
        date_label = {"past_month": "Past month", "past_week": "Past week",
                      "past_24_hours": "Past 24 hours", "any": "Any time"}[posted_within]
        self._progress(f"Date posted filter applied: {date_label}.")
        self._progress(f"Opening LinkedIn’s Location filter and selecting {location.strip()}…")
        location_filter = self.page.get_by_role("button", name=re.compile(r"^Location\b", re.I)).first
        try:
            location_filter.wait_for(state="visible", timeout=10000)
            location_filter.click()
        except PlaywrightTimeoutError as exc:
            raise LinkedInAccessError("LinkedIn’s Location filter was not found; no location search was run.") from exc

        # In the saved sample, the filter chip is a role=button with aria-label="Location Spain".
        # Its popup is dynamic, so locate its visible textbox by accessible name first and by
        # the current value second; never depend on generated React IDs.
        location_box = self.page.get_by_role("textbox", name=re.compile("location", re.I)).first
        try:
            location_box.wait_for(state="visible", timeout=2500)
        except PlaywrightTimeoutError:
            location_box = None
            for candidate in self.page.locator("input").all():
                try:
                    if candidate.is_visible() and candidate.get_attribute("componentkey") != "semanticSearchBox":
                        location_box = candidate
                        break
                except Exception:
                    continue
        if location_box is None:
            raise LinkedInAccessError("LinkedIn opened the Location filter but its location textbox was not found.")
        location_box.fill(location.strip().split(",")[0])
        suggestion = self.page.get_by_text(location.strip(), exact=True).last
        try:
            suggestion.wait_for(state="visible", timeout=8000)
        except PlaywrightTimeoutError:
            # Fallback: same requested location, tolerant of case and spacing around commas.
            location_parts = [part.strip() for part in location.split(",") if part.strip()]
            location_pattern = re.compile(r",\s*".join(re.escape(part) for part in location_parts), re.I)
            suggestion = self.page.get_by_text(location_pattern).last
            try:
                suggestion.wait_for(state="visible", timeout=3000)
            except PlaywrightTimeoutError as exc:
                raise LinkedInAccessError(f"LinkedIn did not offer a location suggestion for {location.strip()}.") from exc
        url_before_location = self.page.url
        suggestion.click()
        # Results arrive through JavaScript after the filter changes, so wait for the content itself,
        # not for a page "load" event. Timeouts are upper bounds; each wait returns as soon as it is ready.
        try:
            self.page.wait_for_url(lambda current: current != url_before_location, timeout=10000)
        except PlaywrightTimeoutError:
            self._progress("The page address did not change after choosing the location; continuing.")
        self._progress(f"Location filter applied: {location.strip()}. Waiting for the results list…")
        try:
            outcome = self.page.wait_for_function("""() => {
              if (document.querySelector('[componentkey^="job-card-component-ref-"], [data-job-id], [data-occludable-job-id]')) return 'cards';
              const pageText = document.body?.innerText || '';
              if (/no matching jobs/i.test(pageText) || /(?:^|\\n)\\s*0\\s+results?\\b/i.test(pageText)) return 'empty';
              return false;
            }""", timeout=15000).json_value()
        except PlaywrightTimeoutError:
            outcome = "timeout"
        if outcome == "empty":
            return {"jobs": [], "returned_count": 0, "has_more": False,
                    "collection_diagnostics": {"noMatchingJobs": True},
                    "warnings": ["LinkedIn shows 0 results for this search."]}
        if outcome == "timeout":
            self._progress("No job cards appeared within 15 seconds; reading the page anyway.")
        self._progress("Collecting job cards from the results list before opening any posting…")
        excluded = {str(job_id) for job_id in (exclude_job_ids or set())}
        collect_js = """async ({limit, excludedIds}) => {
          // limit here is the candidate pool size, not the number of postings to save.
          const linkSelector = 'a[href*="/jobs/view/"]';
          const cardSelector = '[componentkey^="job-card-component-ref-"]';
          const itemSelector = `${linkSelector},${cardSelector}`;
          const collected = new Map();
          const excluded = new Set(excludedIds);
          const newCount = () => [...collected.keys()].filter(id => !excluded.has(id)).length;
          let scrollSteps = 0;
          const splitView = location.pathname.includes('/jobs/search-results/');
          const leftEdge = window.innerWidth * 0.55;
          const inResultsColumn = el => {
            const r = el.getBoundingClientRect();
            return r.width > 0 && r.height > 0 && r.left + r.width / 2 < leftEdge;
          };
          const cardFields = card => {
            const lines = [...new Set((card?.innerText || '').split(/\\r?\\n/).map(s => s.trim()).filter(Boolean))];
            return {title: lines[0] || null, company: lines[1] || null, location: lines[2] || null};
          };
          const collectFrom = (root, restrictToLeft) => {
            for (const a of root.querySelectorAll(linkSelector)) {
              if (restrictToLeft && !inResultsColumn(a)) continue;
              const url = new URL(a.href, location.href);
              const id = url.pathname.match(/\\/jobs\\/view\\/(\\d+)/)?.[1];
              if (!id || collected.has(id)) continue;
              const parentCard = a.closest(cardSelector);
              const fields = cardFields(parentCard);
              collected.set(id, {job_id: id, url: `https://www.linkedin.com/jobs/view/${id}/`,
                title: fields.title || (a.innerText || a.getAttribute('aria-label') || '').trim(),
                company: fields.company, location: fields.location});
            }
            for (const card of root.querySelectorAll(cardSelector)) {
              if (restrictToLeft && !inResultsColumn(card)) continue;
              const key = card.getAttribute('componentkey') || '';
              const id = key.match(/^job-card-component-ref-(\\d+)$/)?.[1];
              if (!id || collected.has(id)) continue;
              const fields = cardFields(card);
              collected.set(id, {job_id: id, url: `https://www.linkedin.com/jobs/view/${id}/`, ...fields});
            }
            for (const card of root.querySelectorAll('[data-job-id],[data-occludable-job-id],[data-entity-urn*="jobPosting"]')) {
              if (restrictToLeft && !inResultsColumn(card)) continue;
              const rawId = card.getAttribute('data-job-id') || card.getAttribute('data-occludable-job-id') || card.getAttribute('data-entity-urn') || '';
              const id = rawId.match(/(?:jobPosting:|jobs\\/view\\/)?(\\d{7,})/)?.[1];
              if (!id || collected.has(id)) continue;
              const fields = cardFields(card);
              collected.set(id, {job_id: id, url: `https://www.linkedin.com/jobs/view/${id}/`, ...fields});
            }
          };
          const candidates = [...document.querySelectorAll('div,ul,ol,[role="list"]')]
            .filter(el => {
              const r=el.getBoundingClientRect();
              return r.width > 250 && r.width < window.innerWidth * 0.75 && r.height > window.innerHeight * 0.35 &&
                r.left < leftEdge && el.scrollHeight > el.clientHeight + 60;
            })
            .map(el => ({el, count: el.querySelectorAll(itemSelector).length,
              range: el.scrollHeight - el.clientHeight,
              text: (el.innerText || '').toLowerCase()}))
            .filter(x => x.count > 0)
            .sort((a,b) => b.count - a.count || b.range - a.range);
          const target = candidates[0]?.el || null;
          collectFrom(target || document, splitView);
          if (target) {
            let lastCount = newCount();
            let stagnant = 0;
            for (let step=0; step<30 && newCount()<limit && stagnant<4; step++) {
              target.scrollTop = Math.min(target.scrollHeight, target.scrollTop + Math.max(300, target.clientHeight * 0.8));
              scrollSteps++;
              await new Promise(resolve => setTimeout(resolve, 450));
              collectFrom(target, splitView);
              if (newCount() === lastCount) stagnant++;
              else { stagnant=0; lastCount=newCount(); }
            }
          }
          const resultCount = (document.body?.innerText || '').match(/(?:^|\\n)([\\d,]+)\\s+results\\b/i)?.[1] || null;
          return {
            jobs: [...collected.values()].filter(job => !excluded.has(job.job_id)).slice(0, limit),
            diagnostics: {splitView, resultsListFound: Boolean(target),
              scrollableListFound: Boolean(target && target.scrollHeight > target.clientHeight + 100), scrollSteps,
              cardsObserved: collected.size, displayedResultCount: resultCount,
              previouslySeenCardsObserved: [...collected.keys()].filter(id => excluded.has(id)).length,
              listClasses: typeof target?.className === 'string' ? target.className : ''}
          };
        }"""
        jobs: list[dict] = []
        seen: set[str] = set()
        diagnostics: dict = {}
        pages_visited = 0
        pagination_stop = None
        # The date filter (f_TPR) is part of the search URL, so every results page stays within the requested range.
        while True:
            collection = self.page.evaluate(collect_js, {"limit": pool, "excludedIds": list(excluded)})
            pages_visited += 1
            page_diagnostics = collection.get("diagnostics", {})
            if not diagnostics:
                diagnostics = dict(page_diagnostics)
            else:
                for key in ("scrollSteps", "cardsObserved", "previouslySeenCardsObserved"):
                    diagnostics[key] = diagnostics.get(key, 0) + page_diagnostics.get(key, 0)
            for item in collection.get("jobs", []):
                url = re.sub(r"\?.*$", "", item.get("url", ""))
                match = re.search(r"/jobs/view/(\d+)", url)
                if not match or url in seen or len(jobs) >= pool:
                    continue
                seen.add(url)
                jobs.append({"job_id": match.group(1), "url": url, "title": item.get("title") or None,
                             "company": item.get("company") or None, "location": item.get("location") or None})
            if len(jobs) >= pool:
                break
            if pages_visited >= MAX_RESULT_PAGES:
                pagination_stop = f"page limit reached ({MAX_RESULT_PAGES} pages)"
                break
            self._progress(f"Found {len(jobs)} unseen card(s) so far; opening results page {pages_visited + 1}…")
            pagination_stop = self._open_next_results_page(pages_visited)
            if pagination_stop:
                break
        if pagination_stop == "no next-page control found":
            shown = re.sub(r"\D", "", str(diagnostics.get("displayedResultCount") or ""))
            if shown and int(shown) <= (diagnostics.get("cardsObserved") or 0):
                # Every result LinkedIn reported was read, so there simply is no further page.
                pagination_stop = "only one page of results" if pages_visited == 1 else "last results page reached"
        diagnostics["pagesVisited"] = pages_visited
        diagnostics["paginationStop"] = pagination_stop
        self._progress(
            f"Search finished: {len(jobs)} unseen candidate card(s) for {limit} posting(s) requested; "
            f"split view: {diagnostics.get('splitView', False)}, results list found: {diagnostics.get('resultsListFound', False)}, "
            f"scrollable: {diagnostics.get('scrollableListFound', False)}, "
            f"scroll steps: {diagnostics.get('scrollSteps', 0)}, pages visited: {pages_visited}, "
            f"distinct cards observed: {diagnostics.get('cardsObserved', len(jobs))}, "
            f"LinkedIn's displayed result count: {diagnostics.get('displayedResultCount') or 'not found'}."
        )
        warnings = []
        if not jobs:
            if str(diagnostics.get("displayedResultCount") or "").strip() == "0":
                warnings.append("LinkedIn shows 0 results for this search.")
            elif diagnostics.get("previouslySeenCardsObserved", 0):
                warnings.append("The visible postings were already collected; no unseen postings were found within the bounded results-list scan.")
            else:
                warnings.append("No accessible job cards were found; LinkedIn may have changed its page layout or returned no results.")
        elif len(jobs) < limit:
            warnings.append(
                f"Only {len(jobs)} new posting(s) were found after scanning {pages_visited} results page(s) "
                f"({pagination_stop or 'no further pages'})."
            )
        return {"jobs": jobs, "returned_count": len(jobs),
                "has_more": diagnostics.get("cardsObserved", len(jobs)) > len(jobs),
                "collection_diagnostics": diagnostics, "warnings": warnings}

    def _open_next_results_page(self, current_page: int) -> str | None:
        """Click LinkedIn's own pagination control. Returns None on success, otherwise why it stopped."""
        button = self.page.locator(f'button[aria-label="Page {current_page + 1}"]')
        if button.count() == 0:
            button = self.page.locator('[data-testid="pagination-controls-next-button-visible"]')
        if button.count() == 0:
            return "no next-page control found"
        button = button.first
        if button.is_disabled():
            return "next-page control is disabled"
        first_card = self.page.evaluate(
            "() => document.querySelector('[componentkey^=\"job-card-component-ref-\"]')?.getAttribute('componentkey') || null"
        )
        button.scroll_into_view_if_needed(timeout=5000)
        button.click(timeout=5000)
        # Content-based wait: the page is ready once the first card differs from the previous page's first card.
        try:
            self.page.wait_for_function("""(previous) => {
              const current = document.querySelector('[componentkey^="job-card-component-ref-"]')?.getAttribute('componentkey') || null;
              return current !== null && current !== previous;
            }""", arg=first_card, timeout=15000)
        except PlaywrightTimeoutError:
            return f"cards did not change within 15 seconds after opening page {current_page + 1}"
        return None

    def get_job_details(self, url: str, job_id: str | None = None) -> dict:
        if not url.startswith("https://www.linkedin.com/jobs/view/"):
            raise ValueError("Only LinkedIn job URLs returned by search can be opened.")
        self._progress(f"Opening job page {job_id or url.rsplit('/', 2)[-2]}…")
        self.page.goto(url, wait_until="domcontentloaded", timeout=45000)
        self.page.wait_for_timeout(1200)
        self._ensure_access()
        more_clicked = self.page.evaluate("""() => {
          const visible = el => { const r=el.getBoundingClientRect(); return r.width>0 && r.height>0; };
          const buttons = [...document.querySelectorAll('button,[role="button"],a')].filter(visible);
          const more = buttons.find(el => {
            const label = (el.getAttribute('aria-label') || el.innerText || '').trim();
            return /^(?:…|\\.\\.\\.)\\s*more$/i.test(label) || /^show more$/i.test(label);
          });
          if (!more) return false;
          more.click();
          return true;
        }""")
        if more_clicked:
            self._progress("Expanded the job description with its More button; reading the full visible posting…")
            self.page.wait_for_timeout(250)
        data = self.page.evaluate(r"""() => {
          const text = el => (el?.innerText || '').trim();
          const titleFromPage = (document.title || '').split('|')[0].trim();
          const companyFromTitle = (document.title || '').split('|').map(s => s.trim());
          const descriptionSelector = [
            '.jobs-description__content', '.jobs-description-content__text',
            '.show-more-less-html__markup', '[class*="description__text"]',
            '[data-testid="expandable-text-box"]'
          ];
          let description = '';
          for (const selector of descriptionSelector) {
            const el = document.querySelector(selector);
            if (el && text(el).length > description.length) description = text(el);
          }
          // Collapse runs of spaces so titles like "Treatment  & Closed" still match the page text.
          const body = (document.body?.innerText || '').replace(/[ \t\u00a0]+/g, ' ');
          const companyLink = [...document.querySelectorAll('a[aria-label]')].find(a => /^company,/i.test(a.getAttribute('aria-label') || ''));
          const companyAria = companyLink?.getAttribute('aria-label') || '';
          const company = companyAria.match(/^Company,\s*(.*?)\.?$/i)?.[1] || companyFromTitle[1] || '';
          const title = (text(document.querySelector('h1')) || titleFromPage).replace(/\s+/g, ' ').trim();
          const titleIndex = title ? body.indexOf(title) : -1;
          const aboutIndex = body.toLowerCase().indexOf('about the job');
          let headerText = titleIndex >= 0 ? body.slice(titleIndex, aboutIndex > titleIndex ? aboutIndex : titleIndex + 1800) : '';
          if (!headerText && aboutIndex > 0) {
            // Fallback: the top card sits just before "About the job" even when the title text differs slightly.
            headerText = body.slice(Math.max(0, aboutIndex - 900), aboutIndex);
          }
          const headerLines = headerText.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
          let location = '';
          let datePosted = '';
          const timeAgo = /\b\d+\s+(?:minute|hour|day|week|month)s?\s+ago\b/i;
          const candidateLines = titleIndex >= 0 ? headerLines.slice(1, 8) : headerLines;
          const locationLine = candidateLines.find(line => line.includes('·') && timeAgo.test(line))
            || candidateLines.find(line => line.includes('·') && !/^promoted/i.test(line));
          for (const line of locationLine ? [locationLine] : []) {
            if (line.includes('·')) {
              const parts = line.split('·').map(s => s.trim());
              location = parts[0] || '';
              datePosted = parts.find(part => /\b\d+\s+(?:hour|day|week|month)s?\s+ago\b/i.test(part)) || '';
              break;
            }
          }
          const descriptionStart = aboutIndex >= 0 ? aboutIndex : -1;
          // The posting ends at the first sidebar/footer marker after "About the job", not 30,000 characters later.
          const endMarkers = ['about the company', 'set alert for similar jobs', 'similar jobs', 'people also viewed',
                              'job search faster with premium', 'more jobs'];
          const lowerBody = body.toLowerCase();
          const ends = descriptionStart >= 0
            ? endMarkers.map(m => lowerBody.indexOf(m, descriptionStart + 13)).filter(i => i > descriptionStart) : [];
          const descriptionEnd = ends.length ? Math.min(...ends) : descriptionStart + 30000;
          const bodyDescription = descriptionStart >= 0 ? body.slice(descriptionStart + 'about the job'.length, descriptionEnd).trim() : '';
          if (bodyDescription.length > description.length) description = bodyDescription;
          return {
            title,
            company, location, description,
            header_text: headerText, date_posted: datePosted, body_excerpt: body.slice(0, 9000)
          };
        }""")
        description = trim_description(data.get("description") or "")
        requirements = [line.strip(" •\t-") for line in description.splitlines() if len(line.strip()) > 35]
        requirements = requirements[:40]
        salary = extract_salary(description)
        workplace = None
        header_folded = (data.get("header_text") or "").casefold()
        for kind in ("Remote", "Hybrid", "On-site", "Onsite"):
            if re.search(rf"\b{re.escape(kind.casefold())}\b", header_folded):
                workplace = "On-site" if kind == "Onsite" else kind
                break
        employment_type = None
        for kind in ("Full-time", "Part-time", "Contract", "Temporary", "Internship", "Volunteer", "Other"):
            if re.search(rf"\b{re.escape(kind.casefold())}\b", header_folded):
                employment_type = kind
                break
        self._progress("Job details extracted; preparing structured fields for analysis.")
        return {
            "job_id": job_id, "url": url, "title": data.get("title") or None,
            "company": data.get("company") or None,
            "location": (data.get("location") or "")[:300] or None,
            "workplace_type": workplace, "employment_type": employment_type,
            "date_posted": data.get("date_posted") or None, "description": description[:30000] or None,
            "requirements": requirements, "skills": [], "salary": salary,
            "source": "LinkedIn Jobs", "collected_at": datetime.now(timezone.utc).isoformat(),
            "field_confidence": {"title": "medium" if data.get("title") else "missing",
                "company": "medium" if data.get("company") else "missing",
                "description": "medium" if description else "missing",
                "salary": "medium" if salary else "missing"},
            "warnings": [] if description else ["The visible job description could not be separated from the page text."]
        }
