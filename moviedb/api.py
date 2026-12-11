import json
import time
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

import config
from db import explain_analyze, explain_table, index_exists, mysql_conn, run_query, table_stats
from experiments.experiments import BY_ID, EXPERIMENTS, INDEX_EXPERIMENTS, apply_tuned, reset_baseline, run
from workload import QUERIES

WEB = Path(__file__).parent / "web"
LOCAL_ID_BASE = 900_000_000  # ids for movies added through the page
app = Flask(__name__, static_folder=None)


class Enc(json.JSONEncoder):
    def default(self, o):
        if isinstance(o, Decimal):
            return float(o)
        if isinstance(o, (date, datetime)):
            return o.isoformat()
        if isinstance(o, bytes):
            return o.decode()
        return super().default(o)


app.json_encoder = Enc  # older Flask
try:
    from flask.json.provider import DefaultJSONProvider

    class Provider(DefaultJSONProvider):
        def dumps(self, obj, **kw):
            return json.dumps(obj, cls=Enc, **kw)
    app.json = Provider(app)
except ImportError:
    pass


@app.after_request
def cors(resp):  # the page is served by Live Server on another port
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
    return resp


@app.errorhandler(Exception)
def err(e):
    return jsonify({"error": str(e)}), 500


def conn():
    return mysql_conn(autocommit=True)


def rows_json(cols, rows):
    return [dict(zip(cols, r)) for r in rows]


def read_report(name):
    p = config.CLEAN_DIR / name
    return json.loads(p.read_text()) if p.exists() else {}


# ---------------------------------------------------------------- overview / database
@app.get("/api/overview")
def overview():
    c = conn()
    stats = table_stats(c)
    for r in stats:
        r["total_mb"] = round(float(r["data_mb"]) + float(r["index_mb"]), 2)
    out = {
        "mysql_version": run_query(c, "SELECT VERSION()")[1][0][0],
        "database": config.MYSQL["database"],
        "tables": stats,
        "total_rows": sum(r["rows"] for r in stats),
        "total_mb": round(sum(r["total_mb"] for r in stats), 1),
        "indexes": {e["index_name"]: index_exists(c, e["table"], e["index_name"]) for e in INDEX_EXPERIMENTS},
        "pipeline": read_report("pipeline_run.json"),
        "transform": read_report("transform_report.json"),
        "load": read_report("load_report.json"),
    }
    c.close()
    return jsonify(out)


@app.get("/api/schema")
def schema():
    c = conn()
    cols, rows, _ = run_query(c, """SELECT table_name, column_name, column_type, column_key, extra
        FROM information_schema.columns WHERE table_schema = DATABASE() ORDER BY table_name, ordinal_position""")
    _, fks, _ = run_query(c, """SELECT table_name, column_name, referenced_table_name, referenced_column_name
        FROM information_schema.key_column_usage WHERE table_schema = DATABASE() AND referenced_table_name IS NOT NULL""")
    fkmap = {(t, col): f"{rt}.{rc}" for t, col, rt, rc in fks}
    tables = {}
    for t, col, typ, key, extra in rows:
        tables.setdefault(t, []).append({"column": col, "type": typ, "pk": key == "PRI",
                                         "fk": fkmap.get((t, col)), "generated": "GENERATED" in (extra or "").upper()})
    c.close()
    return jsonify({"tables": tables, "relationships": [{"child": f"{t}.{col}", "parent": f"{rt}.{rc}"} for t, col, rt, rc in fks]})


@app.get("/api/movie/<int:mid>")
def movie_trace(mid):
    """One movie through the pipeline: raw TMDB JSON (trimmed) -> normalized MySQL rows."""
    c = conn()
    source = read_report("pipeline_run.json").get("source", "api")
    raw_path = config.raw_dirs(source)[0] / f"{mid}.json"
    raw = None
    if raw_path.exists():
        raw = json.loads(raw_path.read_text())
        cr = raw.get("credits", {})
        raw["credits"] = {"cast": cr.get("cast", [])[:2] + [f"... {max(len(cr.get('cast', [])) - 2, 0)} more"],
                          "crew": cr.get("crew", [])[:2] + [f"... {max(len(cr.get('crew', [])) - 2, 0)} more"]}
        keep = ["id", "imdb_id", "title", "release_date", "runtime", "budget", "revenue", "vote_average",
                "vote_count", "genres", "production_companies", "credits"]
        raw = {k: raw.get(k) for k in keep}
    m = rows_json(*run_query(c, "SELECT * FROM movie WHERE movie_id=%s", (mid,))[:2])
    genres = [r[0] for r in run_query(c, "SELECT g.name FROM movie_genre mg JOIN genre g USING (genre_id) WHERE mg.movie_id=%s", (mid,))[1]]
    companies = [r[0] for r in run_query(c, "SELECT pc.name FROM movie_company mc JOIN production_company pc USING (company_id) WHERE mc.movie_id=%s", (mid,))[1]]
    cast = rows_json(*run_query(c, """SELECT ca.cast_order, p.name, ca.character_name FROM cast_credit ca
        JOIN person p USING (person_id) WHERE ca.movie_id=%s ORDER BY ca.cast_order LIMIT 8""", (mid,))[:2])
    crew = rows_json(*run_query(c, """SELECT cr.job, p.name FROM crew_credit cr JOIN person p USING (person_id)
        WHERE cr.movie_id=%s AND cr.department IN ('Directing','Writing') ORDER BY cr.department, cr.job LIMIT 8""", (mid,))[:2])
    counts = run_query(c, "SELECT (SELECT COUNT(*) FROM cast_credit WHERE movie_id=%s), (SELECT COUNT(*) FROM crew_credit WHERE movie_id=%s)", (mid, mid))[1][0]
    c.close()
    return jsonify({"raw": raw, "movie": m[0] if m else None, "genres": genres, "companies": companies,
                    "cast": cast, "crew": crew, "cast_rows": counts[0], "crew_rows": counts[1]})


@app.get("/api/movies/browse")
def movie_browse():
    """Poster grid on the Overview tab: title search (or most popular when empty)."""
    q = request.args.get("q", "").strip()
    c = conn()
    where, args = ("WHERE title LIKE %s", (f"%{q}%",)) if q else ("", ())
    total = run_query(c, f"SELECT COUNT(*) FROM movie {where}", args)[1][0][0]
    cols, rows, ms = run_query(c, f"""SELECT movie_id, title, release_date, poster_path, imdb_rating, tmdb_vote_avg
        FROM movie {where} ORDER BY popularity DESC LIMIT 24""", args)
    c.close()
    return jsonify({"total": total, "ms": round(ms, 2), "results": rows_json(cols, rows)})


@app.get("/api/movies/search")
def movie_search():
    q = request.args.get("q", "").strip()
    c = conn()
    cols, rows, _ = run_query(c, """SELECT movie_id, title, YEAR(release_date) AS year, budget, revenue, roi
        FROM movie WHERE title LIKE %s ORDER BY tmdb_vote_count DESC LIMIT 15""", (f"%{q}%",))
    c.close()
    return jsonify(rows_json(cols, rows))


@app.get("/api/genres")
def genres():
    c = conn()
    g = [r[0] for r in run_query(c, "SELECT name FROM genre ORDER BY name")[1]]
    c.close()
    return jsonify(g)


# ---------------------------------------------------------------- query workload
@app.get("/api/queries")
def queries():
    return jsonify([{"id": k, "title": q["title"], "question": q["question"], "users": q["users"],
                     "concepts": q["concepts"], "sql": q["sql"].strip(), "chart": q.get("chart"),
                     "params": [{"name": n, "label": l, "kind": k2, "default": d} for n, l, k2, d in q["params"]]}
                    for k, q in QUERIES.items()])


@app.post("/api/query/<qid>")
def run_workload(qid):
    q = QUERIES[qid]
    body = request.get_json(silent=True) or {}
    params = {n: body.get(n, d) for n, _, kind, d in q["params"]}
    for n, _, kind, d in q["params"]:
        if kind == "int":
            params[n] = int(params[n])
    c = conn()
    cols, rows, ms = run_query(c, q["sql"], params)
    plan = explain_analyze(c, q["sql"], params) if body.get("explain") else None
    c.close()
    return jsonify({"columns": cols, "rows": rows_json(cols, rows), "ms": round(ms, 2), "plan": plan})


# ---------------------------------------------------------------- physical design / query processing
@app.get("/api/experiments")
def experiments():
    c = conn()
    out = [{"id": e["id"], "kind": e["kind"], "title": e["title"], "concepts": e["concepts"], "expect": e["expect"],
            "query_ref": e["query_ref"], "create": e.get("create"), "index_name": e.get("index_name"),
            "present": index_exists(c, e["table"], e["index_name"]) if e["kind"] == "index" else None}
           for e in EXPERIMENTS]
    c.close()
    return jsonify(out)


@app.post("/api/experiments/<eid>/run")
def run_exp(eid):
    c = conn()
    t = time.time()
    res = run(c, eid)
    res["seconds"] = round(time.time() - t, 2)
    c.close()
    return jsonify(res)


@app.post("/api/indexes/<action>")
def indexes(action):
    c = conn()
    (reset_baseline if action == "reset" else apply_tuned)(c)
    c.close()
    return jsonify({"ok": True})


# ---------------------------------------------------------------- insert / update / delete
@app.post("/api/movies")
def insert_movie():
    b = request.get_json()
    title = (b.get("title") or "").strip()
    if not title:
        return jsonify({"error": "Title is required."}), 400
    budget, revenue = int(b.get("budget") or 0) or None, int(b.get("revenue") or 0) or None
    c = mysql_conn()
    cur = c.cursor()
    stmts = []
    try:
        c.start_transaction()
        cur.execute("SELECT COALESCE(MAX(movie_id), %s) + 1 FROM movie WHERE movie_id >= %s FOR UPDATE",
                    (LOCAL_ID_BASE - 1, LOCAL_ID_BASE))
        mid = cur.fetchone()[0]
        cur.execute("""INSERT INTO movie (movie_id, title, original_title, release_date, runtime, budget, revenue,
                       original_language, tmdb_vote_count) VALUES (%s, %s, %s, %s, %s, %s, %s, 'en', 0)""",
                    (mid, title, title, b.get("release_date") or None, int(b.get("runtime") or 0) or None, budget, revenue))
        stmts.append(cur.statement)
        for g in b.get("genres", []):
            cur.execute("INSERT INTO movie_genre (movie_id, genre_id) SELECT %s, genre_id FROM genre WHERE name = %s", (mid, g))
            stmts.append(cur.statement)
        director = (b.get("director") or "").strip()
        if director:
            cur.execute("SELECT person_id FROM person WHERE name = %s ORDER BY person_id LIMIT 1", (director,))
            r = cur.fetchone()
            if r:
                pid = r[0]
            else:
                cur.execute("SELECT COALESCE(MAX(person_id), %s) + 1 FROM person WHERE person_id >= %s FOR UPDATE",
                            (LOCAL_ID_BASE - 1, LOCAL_ID_BASE))
                pid = cur.fetchone()[0]
                cur.execute("INSERT INTO person (person_id, name, known_for_department) VALUES (%s, %s, 'Directing')", (pid, director))
                stmts.append(cur.statement)
            cur.execute("INSERT INTO crew_credit (movie_id, person_id, department, job) VALUES (%s, %s, 'Directing', 'Director')", (mid, pid))
            stmts.append(cur.statement)
        c.commit()
    except Exception as e:
        c.rollback()
        return jsonify({"error": f"Rolled back: {e}"}), 400
    cols, rows, _ = run_query(c, "SELECT movie_id, title, release_date, budget, revenue, roi FROM movie WHERE movie_id=%s", (mid,))
    c.close()
    return jsonify({"movie_id": mid, "statements": stmts, "row": rows_json(cols, rows)[0]})


@app.put("/api/movies/<int:mid>")
def update_movie(mid):
    b = request.get_json()
    c = conn()
    before = rows_json(*run_query(c, "SELECT movie_id, title, budget, revenue, roi FROM movie WHERE movie_id=%s", (mid,))[:2])
    cur = c.cursor()
    cur.execute("UPDATE movie SET budget = %s, revenue = %s WHERE movie_id = %s",
                (int(b.get("budget") or 0) or None, int(b.get("revenue") or 0) or None, mid))
    stmt = cur.statement
    cur.close()
    after = rows_json(*run_query(c, "SELECT movie_id, title, budget, revenue, roi FROM movie WHERE movie_id=%s", (mid,))[:2])
    c.close()
    return jsonify({"statement": stmt, "before": before[0] if before else None, "after": after[0] if after else None})


@app.get("/api/movies/demo")
def demo_rows():
    c = conn()
    cols, rows, _ = run_query(c, "SELECT movie_id, title, release_date, budget, revenue, roi FROM movie WHERE movie_id >= %s", (LOCAL_ID_BASE,))
    c.close()
    return jsonify(rows_json(cols, rows))


@app.delete("/api/movies/demo")
def delete_demo():
    c = conn()
    cur = c.cursor()
    cur.execute("DELETE FROM movie WHERE movie_id >= %s", (LOCAL_ID_BASE,))  # ON DELETE CASCADE removes genres/credits
    n = cur.rowcount
    cur.execute("""DELETE FROM person WHERE person_id >= %s AND person_id NOT IN (SELECT person_id FROM crew_credit)
                   AND person_id NOT IN (SELECT person_id FROM cast_credit)""", (LOCAL_ID_BASE,))
    cur.close()
    c.close()
    return jsonify({"deleted": n})


# ---------------------------------------------------------------- serve the page too (optional)
@app.get("/")
@app.get("/<path:path>")
def static_files(path="index.html"):
    return send_from_directory(WEB, path)


if __name__ == "__main__":
    print("MovieDB API on http://127.0.0.1:5050  (open web/index.html with Live Server, or this URL)")
    app.run(host="127.0.0.1", port=5050, debug=False, threaded=True)
