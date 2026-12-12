-- Reading cards snapshot the route chosen at issue time and preserve check-in history.
CREATE TABLE reading_cards (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    start_name TEXT NOT NULL REFERENCES philatelic_names(code) CHECK (length(start_name) BETWEEN 1 AND 500),
    end_name TEXT NOT NULL REFERENCES philatelic_names(code) CHECK (length(end_name) BETWEEN 1 AND 500),
    status TEXT NOT NULL CHECK (status IN ('routed', 'blocked')),
    state TEXT NOT NULL CHECK (state IN ('reading', 'finished')),
    issued_route TEXT NOT NULL,
    active_route TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (start_name <> end_name)
);
CREATE INDEX reading_cards_lookup
    ON reading_cards (start_name, end_name, code);
CREATE TABLE reading_card_visits (
    card TEXT NOT NULL REFERENCES reading_cards(code),
    position INTEGER NOT NULL CHECK (position >= 0),
    name TEXT NOT NULL REFERENCES philatelic_names(code),
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (card, position),
    UNIQUE (card, name)
);
CREATE INDEX reading_card_visits_lookup
    ON reading_card_visits (card, position);
