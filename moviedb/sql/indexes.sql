CREATE INDEX idx_person_name           ON person (name);                          -- D1: name lookups (Q2, Q4)
CREATE INDEX idx_crew_job_person_movie ON crew_credit (job, person_id, movie_id); -- D2: covering index for director queries (Q1, Q2)
CREATE INDEX idx_movie_roi             ON movie (roi);                            -- D3: ORDER BY stored generated ROI column
CREATE INDEX idx_movie_release         ON movie (release_date);                   -- D4: date ranges + ORDER BY release_date (Q3, Q5)
