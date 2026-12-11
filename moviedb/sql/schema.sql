-- #  @author Dasean Volk
-- #  email: dvolk@usc.edu
-- #  DSCI 551, FALL 2026 
DROP TABLE IF EXISTS crew_credit, cast_credit, movie_company, movie_genre, person, production_company, genre, movie;

CREATE TABLE movie (
    movie_id          INT UNSIGNED      NOT NULL,              -- TMDB id
    imdb_id           VARCHAR(10)       NULL,                  -- link to IMDb (tt1234567)
    title             VARCHAR(255)      NOT NULL,
    original_title    VARCHAR(255)      NULL,
    release_date      DATE              NULL,
    runtime           SMALLINT UNSIGNED NULL,                  -- minutes
    budget            BIGINT UNSIGNED   NULL,                  -- USD, NULL = unknown
    revenue           BIGINT UNSIGNED   NULL,                  -- USD worldwide box office, NULL = unknown
    original_language VARCHAR(10)       NULL,
    popularity        DECIMAL(10,3)     NULL,
    tmdb_vote_avg     DECIMAL(3,1)      NULL,
    tmdb_vote_count   INT UNSIGNED      NOT NULL DEFAULT 0,
    imdb_rating       DECIMAL(3,1)      NULL,                  -- stored on the movie row: exactly one IMDb rating record per movie
    imdb_num_votes    INT UNSIGNED      NULL,
    poster_path       VARCHAR(100)      NULL,                  -- TMDB image path, e.g. /qmDpIHrmpJINaRKAfWQfftjCdyi.jpg
    -- Stored generated column: return on investment, maintained by MySQL on every INSERT/UPDATE.
    roi               DECIMAL(14,4) GENERATED ALWAYS AS (
                          CASE WHEN budget > 0 AND revenue > 0 THEN revenue / budget END) STORED,
    PRIMARY KEY (movie_id),
    UNIQUE KEY uq_movie_imdb (imdb_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE genre (
    genre_id SMALLINT UNSIGNED NOT NULL,
    name     VARCHAR(50)       NOT NULL,
    PRIMARY KEY (genre_id),
    UNIQUE KEY uq_genre_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE production_company (
    company_id     INT UNSIGNED NOT NULL,
    name           VARCHAR(255) NOT NULL,
    origin_country CHAR(2)      NULL,
    PRIMARY KEY (company_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE person (
    person_id            INT UNSIGNED NOT NULL,                -- TMDB person id
    name                 VARCHAR(255) NOT NULL,
    gender               ENUM('Female','Male','Non-binary') NULL,
    known_for_department VARCHAR(50)  NULL,
    PRIMARY KEY (person_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- movie <-> genre  (M:N)
CREATE TABLE movie_genre (
    movie_id INT UNSIGNED      NOT NULL,
    genre_id SMALLINT UNSIGNED NOT NULL,
    PRIMARY KEY (movie_id, genre_id),
    CONSTRAINT fk_mg_movie FOREIGN KEY (movie_id) REFERENCES movie (movie_id) ON DELETE CASCADE,
    CONSTRAINT fk_mg_genre FOREIGN KEY (genre_id) REFERENCES genre (genre_id)
) ENGINE=InnoDB;

-- movie <-> production_company  (M:N)
CREATE TABLE movie_company (
    movie_id   INT UNSIGNED NOT NULL,
    company_id INT UNSIGNED NOT NULL,
    PRIMARY KEY (movie_id, company_id),
    CONSTRAINT fk_mc_movie   FOREIGN KEY (movie_id)   REFERENCES movie (movie_id) ON DELETE CASCADE,
    CONSTRAINT fk_mc_company FOREIGN KEY (company_id) REFERENCES production_company (company_id)
) ENGINE=InnoDB;

-- movie <-> person as actor  (M:N with attributes: character + billing order)
CREATE TABLE cast_credit (
    credit_id      INT UNSIGNED NOT NULL AUTO_INCREMENT,
    movie_id       INT UNSIGNED NOT NULL,
    person_id      INT UNSIGNED NOT NULL,
    character_name VARCHAR(500) NULL,
    cast_order     SMALLINT UNSIGNED NULL,                     -- 0 = top billed
    PRIMARY KEY (credit_id),
    CONSTRAINT fk_cast_movie  FOREIGN KEY (movie_id)  REFERENCES movie (movie_id) ON DELETE CASCADE,
    CONSTRAINT fk_cast_person FOREIGN KEY (person_id) REFERENCES person (person_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- movie <-> person in a crew role  (M:N with attributes: department + job)
CREATE TABLE crew_credit (
    credit_id  INT UNSIGNED NOT NULL AUTO_INCREMENT,
    movie_id   INT UNSIGNED NOT NULL,
    person_id  INT UNSIGNED NOT NULL,
    department VARCHAR(50)  NULL,
    job        VARCHAR(100) NULL,
    PRIMARY KEY (credit_id),
    CONSTRAINT fk_crew_movie  FOREIGN KEY (movie_id)  REFERENCES movie (movie_id) ON DELETE CASCADE,
    CONSTRAINT fk_crew_person FOREIGN KEY (person_id) REFERENCES person (person_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
