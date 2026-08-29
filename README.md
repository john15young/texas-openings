# Texas Openings

I graduate in May 2027 and want to start my career in Texas — entry-level
analytics, business intelligence, or strategy, in Dallas–Fort Worth, Austin, or
Houston, ideally in sports, entertainment, retail, consulting, or energy.

Finding those roles meant checking thirty companies' careers pages by hand,
every week, and reading past a hundred senior postings to find one I could
apply to. So I built this instead.

It reads those careers pages daily, throws out the 98% that don't fit, and
publishes what's left as one filterable page.

https://texas-openings.onrender.com
<img width="1103" height="793" alt="Screenshot 2026-08-28 at 11 25 10 PM" src="https://github.com/user-attachments/assets/d2691cc0-04d3-490d-9590-c42e94cf1e15" />


## Why not just use LinkedIn

Because jobs appear on a company's own careers page first, and because
searching "analyst" in Dallas returns senior roles, contract roles, and
insurance sales. I wanted one page answering one question: *what could a
graduating senior actually apply to in Texas this week?*

The filters are narrow on purpose. But none of it is hardcoded — which
companies to watch and what counts as a match are two config files, so pointing
this at different cities, industries, or experience levels is an edit, not a
rewrite.

## How it works

```
company list → careers APIs → title filter → classify → database → web page
```

1. **Fetch.** Each company's careers board has a public API behind it. There
   are six different kinds, so there are six adapters.
2. **Filter cheaply.** A keyword pass on the title alone discards almost
   everything before any slow work happens.
3. **Classify.** What survives gets sorted by role type, experience level,
   location, and whether it's hiring now or a 2027 new-grad program.
4. **Remember.** A small database tracks when each posting first appeared, and
   marks it closed when it disappears rather than deleting it — so the page can
   show what's new this week.
5. **Publish.** One self-contained HTML page, filterable in the browser.

## Running it

```bash
pip install -r requirements.txt
python scripts/validate_boards.py    # check which company boards are live
python -m src.pipeline               # scrape, classify, build the page
open public/index.html
```

Deploy: push to GitHub, then Render → **New → Blueprint** → pick the repo →
Apply. `render.yaml` handles the rest. The server boots immediately and scrapes
in the background, and refreshes itself when you visit after an idle spell.

## Worth a look, if you're reading the code

- **`src/sources/`** — six job-board adapters behind one interface. Greenhouse,
  Lever, Ashby and SmartRecruiters are ordinary REST. Workday is an
  undocumented endpoint behind every `myworkdayjobs.com` site. Oracle
  Recruiting Cloud is a third shape. TeamWork Online is HTML parsing across
  ~8,900 sports jobs.
- **`scripts/explain.py`** — a diagnostic that answers "is my filter too
  strict, or is nobody hiring?" It proved me wrong: I'd assumed the short
  results meant poor coverage, and it showed that two employers had 24
  analytics postings in Texas and every one was genuinely senior.
- **`src/sources/workday.py`** — Workday hides multi-office postings behind
  "5 Locations" with no city named, which silently drops them from a location
  filter. Resolved against a detail endpoint, but only for postings that
  already passed the title filter.
- **`tests/`** — four suites that run offline, including real job titles
  captured from live boards as regression cases.

## Tuning it

Two config files, no code:

- **`config/companies.yaml`** — which companies to watch. Live entries at the
  top, unverified ones switched off at the bottom with notes on what each
  needs.
- **`config/taxonomy.yaml`** — what counts as a match. Role families, seniority
  rules, location tiers, start timing. Every rule is commented.

After changing either, `python tests/test_classify.py` tells you if you broke
something. Add your own examples to the keep/drop lists there when you spot a
posting classified wrong — cheapest way to keep quality from drifting.

## Limitations

- **Classification is keyword-based** and gets titles wrong sometimes. Roles
  whose experience level isn't stated are kept but flagged, not guessed at.
- **Boards move.** Companies migrate between platforms without warning; three
  broke during the first week. `validate_boards.py` finds them, and the page
  footer names any source that failed on the last refresh.
- **Coverage is finite.** Employers on custom career sites (H-E-B, Charles
  Schwab, most consulting firms) aren't included yet — each needs its own
  adapter.

Not affiliated with any company listed. Always apply on the company's own
posting; treat it as the authority on requirements and deadlines.

MIT licensed.
