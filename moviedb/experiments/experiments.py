import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from db import explain_analyze, explain_table, index_exists, plan_total_ms, timed  # noqa: E402

EXPERIMENTS = [
    {
        "id": "D1",
        "kind": "index",
        "title": "Index-based access: looking up a person by name (Q4 filmography)",
        "query_ref": "Q4",
        "table": "person",
        "index_name": "idx_person_name",
        "create": "CREATE INDEX idx_person_name ON person (name)",
        "before_sql": """SELECT m.release_date, m.title, ca.character_name
FROM person p
JOIN cast_credit ca ON ca.person_id = p.person_id
JOIN movie m        ON m.movie_id   = ca.movie_id
WHERE p.name = 'Tom Hanks'
ORDER BY m.release_date DESC""",
        "after_sql": None,  # same query
        "expect": "Before: `Table scan on p` reads every person row to find one name (selection with no access path). "
                  "After: `Covering index lookup on p using idx_person_name` — a B+-tree descent to the matching leaf, so "
                  "rows examined on person drop from the whole table to ~1. It is *covering* because every InnoDB "
                  "secondary-index entry also stores the primary key (person_id), which is all the join needs. The joins to cast_credit (FK index) and "
                  "movie (PK) were already index nested-loop joins, so the whole query now touches only the rows it returns.",
        "concepts": "Secondary B+-tree index, equality selection, full scan vs index lookup, selectivity",
    },
    {
        "id": "D2",
        "kind": "index",
        "title": "Composite covering index for the director filter + GROUP BY (Q1 director ROI)",
        "query_ref": "Q1",
        "table": "crew_credit",
        "index_name": "idx_crew_job_person_movie",
        "create": "CREATE INDEX idx_crew_job_person_movie ON crew_credit (job, person_id, movie_id)",
        "before_sql": """SELECT p.name AS director, COUNT(*) AS films, ROUND(AVG(m.revenue / m.budget), 2) AS avg_roi
FROM crew_credit cc
JOIN movie  m ON m.movie_id  = cc.movie_id
JOIN person p ON p.person_id = cc.person_id
WHERE cc.job = 'Director' AND m.budget IS NOT NULL AND m.revenue IS NOT NULL
GROUP BY cc.person_id, p.name
HAVING COUNT(*) >= 5
ORDER BY avg_roi DESC
LIMIT 15""",
        "after_sql": None,
        "expect": "Before: full `Table scan on cc` (every crew credit) with a filter on job, then "
                  "`Aggregate using temporary table` (hash-style grouping into an internal temp table). "
                  "After: `Covering index lookup on cc using idx_crew_job_person_movie (job='Director')` reads only the "
                  "director entries and never visits the base rows (all needed columns are in the index). Because the "
                  "index returns rows ordered by person_id, MySQL switches to `Group aggregate` + `Stream results` — "
                  "sort-based (streaming) aggregation with no temporary table.",
        "concepts": "Composite index & leftmost prefix, covering index (index-only plan), hash vs sort-based aggregation",
    },
    {
        "id": "D3",
        "kind": "index",
        "title": "Stored generated ROI column + index vs computing ROI at query time (top-ROI films)",
        "query_ref": "Q1/Q7",
        "table": "movie",
        "index_name": "idx_movie_roi",
        "create": "CREATE INDEX idx_movie_roi ON movie (roi)",
        "before_sql": """SELECT title, budget, revenue, revenue / budget AS roi
FROM movie
WHERE budget >= 1000000 AND revenue IS NOT NULL
ORDER BY revenue / budget DESC
LIMIT 20""",
        "after_sql": """SELECT title, budget, revenue, roi
FROM movie
WHERE budget >= 1000000 AND roi IS NOT NULL
ORDER BY roi DESC
LIMIT 20""",
        "expect": "Before: ROI is an expression, so MySQL must compute it for every movie (`Table scan`) and then "
                  "`Sort` (a top-N filesort) before it can return the first row. After: `roi` is a STORED generated "
                  "column maintained on INSERT/UPDATE, and its B+-tree index is already in ROI order, so MySQL does a "
                  "*reverse* `Index range scan on movie using idx_movie_roi` and stops as soon as it has 20 rows that "
                  "pass budget >= $1M — no sort and only a few dozen rows examined. Trade-off: extra storage and write "
                  "cost on every budget/revenue change.",
        "concepts": "Generated columns / materialisation, avoiding sort via index order, LIMIT early termination, write vs read trade-off",
    },
    {
        "id": "D4",
        "kind": "index",
        "title": "Range predicate + ORDER BY on release_date (films released in a year)",
        "query_ref": "Q3/Q5",
        "table": "movie",
        "index_name": "idx_movie_release",
        "create": "CREATE INDEX idx_movie_release ON movie (release_date)",
        "before_sql": """SELECT title, release_date, imdb_rating
FROM movie
WHERE release_date BETWEEN '2012-01-01' AND '2012-12-31'
ORDER BY release_date""",
        "after_sql": None,
        "expect": "Before: `Table scan on movie` + filter + `Sort`. After: `Index range scan on movie using "
                  "idx_movie_release` over the date interval — the B+-tree leaf level is walked from the first 2012 "
                  "key to the last, so rows come out already sorted and the Sort node disappears. Selectivity matters: "
                  "a range covering most of the table would make the optimizer prefer the scan again.",
        "concepts": "Range scan on B+-tree leaves, clustered vs secondary index lookups, sort elimination, selectivity",
    },
    {
        "id": "E1",
        "kind": "variants",
        "title": "Join algorithms: index nested-loop join vs hash join",
        "query_ref": "Q4/Q2",
        "variants": [
            ("Index nested-loop join (default plan)",
             """SELECT p.name, COUNT(*) AS lead_roles
FROM cast_credit ca
JOIN person p ON p.person_id = ca.person_id
WHERE ca.cast_order = 0
GROUP BY p.person_id, p.name
ORDER BY lead_roles DESC
LIMIT 10"""),
            ("Hash join (indexes on the join keys ignored)",
             """SELECT p.name, COUNT(*) AS lead_roles
FROM cast_credit ca IGNORE INDEX (fk_cast_person)
JOIN person p IGNORE INDEX (PRIMARY) ON p.person_id = ca.person_id
WHERE ca.cast_order = 0
GROUP BY p.person_id, p.name
ORDER BY lead_roles DESC
LIMIT 10"""),
        ],
        "expect": "Default: the outer input is the filtered cast_credit rows (top-billed only), and for each one MySQL "
                  "does a `Single-row index lookup on p using PRIMARY` — an index nested-loop join (one B+-tree probe "
                  "per outer row). With the join-key indexes hidden, MySQL 8 does not fall back to a naive nested loop; it "
                  "uses an `Inner hash join`: build a hash table on the smaller (filtered) input, then scan person once "
                  "and probe (if idx_person_name exists it scans that narrower index instead of the clustered table). Both then group with `Aggregate using temporary table` and top-N `Sort`. Compare the "
                  "timings: when the outer side is small and the inner side has a PK, index nested-loop wins; hash join "
                  "wins when there is no usable index or both inputs are large.",
        "concepts": "Index nested-loop join, hash join (build/probe), join order, cost-based optimizer, aggregation + sort",
    },
    {
        "id": "E2",
        "kind": "variants",
        "title": "Aggregation + sorting over a 3-way join (Q3 genre trends)",
        "query_ref": "Q3",
        "variants": [
            ("Q3 as written (GROUP BY year, genre + ORDER BY)",
             """SELECT YEAR(m.release_date) AS year, g.name AS genre, COUNT(*) AS films,
       ROUND(AVG(m.revenue) / 1e6, 1) AS avg_revenue_musd
FROM movie m
JOIN movie_genre mg ON mg.movie_id = m.movie_id
JOIN genre g        ON g.genre_id  = mg.genre_id
WHERE m.release_date BETWEEN '1980-01-01' AND '2016-12-31'
GROUP BY year, g.name
ORDER BY year, g.name"""),
        ],
        "expect": "Read the plan bottom-up (it is a pipeline of iterators). The cost-based optimizer starts from the "
                  "smallest table, genre (20 rows, covering scan of uq_genre_name), then for each genre uses the FK "
                  "index on movie_genre(genre_id) to find its movies, and probes movie by PRIMARY KEY, applying the "
                  "date-range filter there — two index nested-loop joins. (The chosen join order can change when other "
                  "indexes exist, e.g. idx_movie_release from D4 — a nice illustration of cost-based optimization.) "
                  "Because the grouping key YEAR(...) "
                  "+ genre name is not available in any index order, MySQL builds an internal temporary table keyed on "
                  "(year, genre) (`Aggregate using temporary table`, i.e. hash aggregation), then `Sort`s the groups "
                  "for ORDER BY. Contrast with D2, where index order let MySQL stream groups without a temp table.",
        "concepts": "Pipelined plan tree, hash aggregation vs sort-based aggregation, sorting (filesort), join order",
    },
]

BY_ID = {e["id"]: e for e in EXPERIMENTS}
INDEX_EXPERIMENTS = [e for e in EXPERIMENTS if e["kind"] == "index"]


def drop_index(conn, exp):
    if index_exists(conn, exp["table"], exp["index_name"]):
        cur = conn.cursor()
        cur.execute(f"DROP INDEX {exp['index_name']} ON {exp['table']}")
        cur.close()


def create_index(conn, exp):
    if not index_exists(conn, exp["table"], exp["index_name"]):
        cur = conn.cursor()
        cur.execute(exp["create"])
        cur.execute(f"ANALYZE TABLE {exp['table']}")
        cur.fetchall()
        cur.close()


def reset_baseline(conn):
    """Drop every experiment index -> baseline physical design (PKs, UNIQUE keys, FK indexes)."""
    for e in INDEX_EXPERIMENTS:
        drop_index(conn, e)


def apply_tuned(conn):
    for e in INDEX_EXPERIMENTS:
        create_index(conn, e)


def measure(conn, sql, repeats=5):
    tree = explain_analyze(conn, sql)
    return {"sql": sql, "tree": tree, "explain": explain_table(conn, sql),
            "median_ms": round(timed(conn, sql, repeats=repeats), 2), "plan_ms": plan_total_ms(tree)}


def run(conn, exp_id, repeats=5):
    exp = BY_ID[exp_id]
    if exp["kind"] == "index":
        drop_index(conn, exp)
        before = measure(conn, exp["before_sql"], repeats)
        create_index(conn, exp)
        after = measure(conn, exp["after_sql"] or exp["before_sql"], repeats)
        speedup = before["median_ms"] / after["median_ms"] if after["median_ms"] else float("nan")
        return {"id": exp_id, "kind": "index", "before": before, "after": after, "speedup": round(speedup, 1)}
    results = [{"label": label, **measure(conn, sql, repeats)} for label, sql in exp["variants"]]
    return {"id": exp_id, "kind": "variants", "variants": results}
