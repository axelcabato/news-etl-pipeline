# Design Decisions

A record of the choices behind this project and the reasoning for them. Bug fixes
live in the git history; this file covers decisions where a real alternative existed.

Each entry states the problem, the options available, what was chosen, and why.

---

## Project scope

**This pipeline is built to demonstrate and to learn from. It is not built to serve
users, meet an availability target, or handle production traffic.**

That frame decides several entries below, so it is stated once here rather than
re-argued in each.

**Out of scope:** uptime, horizontal scale, and recurring operating cost. The
project runs locally because hosting it on an always-on server would cost money
every month for a property no reviewer observes — anyone evaluating this clones the
repository and runs it themselves. Choosing not to pay for that is a decision, not
an omission.

**In scope:** correctness. Data that is wrong, logs that misreport what happened, or
behavior that contradicts what the code claims are defects regardless of the
project's purpose. Scope explains what was not built; it does not excuse what was
built incorrectly.

---

## 1. Dependency pinning strategy

**Status:** Decided and implemented, Dec 21, 2026

### Problem

Unpinned dependencies have broken this project three times:

1. **July 2026** — `newsdataapi` was unpinned. A rebuild installed a newer version
   in which `latest_api()` no longer accepted the `from_date` argument. Every ETL
   run failed with a `TypeError`.
2. **Sep 14, 2026** — `dashboard/requirements.txt` pinned `streamlit==1.31.0` but
   left `plotly` unpinned, so a rebuild installed Plotly 7.0.0. Streamlit renders
   figures using a plotly.js bundled in its own frontend, and the two-year gap
   between the figure spec and the renderer caused the log-level pie chart to draw
   equal slices (50/50) instead of the real 83/17 distribution.
3. **Oct 19, 2026** — `pyarrow`, a *transitive* dependency pulled in by Streamlit and
   listed nowhere in `requirements.txt`, resolved to a version requiring NumPy 2.0.
   Streamlit 1.31.0 constrains NumPy to `<2`. The container entered a crash loop with
   `ImportError: pyarrow requires NumPy 2.0 or newer, found 1.26.4`.

The third incident is the important one. By then all four *direct* dependencies were
pinned, and the build still broke — because the tree beneath them kept moving. The
same `requirements.txt` produced a working image two weeks earlier only because
Docker had cached the pip layer; once that cache expired, pip resolved differently.

### Options

**A. Pin direct dependencies only** (current approach)

- Small, readable file — five lines
- Does not prevent transitive drift; incident 3 happened under this approach
- Each new break is fixed reactively by adding another pin

**B. Lock the full tree** (`pip freeze > requirements.txt`)

- Builds become genuinely reproducible — every version fixed
- File grows to ~45 packages, most never chosen deliberately
- Security updates require regenerating the lock rather than arriving automatically
- Standard practice in production systems

**C. Use a dependency manager with a lockfile** (Poetry, pip-tools, uv)

- Separates "what I asked for" from "what was resolved" — two files, both explicit
- Industry standard on newer projects
- Adds a tool and a workflow to learn

### Decision

**C — generate a lock file with `uv`.** Keep the five chosen packages in
`requirements.in`, and generate the full pinned list with:

```bash
uv pip compile requirements.in -o requirements.txt \
    --python-version 3.12 --python-platform linux
```

The platform flags matter: resolution must target the container's Linux image rather
than the Windows host. The Dockerfile is unchanged — the generated file is an
ordinary pip requirements file, so the image still runs `pip install -r
requirements.txt`. `uv` is a local tool, run when dependencies change, and never
enters the build.

**Status of implementation:** decided Nov 7, 2026, not yet implemented. The project
remains on approach A until the lock file is generated and a rebuild is verified.

**Why:** C is low-cost and low-effort to implement, and its benefits are within
reach regardless of how significant they turn out to be. It locks everything the way
B does, but keeps the five packages actually chosen in a separate file, so the
intent behind the dependency list stays visible instead of being buried among the
forty-odd packages that came along with them. The extra cost over B is installing
one tool and learning one command — and it is a command that gets reused every time
a dependency changes, rather than hand-editing a long generated file.

Rejected A because it is the option that accepts recurring breakage: each incident
gets patched reactively after it has already cost a working session, and incident 3
happened under A with every direct dependency already pinned. Rejected Poetry
because restructuring the project around `pyproject.toml` is days of work for the
same lock file.

---

## 2. Handling the 12-hour gap between publication and ingestion

**Status:** Decided

### Problem

Every article in the database shows a gap of 12.00–12.02 hours between `created_at`
and `published_at`, uniform across every batch since July 2026 and across every time
of day, including a scheduled run that executed at `00:00:02` UTC.

The cause was investigated on Oct 27, 2026 and traced to **NewsData.io's free tier,
which delays article access by 12 hours**. The newest article the free plan will
serve is one published roughly 12 hours earlier, so `pubDate` tracks request time
minus 12 hours. A raw API record confirmed this: requested at `22:43:40` UTC, it
reported `pubDate: 10:43:00` — exactly 12 hours earlier, matching to the minute —
alongside a `fetched_at` crawler timestamp of `15:00:48` sitting independently
between publication and delivery.

The key point: **the delay affects which articles are received, not the accuracy of
their timestamps.** `published_at` is correct. Nothing is corrupted.

This also explains an anomaly noticed earlier — all ten articles in a batch claim
publication times within about five seconds of each other. They sit at the boundary
of the delayed window rather than having been published simultaneously.

### Options

**A. Document the delay; change no code**

- `published_at` stays accurate
- The gap remains visible to anyone reading the data

**B. Surface the constraint in the dashboard**

- A viewer seeing 12-hour-old articles understands why
- Small addition, no data change

**C. Shift stored values forward by 12 hours, and document the shift**

- Timestamps would appear current
- The shifted value describes nothing real — not publication time, not ingestion time
- Breaks silently if the plan tier changes and the delay disappears
- Replaces a correct value with an inferred one

**D. Store the API's `fetched_at` field as an additional column**

- Enables measuring the full latency chain: published → crawled → ingested
- A column this project would never query

### Decision

**A and B.** Keep `published_at` exactly as the API reports it, and note the
free-tier delay where a reader would otherwise be confused by it.

**Why:** The data is already correct, so there is nothing to fix. Shifting the values
would mean taking an accurate timestamp and making it wrong just so a number on a
dashboard looked fresher, and it would break silently if the plan tier ever changed.
Disclosure costs nothing and keeps the data honest.

---

## 3. Grouping the ingestion chart by `created_at` rather than `published_at`

**Status:** Decided

### Problem

The "Daily Article Ingestion" chart groups articles by `published_at` — when the news
outlet published the story — while its title claims to show ingestion. Because the
free tier delays content by 12 hours (see entry 2), any pipeline run between 00:00
and 12:00 UTC produces articles whose `published_at` falls on the previous calendar
day, splitting a single run across two dates on the chart.

### Options

**A. Group by `published_at`** — describes the source material: when the news was
published.

**B. Group by `created_at`** — describes the pipeline: when a run executed and how
much it moved.

### Decision

**B — group by `created_at`.** The existing title, "Daily Article Ingestion", becomes
accurate as a result and needs no change.

**Why:** A pipeline is a series of steps that extracts data from a source and lands it
in storage, transforming it along the way. When the pipeline fires, it ingests the
source data and does everything else. So grouping by ingestion date feels more
accurate to what this project is: it shows viewers the metric around the project's
focus, rather than a metric about something that isn't — the per-article publication
date. That holds regardless of the free-tier delay; even if publication dates were
real-time, the chart would still be measuring a property of the source material
rather than the behavior of the system built around it.

---

## 4. Storing `published_at` as `timestamptz` rather than `text`

**Status:** Decided

### Problem

`articles.published_at` is a `text` column. The API's `pubDate` string is written
straight into it with no parsing (`etl.py` line 132), which was not a considered
choice — the API returns a string and it was passed through.

Two consequences follow from the type:

**Date operations require string tricks.** Incremental loading compares two values
with `>`, which works only because ISO-8601 dates happen to sort correctly as text.
That is a property of the format, not something the database understands or
enforces. Elsewhere the code slices the value with `latest_date[:10]` to extract a
date. Both work; neither is the database doing date arithmetic.

**Anyone querying the data inherits the problem.** A `text` column must be cast
before any date function applies to it, so a question as ordinary as "how many
articles in the last seven days" requires knowing to convert first.

Separately, the API reports `pubDateTZ: "UTC"` alongside every timestamp, and that
information is currently discarded.

### Options

**A. Leave it as `text`**

- No migration, no code changes
- String comparison continues to work while the API's format holds
- Would fail silently, not loudly, if that format ever changed

**B. Convert to `timestamp`**

- Real date arithmetic, sorting and interval filtering in SQL
- Discards the timezone the API supplies

**C. Convert to `timestamptz`**

- Same date handling as B
- Preserves the UTC offset the API already reports

### Decision

**C — convert to `timestamptz`.**

```sql
ALTER TABLE articles ALTER COLUMN published_at TYPE timestamptz
  USING published_at::timestamptz;
```

**Status of implementation:** decided Dec 1, 2026, not yet implemented. The column
remains `text` until the migration runs and the dependent code is updated.

**Why:** Storing it as text was never a decision — it was what happened, without
awareness of the implications. Having understood them, the end user is the deciding
consideration: someone looking through this data, whether another person or a
potential employer, should be able to use ordinary SQL rather than string tricks
that require knowing more to pull off. Making the data easier to work with is worth
a short migration.

The friction argument points the same way. `>` on strings is legitimate in general,
and there are good reasons the operator exists, but here it only works in
combination with string tricks that exist to compensate for the column's type.
Converting removes the need for the workaround instead of maintaining it.

`timestamptz` over `timestamp` because the API states the timezone is UTC, and
there is no reason to discard information that is already being handed over.

---

## 5. Filtering incrementally on the client rather than at the API

**Status:** Decided — Documents existing behavior, identified in retrospect

### Problem

Incremental loading means fetching only what has arrived since the last run. The
usual way is to ask the API for it: send a date parameter, receive only newer
articles, do no filtering yourself.

**The free tier's `latest` endpoint accepts no date parameter.** Date filtering
lives on the paid archive endpoint. So the pipeline fetches whatever `latest`
returns and discards the older entries in Python (`etl.py` lines 250-265).

This was *not* chosen over an available alternative — the alternative costs money. A
vestige of the original intent remains at line 208, where `from_date_str` is
computed and then never sent with the request.

### The limitation that cannot be engineered away

**If this pipeline stops running for any reason, every article published during the
outage is permanently unreachable to it.**

Not merely un-fetched — unreachable. The endpoint serves only what is current. There
is no request that asks for last Tuesday, so no amount of retry logic, scheduling or
local code recovers that window. A down pipeline is a hole in the data.

This is a real limitation rather than a niche one. There is always a non-zero chance
that something inside or outside your control affects a pipeline's operation, and
some businesses depend on pipelines not going down, or not going down for long.

**Fixing it requires the paid archive endpoint.** Nothing in this codebase can.

### What client-side filtering otherwise costs

- **API quota is spent regardless.** A credit is consumed when the call is made,
  before any filtering happens. Running twice in an hour spends a second credit to
  fetch ten articles already held.
- **It does not scale.** Acceptable while "latest" means ten articles; fetching
  thousands to keep three moves work from the vendor's infrastructure onto this one.
- **Correctness sits here.** The API guarantees nothing about duplicates, so the
  filter has to be right.

### Two layers, and whether both are needed

Deduplication happens twice: the client-side filter, and `ON CONFLICT (id) DO
UPDATE` at insertion (`etl.py` line 150).

**The database constraint is the actual guarantee** — duplicates are impossible
regardless of what the filter does. **The filter is an optimization.** Deleting it
would leave correctness unchanged, with less code.

### Decision

> **Keep client-side filtering, and keep both deduplication layers.**

**Why:** the filter avoids pointless database writes and keeps the logs readable for
whoever reviews them, including other humans. For an optimization, there is no large
downside to weigh against that.

It stays **unless one of three things is shown**:

1. it significantly impacts performance;
2. keeping it is a choice most developers would not make;
3. making it work properly starts costing money.

> **If the paid tier were available: switch to server-side filtering.**

It decreases the workload on this side and leaves fewer places to make an error —
the remaining responsibility would be constructing the request correctly and getting
what was asked for the first time.

---

## 6. Keeping `@daily` on a pipeline that runs locally

**Status:** Decided — Documents existing behavior, identified in retrospect

### Problem

The DAG declares `schedule_interval='@daily'` with a `start_date` of Feb 1, 2026
(`dags/news_etl_dag.py` lines 21-23). Airflow runs inside Docker on a personal
machine, so the scheduler exists only while that machine is on and the stack is up.

The question is whether a daily schedule is an honest claim under those conditions.

### What the data shows

Airflow's own metadata, read on Dec 14, 2026:

- **32 scheduled runs, 5 manual.** The schedule does nearly all the work.
- **Runs execute late, not at their logical time.** When the scheduler starts, it
  picks up intervals that have not run and executes them immediately. Observed
  delays ranged from under an hour to **503 hours** — one Nov 9 interval executed on
  Nov 30.
- **Most intervals never run at all.** Roughly 317 days have passed since the start
  date; 15 of them have ingested articles.

So the schedule is not decorative. It is **deferred and lossy**: it fires correctly
whenever Airflow is alive, catches up on an interval or two, and silently skips
every interval that passed while the machine was off.

### The observation underneath it

**Airflow's scheduling model assumes the logical date means something.** A run
labelled 1 December is expected to fetch 1 December's data — that assumption is why
backfill exists, why `catchup` exists, and why the logical date is passed into tasks
as a parameter.

**This task ignores the logical date entirely.** It calls `latest_api()` and
receives whatever is current. A run fulfilling the 1 December interval executed on
14 December fetched 14 December's articles.

That is not a defect, for two reasons:

1. **The stored data is accurate.** `created_at` records the real ingestion moment.
   Nothing in the database misrepresents when an article arrived — the mismatch
   exists only between Airflow's run labels and the fetch, not in the table.
2. **The alternative is unavailable.** Parameterising the fetch by date requires the
   paid archive endpoint (see entry 5). The logical date could not drive the query
   even if it were wired to.

`catchup=False` is therefore correct, though for a reason unrelated to Airflow:
backfilled runs would fetch current articles rather than historical ones, so
backfilling would produce duplicates of today rather than recovering the past.

### Options

**A. Keep `@daily` and document the behavior**

- The configuration demonstrates scheduling; the document explains the environment
- Someone reading only the code sees a daily claim that the environment rarely meets

**B. Change the schedule to `None`**

- Accurate at a glance: the DAG becomes explicitly on-demand
- Discards visible evidence of a skill, and reads oddly on a pipeline described as
  daily

**C. Deploy to an always-on host**

- Makes the schedule genuinely daily
- Requires moving the database as well, since scheduled runs need somewhere to
  write — this is deployment, not configuration
- Costs money every month, which falls outside this project's scope

### Decision

> **Keep `@daily`, run locally, and document how it actually behaves.**

**Why:** the schedule is not a false claim — it fires, and Airflow's metadata shows
it doing most of the work. What the environment changes is *when* runs execute and
*how many* intervals are reached, and that is worth stating rather than hiding.

Deployment was rejected on scope. Paying monthly for an always-on host buys a
property no reviewer observes, since anyone evaluating this clones the repository
and runs it themselves.

**The logical-date mismatch is recorded rather than fixed**, because fixing it means
date-parameterized fetching, which means the paid endpoint. It is a consequence of
pairing a date-based orchestrator with a source that only serves the present.

---

## 7. Scoring sentiment on title plus description

**Status:** Decided and implemented, Dec 21, 2026

### Problem

Sentiment was scored on the article title alone. The function's own docstring
conceded the consequence — *"News headlines often return 0.0 due to neutral,
factual language"* — and the data agreed: **80.4% of articles were classed
neutral**.

The assumption behind that design was that the free tier offers no other text. That
assumption was wrong.

The API returns three text fields:

| Field | Free tier | Was |
|---|---|---|
| `title` | Real text | Scored |
| `description` | **Real paragraph summary** | **Discarded entirely** |
| `content` | `"ONLY AVAILABLE IN PAID PLANS"` | Stored as `body` |

So the column named `body` held a vendor billing message in every row, while a
usable paragraph of text was being thrown away.

### Why titles score poorly

TextBlob's polarity is lexicon-based: it matches individual words against a
dictionary of sentiment-laden terms and averages what it finds. Headlines are short
and built mostly from nouns, so there is frequently nothing to match.

The failure is not random. It is biased toward neutral, and it misses bad news in
particular, because the words carrying the weight are usually nouns rather than
adjectives. An observed example:

> *"US measles cases may exceed 20,000, warns expert"* — scored exactly **0.0**

### Options

**A. Keep scoring the title alone** — no change, and a weak signal that is wrong in
a predictable direction.

**B. Score title plus description** — more text for the lexicon to match, available
on the free tier at no cost.

**C. Score the full article body** — requires the paid plan.

### Decision

> **B — score the title and the description together**, and rename the `body`
> column to `description` so it names what it holds.

A `_sentiment_text()` helper joins the two fields, with either permitted to be
absent. Rows ingested before the change had their placeholder value set to `NULL`,
since those articles genuinely have no description.

**Measured across 30 articles on Dec 21, 2026:**

| Scored on | Articles | Exactly 0.0 | Avg. magnitude |
|---|---|---|---|
| Title only | 20 | 11 (55%) | 0.1036 |
| Title + description | 10 | 2 (20%) | 0.2094 |

Exact-zero scores fell from 55% to 20%, and average signal magnitude roughly
doubled. The sample is small, but the direction is clear.

**Why:** the limitation was real but narrower than assumed. Full article text does
require the paid plan, and that constraint was accepted without checking what else
the response carried. More text gives the lexicon more to match, and the cost of
using it is nothing.

The column rename belongs to the same decision rather than a separate one: both
follow from discovering that `content` was a billing message and `description` was
real. A column named `body` holding a one-paragraph summary would repeat the
mismatch this project has already corrected twice.

### What this does not fix

Scoring is still lexicon-based, so a headline whose meaning rests on nouns can still
score neutral. The change improves how often TextBlob finds something to match; it
does not teach it that a measles outbreak is bad news. A model-based classifier
would, at the cost of a dependency and inference time that this project's scope
does not justify.

---

## 8. Running Airflow for a single daily task

**Status:** Decided — Documents existing behavior, identified in retrospect

### Problem

The pipeline fetches ten articles once a day. Running it requires:

- `de_airflow_webserver` — The Airflow UI
- `de_airflow_scheduler` — The scheduler
- `de_airflow_init` — One-shot setup
- `airflow_db` — A second database inside Postgres for Airflow's own metadata

Plus a DAG file, a `DockerOperator`, a separately built ETL image, and a mounted
Docker socket so Airflow can launch sibling containers.

The alternative is two lines:

```cron
0 0 * * *  cd /path && python etl.py
```

`etl.py` already runs standalone and needs nothing from Airflow. Stated plainly:
**roughly a gigabyte of orchestration infrastructure runs one Python script once a
day.**

### When Airflow earns its place

Orchestration pays for itself when there are many tasks with dependencies between
them — this job waits on those three, and if one fails the rest must not run — plus
backfills, SLAs, and multiple teams sharing a platform.

None of that applies here. There is one task, nothing downstream, and no backfill
that would help: entry 5 established that the API serves only current articles, so
a backfilled run fetches today's news regardless of its logical date.

### What it actually provided

Not hypothetically — in this project:

- **Investigable run history.** Entry 6 exists because Airflow's metadata recorded
  32 scheduled runs against 5 manual, with logical dates and actual start times.
  Cron would have left nothing to query.
- **Retries.** When the ETL image was missing after a rebuild, the task entered
  `up_for_retry` rather than failing silently.
- **Per-task logs**, which is how a container-name conflict was diagnosed.

### What it cost

- Four containers rather than none
- A concurrency defect: The DAG hardcodes `container_name`, so two overlapping runs
  collide with a 409
- The logical-date mismatch in entry 6 — A problem that exists *because* Airflow has
  a date-based model that this task ignores
- Substantially more that can break

### Options

**A. Cron, or an equivalent lightweight scheduler** — Systemd timers, a scheduled
GitHub Action, or a serverless function on a timer. Right-sized for the workload,
with no infrastructure to maintain.

**B. Airflow** — Orchestration far beyond what one task requires.

**C. A lighter orchestrator** — Prefect or Dagster, less operationally heavy than
Airflow while still offering run history and retries.

### Decision

> **B — Airflow, chosen for the purpose rather than for the workload.**

**Why:** The tools are themselves part of the deliverable here, not just a means to
it (see **Project scope**). Airflow and Docker are named repeatedly as tools the
field uses, and the project was deliberately framed as a low-stakes way to apply
them while the script itself stayed simple — getting legitimate experience with the
platforms before going deeper into them.

**The workload does not justify the tool, and that is part of the decision rather
than a defense of it.** The right tool for a workload and the right tool for a
purpose are different questions, and conflating them is how tools end up adopted for
reasons nobody can articulate afterwards.

**If this job arrived in a production setting:** Cron — unless the organization
already ran Airflow for other pipelines, in which case Airflow. The fixed cost of
standing up an orchestrator is high; the marginal cost of adding one more DAG to an
existing one is a file. A tool's cost depends on what is already running, not on the
tool alone.

---

## Pending entries

All identified decisions have been written up.

