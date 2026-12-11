-- Q1. Directors with the best return on investment
-- Which directors have the best average return on investment (revenue ÷ budget), among directors with at least N films with known budget and revenue?
-- Concepts: Join crew→movie→person, selection on job, GROUP BY + HAVING, aggregation, ORDER BY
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
HAVING COUNT(*) >= 5
ORDER BY avg_roi DESC
LIMIT 15;

-- Q2. Actors who work most often with a director
-- Which actors have worked most often with a given director?
-- Concepts: Name lookup, crew→cast join through the shared movie (two roles of person), GROUP BY, ORDER BY count
SELECT a.name                                    AS actor,
       COUNT(DISTINCT m.movie_id)                AS films_together,
       GROUP_CONCAT(DISTINCT m.title ORDER BY m.release_date SEPARATOR ' · ') AS films
FROM person d
JOIN crew_credit cr ON cr.person_id = d.person_id AND cr.job = 'Director'
JOIN movie m        ON m.movie_id   = cr.movie_id
JOIN cast_credit ca ON ca.movie_id  = cr.movie_id
JOIN person a       ON a.person_id  = ca.person_id
WHERE d.name = 'Christopher Nolan'
GROUP BY a.person_id, a.name
ORDER BY films_together DESC, a.name
LIMIT 15;

-- Q3. Genre trends by year
-- How have average budget, revenue and rating changed by year for each genre?
-- Concepts: 3-way join, range predicate on date, GROUP BY year + genre, aggregation over the full table
SELECT YEAR(m.release_date)               AS year,
       g.name                             AS genre,
       COUNT(*)                           AS films,
       ROUND(AVG(m.budget)  / 1e6, 1)     AS avg_budget_musd,
       ROUND(AVG(m.revenue) / 1e6, 1)     AS avg_revenue_musd,
       ROUND(AVG(m.imdb_rating), 2)       AS avg_imdb
FROM movie m
JOIN movie_genre mg ON mg.movie_id = m.movie_id
JOIN genre g        ON g.genre_id  = mg.genre_id
WHERE m.release_date BETWEEN '1980-01-01' AND '2016-12-31'
  AND ('Action,Drama,Comedy,Horror' = '' OR FIND_IN_SET(g.name, 'Action,Drama,Comedy,Horror') > 0)
GROUP BY year, g.name
ORDER BY year, g.name;

-- Q4. An actor's complete filmography
-- What is a given actor's complete filmography, newest first?
-- Concepts: Name lookup (index-based access), join person→cast→movie, ORDER BY release date
SELECT m.release_date, m.title, ca.character_name, ca.cast_order AS billing,
       m.imdb_rating, ROUND(m.revenue / 1e6, 1) AS revenue_musd
FROM person p
JOIN cast_credit ca ON ca.person_id = p.person_id
JOIN movie m        ON m.movie_id   = ca.movie_id
WHERE p.name = 'Tom Hanks'
ORDER BY m.release_date DESC;

-- Q5. Movie finder (genre, year range, vote threshold)
-- What are the best-rated films in a genre within a year range, among films with at least N IMDb votes?
-- Concepts: Selection with range predicates (date, votes), join to genre, ORDER BY rating, LIMIT
SELECT m.title, YEAR(m.release_date) AS year, m.imdb_rating, m.imdb_num_votes,
       m.tmdb_vote_avg, ROUND(m.revenue / 1e6, 1) AS revenue_musd
FROM movie m
JOIN movie_genre mg ON mg.movie_id = m.movie_id
JOIN genre g        ON g.genre_id  = mg.genre_id
WHERE g.name = 'Science Fiction'
  AND m.release_date BETWEEN '1990-01-01' AND '2016-12-31'
  AND m.imdb_num_votes >= 100000
ORDER BY m.imdb_rating DESC, m.imdb_num_votes DESC
LIMIT 25;

-- Q6. Studio leaderboard
-- Which production companies generate the most box office, and how often are their films hits (revenue ≥ 2.5× budget, a common break-even rule of thumb)?
-- Concepts: M:N join through movie_company, aggregation with conditional AVG, HAVING, ORDER BY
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
HAVING COUNT(*) >= 20
ORDER BY total_revenue_busd DESC
LIMIT 15;

-- Q7. Release timing
-- Which release months perform best for a genre (average revenue, ROI and hit rate)?
-- Concepts: Temporal grouping (MONTH), correlated EXISTS semi-join for the optional genre filter, aggregation
SELECT MONTH(m.release_date)                            AS month_num,
       MONTHNAME(MIN(m.release_date))                   AS month,
       COUNT(*)                                         AS films,
       ROUND(AVG(m.revenue) / 1e6, 1)                   AS avg_revenue_musd,
       ROUND(AVG(m.roi), 2)                             AS avg_roi,
       ROUND(100 * AVG(m.revenue >= 2.5 * m.budget), 1) AS pct_hits
FROM movie m
WHERE m.budget IS NOT NULL AND m.revenue IS NOT NULL AND m.release_date IS NOT NULL
  AND ('All' = 'All' OR EXISTS (
        SELECT 1 FROM movie_genre mg JOIN genre g ON g.genre_id = mg.genre_id
        WHERE mg.movie_id = m.movie_id AND g.name = 'All'))
GROUP BY month_num
ORDER BY month_num;

-- Q8. Where TMDB and IMDb audiences disagree
-- Which well-known films do TMDB and IMDb audiences rate most differently? (only answerable because the two sources are integrated on imdb_id)
-- Concepts: Cross-source comparison on one row, computed expression, selection on vote counts, ORDER BY ABS()
SELECT m.title, YEAR(m.release_date) AS year,
       m.tmdb_vote_avg, m.imdb_rating,
       ROUND(m.imdb_rating - m.tmdb_vote_avg, 1) AS imdb_minus_tmdb,
       m.tmdb_vote_count, m.imdb_num_votes
FROM movie m
WHERE m.imdb_num_votes >= 50000 AND m.tmdb_vote_count >= 100
ORDER BY ABS(m.imdb_rating - m.tmdb_vote_avg) DESC, m.imdb_num_votes DESC
LIMIT 20;
