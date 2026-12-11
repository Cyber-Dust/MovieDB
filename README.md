# MovieDB

DSCI 551 course project by Dasean Volk. 

A MySQL database that integrates TMDB movie metadata, finances and credits with IMDb audience ratings, plus a web page that runs the query workload and the index experiments live.

<img width="1409" height="931" alt="Screenshot 2026-12-11 at 12 00 37 AM" src="https://github.com/user-attachments/assets/e564d383-d660-465d-8021-d3206fc3ee83" />

## Requirements
- Python 3.9+
- Docker Desktop (runs MySQL 8.0)
- A free TMDB API key (themoviedb.org → Settings → API)

## Setup (once)
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # add TMDB_API_KEY
docker compose up -d mysql
python run_pipeline.py            # acquire → clean → load (about 10 minutes)
```

## Run
```
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # add a TMDB API key
docker compose up -d mysql
python run_pipeline.py      # acquire, clean, load
python api.py               # http://127.0.0.1:5050
```

## Other commands
| Task | Command |
|---|---|
| Re-clean and reload from downloaded files | `python run_pipeline.py --skip-acquire` |
| Run all experiments → `results/experiments.md` | `python -m experiments.run_experiments --reset` |

## Layout
| Path | Purpose |
|---|---|
| `pipeline/` | TMDB and IMDb acquisition, cleaning (`transform.py`), MySQL bulk load |
| `sql/` | `schema.sql` (8 tables), `queries.sql` (Q1–Q8), `indexes.sql` (tuned design) |
| `workload.py` | The eight workload queries with their parameters |
| `experiments/` | Index experiments D1–D4 and query-processing experiments E1–E2 |
| `api.py`, `web/` | Flask API and the demo web page |
| `config.py`, `db.py` | Settings from `.env` and shared database helpers |

This product uses the TMDB API but is not endorsed or certified by TMDB. IMDb data is used under the IMDb non-commercial licence.
