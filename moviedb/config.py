import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
except ImportError:  # python-dotenv is optional
    pass

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("MOVIEDB_DATA_DIR", ROOT / "data"))
RAW_DIR = DATA_DIR / "raw"


def raw_dirs(source: str = "api"):
    base = RAW_DIR / source
    return base / "tmdb" / "movies", base / "imdb"


TMDB_RAW_DIR, IMDB_RAW_DIR = raw_dirs("api")
CLEAN_DIR = DATA_DIR / "clean"
RESULTS_DIR = ROOT / "results"
SQL_DIR = ROOT / "sql"

MYSQL = {
    "host": os.getenv("MYSQL_HOST", "127.0.0.1"),
    "port": int(os.getenv("MYSQL_PORT", "3306")),
    "user": os.getenv("MYSQL_USER", "moviedb"),
    "password": os.getenv("MYSQL_PASSWORD", "moviedb"),
    "database": os.getenv("MYSQL_DATABASE", "moviedb"),
}

TMDB_API_KEY = os.getenv("TMDB_API_KEY", "").strip()
TMDB_READ_TOKEN = os.getenv("TMDB_READ_TOKEN", "").strip()
TMDB_BASE_URL = os.getenv("TMDB_BASE_URL", "https://api.themoviedb.org/3")
IMDB_RATINGS_URL = os.getenv("IMDB_RATINGS_URL", "https://datasets.imdbws.com/title.ratings.tsv.gz")

for d in (TMDB_RAW_DIR, IMDB_RAW_DIR, CLEAN_DIR, RESULTS_DIR):
    d.mkdir(parents=True, exist_ok=True)
