CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE users (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email      text NOT NULL UNIQUE CHECK (email = lower(email)),
    password   text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Only a hash of the login token is kept: somebody who reads this table can't log in with it
CREATE TABLE logins (
    token_hash bytea PRIMARY KEY,
    user_id    uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);
CREATE INDEX ON logins (user_id);

CREATE TABLE projects (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    name       text NOT NULL,
    status     text NOT NULL DEFAULT 'reading' CHECK (status IN ('reading', 'ready', 'failed')),
    problem    text NOT NULL DEFAULT '',
    files      int NOT NULL DEFAULT 0,
    secrets    int NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON projects (user_id, created_at DESC);

CREATE TABLE passages (
    project_id uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
    position   int NOT NULL,
    path       text NOT NULL,
    start_line int NOT NULL,
    end_line   int NOT NULL,
    title      text NOT NULL,
    text       text NOT NULL,
    is_code    boolean NOT NULL,
    meaning    vector(384),
    PRIMARY KEY (project_id, position)
);

CREATE TABLE interviews (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id  uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
    user_id     uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    topics      jsonb NOT NULL,
    length      int NOT NULL CHECK (length BETWEEN 1 AND 20),
    created_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);
CREATE INDEX ON interviews (user_id, created_at DESC);
CREATE INDEX ON interviews (project_id);

CREATE TABLE questions (
    interview_id uuid NOT NULL REFERENCES interviews ON DELETE CASCADE,
    position     int NOT NULL,
    topic        int NOT NULL,
    level        int NOT NULL,
    text         text NOT NULL,
    points       jsonb NOT NULL,
    PRIMARY KEY (interview_id, position)
);

-- Round 1 is the first answer, round 2 the answer to the follow-up question.
-- The primary key makes sure that nobody answers the same question twice, not even at the same moment.
CREATE TABLE answers (
    interview_id uuid NOT NULL,
    position     int NOT NULL,
    round        int NOT NULL CHECK (round IN (1, 2)),
    text         text NOT NULL,
    marks        jsonb,
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (interview_id, position, round),
    FOREIGN KEY (interview_id, position) REFERENCES questions ON DELETE CASCADE
);

CREATE TABLE model_calls (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id    uuid REFERENCES users ON DELETE SET NULL,
    purpose    text NOT NULL,
    model      text NOT NULL,
    tokens_in  int NOT NULL,
    tokens_out int NOT NULL,
    seconds    real NOT NULL,
    ok         boolean NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON model_calls (user_id, created_at);

CREATE UNLOGGED TABLE limits (
    key   text NOT NULL,
    slot  bigint NOT NULL,
    count int NOT NULL,
    PRIMARY KEY (key, slot)
);
