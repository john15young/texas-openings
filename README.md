# Texas Openings

A job board that scrapes ~30 companies' own careers boards, classifies what it
finds, and publishes one filterable page of **entry-level business
intelligence, analytics, strategy, and AI roles** in **Dallas–Fort Worth,
Austin, and Houston**.

Built because the general job sites are noisy and the good roles are scattered
across employers' own boards, which is where postings actually appear first.

```
company list → ATS APIs → title prefilter → classify → SQLite → static page
```

**Six ATS adapters**, because there is no single way to ask a company what jobs
it has open: Greenhouse, Lever, Ashby, SmartRecruiters (REST), Workday (an
undocumented POST endpoint behind every `myworkdayjobs.com` site), Oracle
Recruiting Cloud, and TeamWork Online (HTML, ~8,900 sports jobs). Each exposes
the same `fetch()` / `probe()` interface, so adding a platform is one module.

**A cheap-first classifier.** A title-only keyword pass drops ~98% of postings
before any expensive work happens; what survives gets role-family, seniority,
location-tier and start-timing rules, all driven from `config/taxonomy.yaml`
rather than code. Postings that state no experience level are kept but marked
borderline instead of being guessed at. An optional Claude pass handles the
ambiguous tail.

**State, not a snapshot.** SQLite tracks when each posting was first seen,
marks it closed when it leaves a board rather than deleting it, and merges the
same job appearing on two boards into one row.

Things worth a look if you are reading the code:

- `scripts/explain.py` — a diagnostic that answers "is my filter too strict, or
  is nobody hiring?" It found that two employers had 24 analytics postings in
  Texas and all were genuinely senior — the opposite of the coverage problem I
  assumed I had.
- `src/sources/workday.py` — Workday hides multi-site postings behind "5
  Locations" with no city named, which quietly drops roles from a location
  filter. Resolved against the detail endpoint, but only for postings that
  already passed the title filter.
- `tests/` — four offline suites, including real posting titles captured from
  live boards as regression cases.

---

## What it is for

A personal job board for **entry-level BI, analytics, strategy, and AI roles**
in DFW, Austin, and Houston — across sports, entertainment, retail, consulting,
energy, and Texas corporate HQs.

Two things shape what you see:

- **Location tiers.** Your three metros fill the main list. Everything else —
  San Antonio and the rest of Texas, out-of-state, and remote — is still
  collected but tucked into a collapsed section below, so nothing is lost if
  you widen the search later.
- **Start timing.** Roles are tagged *hiring now* or *2027 start*, the latter
  being new-grad programs and campus pipelines that recruit a year ahead.
  Filter by either.
- **Confidence.** Roles whose postings never state an experience level are
  kept but shown in a separate "maybe" section, so the main list stays clean
  without silently throwing away a possible match.

Also on the board: application deadlines where a posting states one (sortable,
with anything inside 14 days highlighted), duplicate listings merged into one
row, and a footer line naming any source that failed on the last refresh.

### One honest limitation

You chose titles-only scraping, which keeps refreshes fast. The cost is that
deadlines and experience levels can only be read where a board hands over
description text — Greenhouse, Lever, Ashby, SmartRecruiters, and Oracle do;
**Workday does not**. So for AT&T, Chevron, Toyota, Sysco, USAA,
ConocoPhillips and Vistra you will see few deadlines, and more of their roles
will land in the "maybe" section, because the only thing the scraper sees is a
job title. (Dell is on Oracle, so it is unaffected — that API even states a
posting end date outright.)

There is one exception, on by default, because it was costing real Texas
roles. Workday hides multi-site postings behind a bare count — AT&T lists
hundreds of jobs as "5 Locations" with no cities named, so a Dallas role looks
like it is outside Texas. Those postings (and only those, after the title
filter) get resolved against Workday's detail endpoint, which returns the full
location list, the description, and an end date. That is tens of requests per
company, not thousands.

To resolve **every** candidate on Workday boards instead — better accuracy and
far more deadlines, at the cost of a slower refresh — set it per company or
globally:

```yaml
settings:
  resolve_details: true         # all Workday companies
# or on one entry:
  - {name: AT&T, ..., resolve_details: true}
```

Same idea as the finance-desk board that inspired it: scrape each company's
own public careers board, classify what comes back, keep only what's relevant,
and publish one filterable page.

```
company list  ->  ATS APIs  ->  title prefilter  ->  classify  ->  SQLite  ->  static page
```

---

## Quickstart

```bash
pip install -r requirements.txt

# 1. See the site with sample data (no scraping, fictional rows)
python scripts/demo_seed.py
python -m src.render_site
open public/index.html

# 2. Check which company boards are actually live
python scripts/validate_boards.py

# 3. Real run
rm data/openings.db          # drop the demo rows first
python -m src.pipeline
```

`python -m src.pipeline` fetches every enabled company, classifies, writes to
`data/openings.db`, and re-renders `public/index.html`.

---

## The company list, and why some entries are switched off

`config/companies.yaml` has two halves:

- **Active** — boards that were confirmed live and returning jobs. Texas
  employers first (AT&T, Dell, Toyota, Sysco, USAA, Chevron, ConocoPhillips,
  Vistra), then TeamWork Online and the national companies.
- **Unverified, `enabled: false`** — entries that either moved boards or run a
  custom careers site. They are left in place, switched off, with a note on
  what each needs. Fix one, flip it to `enabled: true`, re-validate.

That split is why your first run should come back clean instead of throwing
three dozen errors. Companies migrate between Greenhouse, Lever, Ashby, and
Workday constantly, so re-run the validator whenever a company goes quiet:

```bash
python scripts/validate_boards.py          # report
python scripts/validate_boards.py --fix    # apply working alternate slugs
python scripts/validate_boards.py --only nike,target
```

- **Greenhouse / Lever / Ashby / SmartRecruiters** — the validator tries
  alternate slugs automatically and `--fix` writes the working one back into
  the config.
- **Workday** — can't be guessed. Open the company's careers page and read the
  URL:

  ```
  https://nike.wd1.myworkdayjobs.com/en-US/nike
          └──── host ───────────────┘        └site┘     tenant = "nike"
  ```

  Then fix that entry's `host`, `tenant`, and `site`. Several Workday entries
  ship with `enabled: false` precisely because I could not verify them.

Boards that stay broken cost you nothing — the pipeline logs the failure and
carries on with the rest.

---

## TeamWork Online (the aggregator feed)

Every other source is one company's careers site. **TeamWork Online**
(`source: teamworkonline`) is a job board covering hundreds of teams, leagues,
venues, and agencies, so that one config entry produces postings from many
organizations — and each posting keeps its *hiring team* as the company name.
A Spurs job shows up as "San Antonio Spurs", not as "TeamWork Online".

It works by running keyword searches against the site's own search form and
merging the results:

```yaml
  - name: TeamWork Online
    slug: teamworkonline
    industry: sports
    source: teamworkonline
    career_levels: [98]        # 97 Intern, 98 Entry Level, 99 Manager,
    max_pages: 5               # 100 Director, 101 Senior, 102 Part Time
    queries: [analytics, business intelligence, data analyst, strategy, insights]
```

Add or remove `queries` to widen or narrow the net — results are deduplicated
by job ID, so overlapping searches are free. `max_pages` caps requests per
query (~100 listings a page).

Two things worth knowing:

- **The site labels experience level itself**, and that label is used directly
  instead of guessing from the text — these listings have no description to
  read. An explicitly senior *title* still overrides it, because the labels are
  sometimes wrong ("Assistant Director of Baseball Analytics" tagged Intern).
- **This one is a scraper, not an API.** It reads the HTML of the results page,
  so it will break if the site redesigns. `validate_boards.py` catches that,
  and `tests/test_teamworkonline.py` runs the parser against a saved copy of a
  real page. Requests are spaced 1.5s apart and capped; their robots.txt allows
  this path, but read their Terms of Use before pointing anything heavier at it.

## "Why is the list so short?"

When a company you expect to be hiring shows up with nothing, `explain.py`
tells you whether the filter is too strict or the market is quiet. It fetches
one board and prints every posting with the verdict and the reason, writing
nothing to the database:

```bash
python scripts/explain.py --list              # company slugs
python scripts/explain.py mckesson            # every posting, with verdicts
python scripts/explain.py mckesson --texas    # only Texas-located postings
python scripts/explain.py att --near-miss     # matched the title filter, still dropped
```

The summary at the bottom is the useful part: how many postings that board has
in Texas at all, and how many of those are analytics-shaped. If a company has
40 Texas postings and none are analytics roles, that is an answer — not a bug.
If good titles are being dropped for the wrong reason, the reason line tells
you which rule in `config/taxonomy.yaml` to loosen.

## Adding a company

Find the careers page and look at where "Apply" goes:

| URL contains | `source` | `token` is |
|---|---|---|
| `boards.greenhouse.io/acme` or `job-boards.greenhouse.io/acme` | `greenhouse` | `acme` |
| `jobs.lever.co/acme` | `lever` | `acme` |
| `jobs.ashbyhq.com/acme` | `ashby` | `acme` |
| `jobs.smartrecruiters.com/Acme` | `smartrecruiters` | `Acme` (case matters) |
| `acme.wd1.myworkdayjobs.com/en-US/Site` | `workday` | host/tenant/site, see above |
| `.../hcmUI/CandidateExperience/en/sites/careers/jobs` | `oracle` | host/site_number/site_path, see `src/sources/oracle.py` |
| (not a company — the sports job board) | `teamworkonline` | no token; see above |

```yaml
  - {name: Acme Sports, slug: acmesports, industry: sports,
     source: greenhouse, token: acmesports}
```

`industry` must be one of `sports`, `entertainment`, `retail`, `consulting`,
`ai`, `corporate`, `energy` (add more in `INDUSTRY_LABELS` in
`src/render_site.py` if you want).

**Texas employers still to add.** These run custom career sites rather than a
standard ATS, so each needs a small source module or manual checking: H-E-B,
Frito-Lay/PepsiCo, Charles Schwab, American Airlines, Southwest Airlines,
ExxonMobil (SuccessFactors), Texas Instruments. Same for the consulting firms —
Deloitte, McKinsey, BCG, Bain, Accenture, and ZS all gate their boards.

Companies on Taleo, iCIMS, or a fully custom site need a new module in
`src/sources/` exposing `fetch(company)` and `probe(token)` — copy
`greenhouse.py`, it's 50 lines.

---

## Tuning what counts as in-scope

Everything lives in `config/taxonomy.yaml`; no code changes needed.

- **`role_families`** — ordered list; first title match wins. `title_not_any`
  pushes a title to a later family (that's how "Strategy & Operations Analyst"
  lands in Strategy rather than Data & Analytics). `industry_title_any` adds
  patterns that only apply in one industry — consulting firms post bare
  "Analyst" titles for exactly the generalist roles you want.
- **`seniority`** — senior title patterns are checked first and are absolute.
  Then senior body patterns, then the years-of-experience cap
  (`scope.max_years_experience`, default 3), then positive entry signals.
- **`scope`** — `allowed_seniority: [entry]` and
  `allowed_hire_types: [full_time]`. To add internships back:

  ```yaml
  allowed_hire_types: [full_time, internship]
  ```
- **`locations`** — three tiers checked in order: `target` (your metros),
  `other_texas`, `outside`. First substring match wins, so metro entries must
  stay above the generic Texas ones. To add a metro, add a bucket under
  `target`; to start considering remote work, move the Remote bucket from
  `outside` into `target`.
- **`start_timing.next_cycle_any`** — patterns that mark a posting as a future
  cycle rather than an immediate opening (`2027`, `university recruiting`,
  `analyst development program`, and so on). Everything else is "now".

After any edit, run the tests (all three are fast and need no network):

```bash
python tests/test_classify.py         # keep/drop rules, Texas tiers, timing
python tests/test_board_features.py   # deadlines, merging, confidence
python tests/test_teamworkonline.py   # HTML parser, against a saved page
python tests/test_pipeline_offline.py # full pipeline against a fake board
```

Add your own examples to `KEEP` / `DROP` in `tests/test_classify.py` when you
spot a miscategorized posting — that's the cheapest way to keep quality from
drifting.

### Optional Claude pass

Postings whose title looks right but whose text gives no experience signal are
the hard cases. If `ANTHROPIC_API_KEY` is set and the `anthropic` package is
installed, those get batched (20 at a time) to Claude for a verdict. Without a
key the pipeline runs on rules alone — the key is genuinely optional, and
`--no-claude` skips the pass entirely.

Workday is the main beneficiary: its list API returns no description, so the
rules see only the title.

---

## Deploying to Render

1. Push to GitHub.
2. Render → **New → Blueprint** → pick the repo → Apply. `render.yaml` creates
   one free web service.
3. Optionally set `ANTHROPIC_API_KEY` in the dashboard to enable the Claude
   pass on borderline postings.

The server boots straight away and starts a scrape in a background thread, so
the health check passes immediately rather than waiting on a multi-minute
refresh. Give it a few minutes, then reload.

Two things to know about the free plan:

- **No persistent disk.** SQLite resets on redeploy, so "first seen" and the
  "added this week" filter restart. Uncomment the `disk:` block in
  `render.yaml` (paid instance) and set `OPENINGS_DB=/var/data/openings.db` to
  keep that history.
- **Instances sleep when idle** and boot again on the next visit — which works
  in your favour here, since each cold start triggers a refresh (at most once
  every `REFRESH_MIN_HOURS`, default 6). The board updates roughly whenever you
  come back to it.

Want a fixed daily schedule? Render Cron Jobs are a paid feature. The free
route is any external scheduler (GitHub Actions, cron-job.org) calling:

```bash
curl -X POST https://<your-service>.onrender.com/refresh \
     -H "X-Refresh-Token: <REFRESH_TOKEN from the Render dashboard>"
```

Local alternative: `python -m src.pipeline` on a cron and serve `public/`
anywhere static. Nothing here requires a server; `app.py` exists only so a host
has something to run.

---

## Layout

```
config/companies.yaml    company list + settings      <- edit most
config/taxonomy.yaml     classification rules         <- edit second-most
src/sources/             one module per ATS
src/classify.py          rules + optional Claude pass
src/pipeline.py          orchestration (python -m src.pipeline)
src/store.py             SQLite; first_seen / closed tracking
src/render_site.py       DB -> public/index.html; duplicate merging lives here
templates/index.html     the whole front end, one file
scripts/validate_boards.py
scripts/demo_seed.py
tests/test_classify.py
```

## Notes

- Only **public, unauthenticated** board APIs are used — the same JSON the
  careers page itself loads. Requests are throttled by a small worker pool and
  sent with an identifying user-agent. If you scale the company list up a lot,
  keep `--workers` modest and be prepared for the occasional 429.
- Postings that vanish from a board are marked `closed` rather than deleted,
  and purged after 45 days (`settings.purge_closed_after_days`).
- Classification is keyword-driven and will be wrong sometimes. The footer on
  the site says so; keep that disclaimer if you share the link.
- Check a company's terms of use before adding it, and don't republish full job
  descriptions — the board links out, which is both the polite and the useful
  behavior.
