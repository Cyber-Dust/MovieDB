import argparse
import json
import time

import config
from pipeline import acquire_imdb, acquire_tmdb, load_mysql, transform


def main():
    ap = argparse.ArgumentParser(description="Acquire, clean and load the MovieDB data.")
    ap.add_argument("--skip-acquire", action="store_true", help="reuse the downloaded raw files")
    ap.add_argument("--max-movies", type=int, default=12000)
    ap.add_argument("--min-votes", type=int, default=150)
    ap.add_argument("--start-year", type=int, default=1960)
    args = ap.parse_args()

    timings, t_all = {}, time.time()

    def stage(name, fn, *a, **kw):
        print(f"\n=== {name} ===")
        t = time.time()
        res = fn(*a, **kw)
        timings[name] = round(time.time() - t, 1)
        return res

    if not args.skip_acquire:
        stage("acquire TMDB (ids + details + credits)", acquire_tmdb.main,
              [f"--max-movies={args.max_movies}", f"--min-votes={args.min_votes}", f"--start-year={args.start_year}"])
        stage("acquire IMDb ratings", acquire_imdb.main)
    stage("transform / clean", transform.main, ["--source=api"])
    stage("load MySQL", load_mysql.main)

    summary = {"source": "api", "stage_seconds": timings, "total_seconds": round(time.time() - t_all, 1)}
    (config.CLEAN_DIR / "pipeline_run.json").write_text(json.dumps(summary, indent=2))
    print("\nPipeline complete:", json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
