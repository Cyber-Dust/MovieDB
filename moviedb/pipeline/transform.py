import argparse
import gzip
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from pipeline.tsvio import write_rows  # noqa: E402

IMDB_RE = re.compile(r"^tt\d{7,8}$")
GENDER = {1: "Female", 2: "Male", 3: "Non-binary"}
MIN_MONEY = 1000

TABLE_COLUMNS = {
    "genre": ["genre_id", "name"],
    "production_company": ["company_id", "name", "origin_country"],
    "person": ["person_id", "name", "gender", "known_for_department"],
    "movie": ["movie_id", "imdb_id", "title", "original_title", "release_date", "runtime", "budget", "revenue",
              "original_language", "popularity", "tmdb_vote_avg", "tmdb_vote_count", "imdb_rating", "imdb_num_votes",
              "poster_path"],
    "movie_genre": ["movie_id", "genre_id"],
    "movie_company": ["movie_id", "company_id"],
    "cast_credit": ["credit_id", "movie_id", "person_id", "character_name", "cast_order"],
    "crew_credit": ["credit_id", "movie_id", "person_id", "department", "job"],
}


def s(v, maxlen=None):
    """R7: trim + collapse whitespace; empty -> None."""
    if v is None:
        return None
    v = re.sub(r"[\t\r\n]+", " ", str(v)).strip()
    if not v:
        return None
    return v[:maxlen] if maxlen else v


def load_imdb(path: Path, wanted: set):
    ratings = {}
    if not path.exists():
        return ratings
    with gzip.open(path, "rt", encoding="utf-8") as f:
        f.readline()
        for line in f:
            tconst, avg, votes = line.rstrip("\n").split("\t")
            if tconst in wanted:
                ratings[tconst] = (float(avg), int(votes))
    return ratings


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="api")
    args = ap.parse_args(argv)
    t0 = time.time()
    tmdb_dir, imdb_dir = config.raw_dirs(args.source)
    files = sorted(tmdb_dir.glob("*.json"))
    if not files:
        raise SystemExit(f"No raw TMDB files in {tmdb_dir}. Run the acquisition step first.")

    rep = Counter()
    rep["raw_movie_files"] = len(files)
    movies, genres, companies = {}, {}, {}
    movie_genre, movie_company = set(), set()
    people = {}                      # person_id -> [name, gender, tmdb_known_for]
    dept_counts = defaultdict(Counter)
    cast_rows, crew_rows = [], []
    cast_seen, crew_seen = set(), set()

    for fp in files:
        d = json.loads(fp.read_text())
        title = s(d.get("title"), 255)
        if d.get("status", "Released") != "Released" or not title:
            rep["R1_dropped_not_released_or_untitled"] += 1
            continue
        mid = int(d["id"])

        def money(v, key):
            v = int(v or 0)
            if v < MIN_MONEY:
                if v > 0:
                    rep[f"R2_{key}_below_1000_to_null"] += 1
                else:
                    rep[f"R2_{key}_zero_to_null"] += 1
                return None
            return v

        imdb_id = s(d.get("imdb_id"))
        if imdb_id and not IMDB_RE.match(imdb_id):
            rep["R4_invalid_imdb_id_to_null"] += 1
            imdb_id = None
        runtime = d.get("runtime") or None
        if runtime is None:
            rep["R3_runtime_to_null"] += 1
        rdate = s(d.get("release_date"))
        if rdate is None:
            rep["R3_release_date_to_null"] += 1
        vc = int(d.get("vote_count") or 0)
        va = d.get("vote_average") if vc > 0 else None
        if vc == 0:
            rep["R5_vote_avg_to_null"] += 1
        movies[mid] = {
            "movie_id": mid, "imdb_id": imdb_id, "title": title, "original_title": s(d.get("original_title"), 255),
            "release_date": rdate, "runtime": int(runtime) if runtime else None,
            "budget": money(d.get("budget"), "budget"), "revenue": money(d.get("revenue"), "revenue"),
            "original_language": s(d.get("original_language"), 10), "popularity": round(float(d.get("popularity") or 0), 3),
            "tmdb_vote_avg": round(float(va), 1) if va is not None else None, "tmdb_vote_count": vc,
            "imdb_rating": None, "imdb_num_votes": None, "poster_path": s(d.get("poster_path"), 100),
        }
        for g in d.get("genres") or []:
            genres[int(g["id"])] = s(g["name"], 50)
            movie_genre.add((mid, int(g["id"])))
        for c in d.get("production_companies") or []:
            cid = int(c["id"])
            if cid not in companies:
                companies[cid] = (s(c.get("name"), 255), s(c.get("origin_country"), 2))
            movie_company.add((mid, cid))

        credits = d.get("credits") or {}
        for c in credits.get("cast") or []:
            pid = int(c["id"])
            people.setdefault(pid, [s(c.get("name"), 255), GENDER.get(c.get("gender")), c.get("known_for_department")])
            dept_counts[pid]["Acting"] += 1
            key = (mid, pid, s(c.get("character"), 500))
            if key in cast_seen:
                rep["R9_duplicate_cast_removed"] += 1
                continue
            cast_seen.add(key)
            cast_rows.append([mid, pid, key[2], c.get("order")])
        for c in credits.get("crew") or []:
            pid = int(c["id"])
            people.setdefault(pid, [s(c.get("name"), 255), GENDER.get(c.get("gender")), c.get("known_for_department")])
            dept = s(c.get("department"), 50)
            dept_counts[pid][dept] += 1
            key = (mid, pid, dept, s(c.get("job"), 100))
            if key in crew_seen:
                rep["R9_duplicate_crew_removed"] += 1
                continue
            crew_seen.add(key)
            crew_rows.append(list(key))

    # R4: imdb_id uniqueness -> keep the most-voted movie
    by_imdb = defaultdict(list)
    for m in movies.values():
        if m["imdb_id"]:
            by_imdb[m["imdb_id"]].append(m)
    for dupes in by_imdb.values():
        if len(dupes) > 1:
            dupes.sort(key=lambda m: m["tmdb_vote_count"], reverse=True)
            for m in dupes[1:]:
                m["imdb_id"] = None
                rep["R4_duplicate_imdb_id_to_null"] += 1

    # R6: attach IMDb ratings
    imdb = load_imdb(imdb_dir / "title.ratings.tsv.gz", set(by_imdb))
    for m in movies.values():
        r = imdb.get(m["imdb_id"])
        if r:
            m["imdb_rating"], m["imdb_num_votes"] = r
            rep["R6_imdb_rating_matched"] += 1
        else:
            rep["R6_imdb_rating_unmatched"] += 1

    # person rows (R8 already applied, R10 here)
    person_rows = []
    for pid, (name, gender, kfd) in people.items():
        if not name:
            rep["person_dropped_no_name"] += 1
            continue
        if not kfd:
            kfd = dept_counts[pid].most_common(1)[0][0]
            rep["R10_known_for_derived"] += 1
        person_rows.append([pid, name, gender, s(kfd, 50)])
    valid_people = {r[0] for r in person_rows}
    cast_rows = [r for r in cast_rows if r[1] in valid_people]
    crew_rows = [r for r in crew_rows if r[1] in valid_people]

    out = config.CLEAN_DIR
    cols = TABLE_COLUMNS
    counts = {
        "genre": write_rows(out / "genre.tsv", cols["genre"], sorted(genres.items())),
        "production_company": write_rows(out / "production_company.tsv", cols["production_company"],
                                         [(k, *v) for k, v in sorted(companies.items())]),
        "person": write_rows(out / "person.tsv", cols["person"], sorted(person_rows)),
        "movie": write_rows(out / "movie.tsv", cols["movie"],
                            ([m[c] for c in cols["movie"]] for m in sorted(movies.values(), key=lambda m: m["movie_id"]))),
        "movie_genre": write_rows(out / "movie_genre.tsv", cols["movie_genre"], sorted(movie_genre)),
        "movie_company": write_rows(out / "movie_company.tsv", cols["movie_company"], sorted(movie_company)),
        "cast_credit": write_rows(out / "cast_credit.tsv", cols["cast_credit"],
                                  ([i, *r] for i, r in enumerate(cast_rows, 1))),
        "crew_credit": write_rows(out / "crew_credit.tsv", cols["crew_credit"],
                                  ([i, *r] for i, r in enumerate(crew_rows, 1))),
    }
    report = {"source": args.source, "seconds": round(time.time() - t0, 1), "rows_written": counts,
              "rules": dict(sorted(rep.items()))}
    (out / "transform_report.json").write_text(json.dumps(report, indent=2))
    print(f"Transform ({args.source}) done in {report['seconds']}s")
    for k, v in counts.items():
        print(f"  {k:<20}{v:>10,}")
    print("  cleaning:", json.dumps(report["rules"]))
    return report


if __name__ == "__main__":
    main()
