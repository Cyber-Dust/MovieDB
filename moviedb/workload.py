from pathlib import Path

QUERIES = {
    "Q1": {
        "title": "Directors with the best return on investment",
        "question": "Which directors have the best average return on investment (revenue ÷ budget), "
                    "among directors with at least N films with known budget and revenue?",
        "users": "Studio executives deciding whom to green-light",
        "concepts": "Join crew→movie→person, selection on job, GROUP BY + HAVING, aggregation, ORDER BY",
        "params": [("min_films", "Minimum films", "int", 5)],
        "sql": """
SELECT p.name                                   AS director,
       COUNT(*)                                 AS films,
       ROUND(AVG(m.revenue / m.budget), 2)      AS avg_roi,
       ROUND(SUM(m.revenue) / SUM(m.budget), 2) AS pooled_roi,
       ROUND(SUM(m.revenue) / 1e6, 0)           AS total_revenue_musd,
       ROUND(AVG(m.imdb_rating), 2)             AS avg_imdb
FROM crew_credit cc
JOIN movie  m ON m.movie_id  = cc.movie_id
JOIN person p ON p.person_id = cc.person_id
WHERE cc.job = 'Director'
  AND m.budget IS NOT NULL AND m.revenue IS NOT NULL
GROUP BY cc.person_id, p.name
HAVING COUNT(*) >= %(min_films)s
ORDER BY avg_roi DESC
LIMIT 15""",
        "chart": ("bar", "director", "avg_roi"),
    },
    "Q2": {
        "title": "Actors who work most often with a director",
        "question": "Which actors have worked most often with a given director?",
        "users": "Casting directors and producers looking at collaboration history",
        "concepts": "Name lookup, crew→cast join through the shared movie (two roles of person), GROUP BY, ORDER BY count",
        "params": [("director", "Director name", "str", "Christopher Nolan")],
        "sql": """
SELECT a.name                                    AS actor,
       COUNT(DISTINCT m.movie_id)                AS films_together,
       GROUP_CONCAT(DISTINCT m.title ORDER BY m.release_date SEPARATOR ' · ') AS films
FROM person d
JOIN crew_credit cr ON cr.person_id = d.person_id AND cr.job = 'Director'
JOIN movie m        ON m.movie_id   = cr.movie_id
JOIN cast_credit ca ON ca.movie_id  = cr.movie_id
JOIN person a       ON a.person_id  = ca.person_id
WHERE d.name = %(director)s
GROUP BY a.person_id, a.name
ORDER BY films_together DESC, a.name
LIMIT 15""",
        "chart": ("bar", "actor", "films_together"),
    },
    "Q3": {
        "title": "Genre trends by year",
        "question": "How have average budget, revenue and rating changed by year for each genre?",
        "users": "Film analysts tracking the market",
        "concepts": "3-way join, range predicate on date, GROUP BY year + genre, aggregation over the full table",
        "params": [("start", "From date", "date", "1980-01-01"), ("end", "To date", "date", "2016-12-31"),
                   ("genres", "Genres (comma-separated, blank = all)", "str", "Action,Drama,Comedy,Horror")],
        "sql": """
SELECT YEAR(m.release_date)               AS year,
       g.name                             AS genre,
       COUNT(*)                           AS films,
       ROUND(AVG(m.budget)  / 1e6, 1)     AS avg_budget_musd,
       ROUND(AVG(m.revenue) / 1e6, 1)     AS avg_revenue_musd,
       ROUND(AVG(m.imdb_rating), 2)       AS avg_imdb
FROM movie m
JOIN movie_genre mg ON mg.movie_id = m.movie_id
JOIN genre g        ON g.genre_id  = mg.genre_id
WHERE m.release_date BETWEEN %(start)s AND %(end)s
  AND (%(genres)s = '' OR FIND_IN_SET(g.name, %(genres)s) > 0)
GROUP BY year, g.name
ORDER BY year, g.name""",
        "chart": ("line", "year", "avg_revenue_musd", "genre"),
    },
    "Q4": {
        "title": "An actor's complete filmography",
        "question": "What is a given actor's complete filmography, newest first?",
        "users": "Film students, enthusiasts, casting",
        "concepts": "Name lookup (index-based access), join person→cast→movie, ORDER BY release date",
        "params": [("actor", "Actor name", "str", "Tom Hanks")],
        "sql": """
SELECT m.release_date, m.title, ca.character_name, ca.cast_order AS billing,
       m.imdb_rating, ROUND(m.revenue / 1e6, 1) AS revenue_musd
FROM person p
JOIN cast_credit ca ON ca.person_id = p.person_id
JOIN movie m        ON m.movie_id   = ca.movie_id
WHERE p.name = %(actor)s
ORDER BY m.release_date DESC""",
        "chart": None,
    },
    "Q5": {
        "title": "Movie finder (genre, year range, vote threshold)",
        "question": "What are the best-rated films in a genre within a year range, among films with at least N IMDb votes?",
        "users": "Enthusiasts; the app's filter panel",
        "concepts": "Selection with range predicates (date, votes), join to genre, ORDER BY rating, LIMIT",
        "params": [("genre", "Genre", "genre", "Science Fiction"), ("start", "From date", "date", "1990-01-01"),
                   ("end", "To date", "date", "2016-12-31"), ("min_votes", "Min IMDb votes", "int", 100000)],
        "sql": """
SELECT m.title, YEAR(m.release_date) AS year, m.imdb_rating, m.imdb_num_votes,
       m.tmdb_vote_avg, ROUND(m.revenue / 1e6, 1) AS revenue_musd
FROM movie m
JOIN movie_genre mg ON mg.movie_id = m.movie_id
JOIN genre g        ON g.genre_id  = mg.genre_id
WHERE g.name = %(genre)s
  AND m.release_date BETWEEN %(start)s AND %(end)s
  AND m.imdb_num_votes >= %(min_votes)s
ORDER BY m.imdb_rating DESC, m.imdb_num_votes DESC
LIMIT 25""",
        "chart": None,
    },
    "Q6": {
        "title": "Studio leaderboard",
        "question": "Which production companies generate the most box office, and how often are their films hits "
                    "(revenue ≥ 2.5× budget, a common break-even rule of thumb)?",
        "users": "Studio executives, financiers",
        "concepts": "M:N join through movie_company, aggregation with conditional AVG, HAVING, ORDER BY",
        "params": [("min_films", "Minimum films", "int", 20)],
        "sql": """
SELECT pc.name                                          AS company,
       COUNT(*)                                         AS films,
       ROUND(SUM(m.revenue) / 1e9, 2)                   AS total_revenue_busd,
       ROUND(SUM(m.revenue) / SUM(m.budget), 2)         AS pooled_roi,
       ROUND(100 * AVG(m.revenue >= 2.5 * m.budget), 1) AS pct_hits,
       ROUND(AVG(m.imdb_rating), 2)                     AS avg_imdb
FROM production_company pc
JOIN movie_company mc ON mc.company_id = pc.company_id
JOIN movie m          ON m.movie_id    = mc.movie_id
WHERE m.budget IS NOT NULL AND m.revenue IS NOT NULL
GROUP BY pc.company_id, pc.name
HAVING COUNT(*) >= %(min_films)s
ORDER BY total_revenue_busd DESC
LIMIT 15""",
        "chart": ("bar", "company", "total_revenue_busd"),
    },
    "Q7": {
        "title": "Release timing",
        "question": "Which release months perform best for a genre (average revenue, ROI and hit rate)?",
        "users": "Distribution teams choosing a release window",
        "concepts": "Temporal grouping (MONTH), correlated EXISTS semi-join for the optional genre filter, aggregation",
        "params": [("genre", "Genre (or All)", "genre_all", "All")],
        "sql": """
SELECT MONTH(m.release_date)                            AS month_num,
       MONTHNAME(MIN(m.release_date))                   AS month,
       COUNT(*)                                         AS films,
       ROUND(AVG(m.revenue) / 1e6, 1)                   AS avg_revenue_musd,
       ROUND(AVG(m.roi), 2)                             AS avg_roi,
       ROUND(100 * AVG(m.revenue >= 2.5 * m.budget), 1) AS pct_hits
FROM movie m
WHERE m.budget IS NOT NULL AND m.revenue IS NOT NULL AND m.release_date IS NOT NULL
  AND (%(genre)s = 'All' OR EXISTS (
        SELECT 1 FROM movie_genre mg JOIN genre g ON g.genre_id = mg.genre_id
        WHERE mg.movie_id = m.movie_id AND g.name = %(genre)s))
GROUP BY month_num
ORDER BY month_num""",
        "chart": ("bar", "month", "avg_revenue_musd"),
    },
    "Q8": {
        "title": "Where TMDB and IMDb audiences disagree",
        "question": "Which well-known films do TMDB and IMDb audiences rate most differently? "
                    "(only answerable because the two sources are integrated on imdb_id)",
        "users": "Analysts studying audience reception across platforms",
        "concepts": "Cross-source comparison on one row, computed expression, selection on vote counts, ORDER BY ABS()",
        "params": [("min_votes", "Min IMDb votes", "int", 50000)],
        "sql": """
SELECT m.title, YEAR(m.release_date) AS year,
       m.tmdb_vote_avg, m.imdb_rating,
       ROUND(m.imdb_rating - m.tmdb_vote_avg, 1) AS imdb_minus_tmdb,
       m.tmdb_vote_count, m.imdb_num_votes
FROM movie m
WHERE m.imdb_num_votes >= %(min_votes)s AND m.tmdb_vote_count >= 100
ORDER BY ABS(m.imdb_rating - m.tmdb_vote_avg) DESC, m.imdb_num_votes DESC
LIMIT 20""",
        "chart": None,
    },
}


def defaults(qid):
    return {name: default for name, _, _, default in QUERIES[qid]["params"]}


def write_sql_file(path=Path(__file__).parent / "sql" / "queries.sql"):
    """Emit a standalone .sql file with the default parameter values substituted."""
    out = ["-- MovieDB query workload (generated by workload.py; sample parameter values inlined)\n"]
    for qid, q in QUERIES.items():
        sql = q["sql"].strip()
        for name, _, kind, default in q["params"]:
            lit = str(default) if kind == "int" else "'" + str(default).replace("'", "''") + "'"
            sql = sql.replace(f"%({name})s", lit)
        out.append(f"-- {qid}. {q['title']}\n-- {q['question']}\n-- Concepts: {q['concepts']}\n{sql};\n")
    path.write_text("\n".join(out))
    return path


if __name__ == "__main__":
    print("wrote", write_sql_file())
