import argparse
import json
import math
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date

import requests

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
import config  # noqa: E402

IDS_FILE = config.TMDB_RAW_DIR.parent / "movie_ids.txt"


class TMDBClient:
    """Small TMDB v3 client with auth, rate limiting, and retry on 429/5xx."""

    def __init__(self, max_rps: float = 35.0):
        if not (config.TMDB_API_KEY or config.TMDB_READ_TOKEN):
            raise SystemExit("Set TMDB_API_KEY or TMDB_READ_TOKEN in .env (see .env.example).")
        self.base = config.TMDB_BASE_URL.rstrip("/")
        self.session = requests.Session()
        self.session.headers["Accept"] = "application/json"
        if config.TMDB_READ_TOKEN:
            self.session.headers["Authorization"] = f"Bearer {config.TMDB_READ_TOKEN}"
        self.min_interval = 1.0 / max_rps
        self._lock = threading.Lock()
        self._next_slot = 0.0

    def _throttle(self):
        with self._lock:
            now = time.monotonic()
            wait = self._next_slot - now
            self._next_slot = max(now, self._next_slot) + self.min_interval
        if wait > 0:
            time.sleep(wait)

    def get(self, path: str, **params):
        if config.TMDB_API_KEY and not config.TMDB_READ_TOKEN:
            params["api_key"] = config.TMDB_API_KEY
        for attempt in range(6):
            self._throttle()
            try:
                r = self.session.get(f"{self.base}{path}", params=params, timeout=20)
            except requests.RequestException:
                time.sleep(2 ** attempt)
                continue
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return None
            if r.status_code == 401:
                raise SystemExit("TMDB rejected the credentials (401). Check TMDB_API_KEY / TMDB_READ_TOKEN.")
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(float(r.headers.get("Retry-After", 2 ** attempt)))
                continue
            r.raise_for_status()
        raise RuntimeError(f"TMDB request failed repeatedly: {path} {params}")


def discover_ids(client: TMDBClient, max_movies: int, min_votes: int, start_year: int, end_year: int):
    """Slice /discover/movie by release year (each slice <= 500 pages) and keep the most-voted
    films per year, spread evenly across years so the dataset is not dominated by recent titles."""
    years = list(range(end_year, start_year - 1, -1))
    per_year_cap = math.ceil(max_movies / len(years)) * 2  # generous cap; trimmed at the end
    candidates = []
    for y in years:
        page, got = 1, 0
        while True:
            data = client.get("/discover/movie", sort_by="vote_count.desc", include_adult="false",
                              include_video="false", primary_release_year=y,
                              **{"vote_count.gte": min_votes}, page=page)
            if not data or not data.get("results"):
                break
            for rank, m in enumerate(data["results"]):
                candidates.append((m.get("vote_count", 0), y, m["id"]))
                got += 1
            if page >= min(data.get("total_pages", 1), 500) or got >= per_year_cap:
                break
            page += 1
        print(f"  discover {y}: {got} candidates", flush=True)
    # keep the top max_movies by vote count overall, de-duplicated
    seen, ids = set(), []
    for _, _, mid in sorted(candidates, reverse=True):
        if mid not in seen:
            seen.add(mid)
            ids.append(mid)
        if len(ids) >= max_movies:
            break
    return ids


def fetch_movie(client: TMDBClient, movie_id: int) -> str:
    out = config.TMDB_RAW_DIR / f"{movie_id}.json"
    if out.exists():
        return "cached"
    data = client.get(f"/movie/{movie_id}", append_to_response="credits", language="en-US")
    if data is None:
        return "missing"
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.rename(out)
    return "downloaded"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Download movie details and credits from TMDB.")
    ap.add_argument("--max-movies", type=int, default=12000)
    ap.add_argument("--min-votes", type=int, default=150)
    ap.add_argument("--start-year", type=int, default=1960)
    ap.add_argument("--end-year", type=int, default=date.today().year - 1)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--reuse-ids", action="store_true", help="skip discovery and reuse movie_ids.txt")
    args = ap.parse_args(argv)

    client = TMDBClient()
    t0 = time.time()
    if args.reuse_ids and IDS_FILE.exists():
        ids = [int(x) for x in IDS_FILE.read_text().split()]
        print(f"Reusing {len(ids)} ids from {IDS_FILE}")
    else:
        print(f"Step 1: discovering movie IDs ({args.start_year}-{args.end_year}, >= {args.min_votes} votes)")
        ids = discover_ids(client, args.max_movies, args.min_votes, args.start_year, args.end_year)
        IDS_FILE.write_text("\n".join(map(str, ids)))
        print(f"  -> {len(ids)} movie ids written to {IDS_FILE}")

    print(f"Step 2: downloading details + credits for {len(ids)} movies with {args.workers} workers")
    counts = {"downloaded": 0, "cached": 0, "missing": 0, "error": 0}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(fetch_movie, client, mid): mid for mid in ids}
        for i, fut in enumerate(as_completed(futures), 1):
            try:
                counts[fut.result()] += 1
            except Exception as e:  # keep going; report at the end
                counts["error"] += 1
                print(f"  error on {futures[fut]}: {e}", file=sys.stderr)
            if i % 500 == 0 or i == len(ids):
                print(f"  {i}/{len(ids)} {counts} ({time.time() - t0:.0f}s)", flush=True)
    print(f"TMDB acquisition done in {time.time() - t0:.0f}s: {counts}")
    return counts


if __name__ == "__main__":
    main()
