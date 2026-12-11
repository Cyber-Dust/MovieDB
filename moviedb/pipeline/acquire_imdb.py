import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402

OUT = config.IMDB_RAW_DIR / "title.ratings.tsv.gz"


def main(force: bool = False):
    if OUT.exists() and not force:
        print(f"IMDb ratings already present: {OUT} ({OUT.stat().st_size/1e6:.1f} MB)")
        return OUT
    t0 = time.time()
    print(f"Downloading {config.IMDB_RATINGS_URL}")
    with requests.get(config.IMDB_RATINGS_URL, stream=True, timeout=60) as r:
        r.raise_for_status()
        tmp = OUT.with_suffix(".part")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
        tmp.rename(OUT)
    print(f"  -> {OUT} ({OUT.stat().st_size/1e6:.1f} MB) in {time.time()-t0:.1f}s")
    return OUT


if __name__ == "__main__":
    main(force="--force" in sys.argv)
