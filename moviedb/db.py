import re
import time

import mysql.connector

import config


def mysql_conn(database=True, **extra):
    params = dict(config.MYSQL)
    if not database:
        params.pop("database")
    params.update(extra)
    return mysql.connector.connect(**params)


def run_query(conn, sql, params=None):
    """Execute and return (columns, rows, elapsed_ms)."""
    cur = conn.cursor()
    t0 = time.perf_counter()
    cur.execute(sql, params or ())
    rows = cur.fetchall() if cur.with_rows else []
    ms = (time.perf_counter() - t0) * 1000
    cols = [d[0] for d in cur.description] if cur.description else []
    cur.close()
    return cols, rows, ms


def explain_analyze(conn, sql, params=None):
    """Return the EXPLAIN ANALYZE tree (text) — runs the query for real and reports actual times/rows."""
    cur = conn.cursor()
    cur.execute("EXPLAIN ANALYZE " + sql, params or ())
    text = cur.fetchall()[0][0]
    cur.close()
    return text


def explain_table(conn, sql, params=None):
    """Return classic tabular EXPLAIN (access type, key, rows, Extra)."""
    cur = conn.cursor(dictionary=True)
    cur.execute("EXPLAIN " + sql, params or ())
    rows = cur.fetchall()
    cur.close()
    return rows


def plan_total_ms(tree: str) -> float:
    """Top-level 'actual time=a..b' end value from an EXPLAIN ANALYZE tree."""
    m = re.search(r"actual time=[\d.]+\.\.([\d.]+)", tree)
    return float(m.group(1)) if m else float("nan")


def timed(conn, sql, params=None, repeats=5):
    """Median wall-clock ms over `repeats` runs after one warm-up (buffer pool already warm)."""
    run_query(conn, sql, params)
    times = sorted(run_query(conn, sql, params)[2] for _ in range(repeats))
    return times[len(times) // 2]


def table_stats(conn):
    cur = conn.cursor(dictionary=True)
    cur.execute("ANALYZE TABLE movie, genre, movie_genre, production_company, movie_company, person, cast_credit, crew_credit")
    cur.fetchall()
    cur.execute("""
        SELECT table_name AS `table`, table_rows AS approx_rows,
               ROUND(data_length/1024/1024, 2)  AS data_mb,
               ROUND(index_length/1024/1024, 2) AS index_mb
        FROM information_schema.tables WHERE table_schema = DATABASE() ORDER BY table_name""")
    rows = cur.fetchall()
    for r in rows:  # exact counts (table_rows is an InnoDB estimate)
        cur.execute(f"SELECT COUNT(*) AS n FROM `{r['table']}`")
        r["rows"] = cur.fetchone()["n"]
    cur.close()
    return rows


def index_list(conn, table):
    cur = conn.cursor(dictionary=True)
    cur.execute("""SELECT index_name, GROUP_CONCAT(column_name ORDER BY seq_in_index) AS columns,
                          MAX(non_unique)=0 AS is_unique
                   FROM information_schema.statistics
                   WHERE table_schema = DATABASE() AND table_name = %s
                   GROUP BY index_name ORDER BY index_name='PRIMARY' DESC, index_name""", (table,))
    rows = cur.fetchall()
    cur.close()
    return rows


def index_exists(conn, table, name):
    cur = conn.cursor()
    cur.execute("""SELECT COUNT(*) FROM information_schema.statistics
                   WHERE table_schema = DATABASE() AND table_name=%s AND index_name=%s""", (table, name))
    n = cur.fetchone()[0]
    cur.close()
    return n > 0
