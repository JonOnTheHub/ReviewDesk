-- Core tables: hotels, reviews, extractions.
-- No guest PII columns by design (no names, emails, phones).

CREATE TABLE hotels (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    slug text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9][a-z0-9-]{0,62}$'),
    name text NOT NULL CHECK (length(btrim(name)) > 0),
    timezone text NOT NULL DEFAULT 'UTC',
    telegram_chat_id text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE reviews (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    source text NOT NULL CHECK (source ~ '^[a-z0-9_]{1,50}$'),
    external_id text NOT NULL CHECK (length(external_id) BETWEEN 1 AND 200),
    body text NOT NULL CHECK (length(btrim(body)) > 0 AND length(body) <= 10000),
    rating numeric(5, 2),
    rating_max numeric(5, 2),
    reviewed_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    content_hash text NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT reviews_source_unique UNIQUE (hotel_id, source, external_id),
    CONSTRAINT reviews_rating_pair CHECK (
        (rating IS NULL AND rating_max IS NULL)
        OR (
            rating IS NOT NULL
            AND rating_max IS NOT NULL
            AND rating_max > 0
            AND rating >= 0
            AND rating <= rating_max
        )
    )
);

CREATE INDEX reviews_hotel_reviewed_idx ON reviews (hotel_id, reviewed_at DESC);
CREATE INDEX reviews_hotel_hash_idx ON reviews (hotel_id, content_hash);

CREATE TABLE extractions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    review_id uuid NOT NULL REFERENCES reviews (id) ON DELETE CASCADE,
    model text NOT NULL CHECK (length(model) > 0),
    prompt_version text NOT NULL CHECK (length(prompt_version) > 0),
    topic text NOT NULL CHECK (topic IN (
        'cleanliness', 'room_condition', 'noise', 'staff_service', 'food_beverage',
        'check_in_out', 'facilities', 'location', 'value_price', 'safety_security', 'other'
    )),
    severity smallint NOT NULL CHECK (severity BETWEEN 1 AND 5),
    llm_safety_flag boolean NOT NULL,
    safety_category text NOT NULL CHECK (safety_category IN (
        'none', 'hygiene', 'food_safety', 'fire_electrical', 'security_theft', 'health', 'structural'
    )),
    language text NOT NULL CHECK (language IN ('en', 'pcm', 'yo', 'mixed', 'other')),
    summary_en text NOT NULL CHECK (length(btrim(summary_en)) > 0 AND length(summary_en) <= 500),
    lexicon_hits text[] NOT NULL DEFAULT '{}',
    safety_flag boolean GENERATED ALWAYS AS (
        (llm_safety_flag OR (cardinality(lexicon_hits) > 0))
    ) STORED,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT extractions_unique UNIQUE (review_id, model, prompt_version),
    CONSTRAINT extractions_flag_matches_category CHECK (llm_safety_flag = (safety_category <> 'none'))
);
