import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from db import mysql_conn, table_stats  # noqa: E402
from pipeline.tsvio import read_rows  # noqa: E402

LOAD_ORDER = ["genre", "production_company", "person", "movie", "movie_genre", "movie_company",
              "cast_credit", "crew_credit"]


def run_script(cur, path: Path):
    text = "\n".join(l for l in path.read_text().splitlines() if not l.strip().startswith("--"))
    for stmt in (s.strip() for s in text.split(";")):
        if stmt:
            cur.execute(stmt)


def load_data_infile(conn, table, path):
    cur = conn.cursor()
    header = path.open(encoding="utf-8").readline().rstrip("\n").split("\t")
    cur.execute(f"""LOAD DATA LOCAL INFILE '{path.as_posix()}' INTO TABLE `{table}`
                    CHARACTER SET utf8mb4 FIELDS TERMINATED BY '\\t' ESCAPED BY '\\\\'
                    LINES TERMINATED BY '\\n' IGNORE 1 LINES ({", ".join(header)})""")
    n = cur.rowcount
    cur.close()
    return n


def load_batched(conn, table, path, batch=5000):
    it = read_rows(path)
    header = next(it)
    sql = f"INSERT INTO `{table}` ({', '.join(header)}) VALUES ({', '.join(['%s'] * len(header))})"
    cur, buf, n = conn.cursor(), [], 0
    for row in it:
        buf.append(row)
        if len(buf) >= batch:
            cur.executemany(sql, buf)
            n += len(buf)
            buf.clear()
    if buf:
        cur.executemany(sql, buf)
        n += len(buf)
    cur.close()
    return n


def main():
    t0 = time.time()
    db = config.MYSQL["database"]
    admin = mysql_conn(database=False)
    cur = admin.cursor()
    cur.execute(f"CREATE DATABASE IF NOT EXISTS `{db}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
    cur.close()
    admin.close()

    conn = mysql_conn(allow_local_infile=True, allow_local_infile_in_path=str(config.CLEAN_DIR))
    cur = conn.cursor()
    print("Creating schema (sql/schema.sql)")
    run_script(cur, config.SQL_DIR / "schema.sql")
    conn.commit()

    report, method = {}, "LOAD DATA LOCAL INFILE"
    for table in LOAD_ORDER:
        path = config.CLEAN_DIR / f"{table}.tsv"
        t = time.time()
        try:
            if method.startswith("LOAD"):
                n = load_data_infile(conn, table, path)
            else:
                n = load_batched(conn, table, path)
        except Exception as e:  # local_infile disabled on server/client -> batched INSERTs
            print(f"  LOAD DATA unavailable ({str(e)[:80]}); switching to batched INSERT")
            conn.rollback()
            method = "batched INSERT"
            n = load_batched(conn, table, path)
        conn.commit()
        report[table] = {"rows": n, "seconds": round(time.time() - t, 2)}
        print(f"  {table:<20}{n:>10,} rows  {time.time() - t:6.2f}s")

    stats = table_stats(conn)
    total_mb = sum(float(r["data_mb"]) + float(r["index_mb"]) for r in stats)
    out = {"method": method, "seconds": round(time.time() - t0, 1), "tables": report,
           "total_mb": round(total_mb, 1)}
    (config.CLEAN_DIR / "load_report.json").write_text(json.dumps(out, indent=2))
    print(f"MySQL load done via {method} in {out['seconds']}s; database size ~{out['total_mb']} MB")
    conn.close()
    return out


if __name__ == "__main__":
    main()
