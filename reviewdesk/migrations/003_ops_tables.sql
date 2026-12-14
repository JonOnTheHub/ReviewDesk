-- Operational tables: jobs (work queue), alerts (outbox), llm_calls (audit log), briefs.
-- llm_calls never stores review text.

CREATE TABLE jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN (
        'extract_review', 'embed_review', 'send_alert', 'generate_brief'
    )),
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    dedupe_key text,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN (
        'queued', 'running', 'succeeded', 'failed'
    )),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts > 0),
    run_at timestamptz NOT NULL DEFAULT now(),
    locked_at timestamptz,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT jobs_running_has_lock CHECK (status <> 'running' OR locked_at IS NOT NULL)
);

CREATE UNIQUE INDEX jobs_dedupe_idx ON jobs (kind, dedupe_key) WHERE dedupe_key IS NOT NULL;
CREATE INDEX jobs_claim_idx ON jobs (run_at) WHERE status = 'queued';

CREATE TABLE alerts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    review_id uuid NOT NULL REFERENCES reviews (id) ON DELETE CASCADE,
    extraction_id uuid REFERENCES extractions (id) ON DELETE SET NULL,
    category text NOT NULL CHECK (category IN (
        'hygiene', 'food_safety', 'fire_electrical', 'security_theft', 'health', 'structural'
    )),
    reason text NOT NULL CHECK (reason IN ('llm', 'lexicon', 'both')),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN (
        'pending', 'sent', 'failed', 'suppressed'
    )),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    last_error text,
    sent_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT alerts_one_per_review UNIQUE (review_id),
    CONSTRAINT alerts_sent_has_time CHECK (status <> 'sent' OR sent_at IS NOT NULL)
);

CREATE INDEX alerts_dedupe_idx ON alerts (hotel_id, category, created_at DESC);
CREATE INDEX alerts_pending_idx ON alerts (created_at) WHERE status = 'pending';

CREATE TABLE llm_calls (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    review_id uuid REFERENCES reviews (id) ON DELETE SET NULL,
    purpose text NOT NULL CHECK (purpose IN ('extract', 'brief')),
    model text NOT NULL CHECK (length(model) > 0),
    prompt_version text NOT NULL CHECK (length(prompt_version) > 0),
    attempt smallint NOT NULL DEFAULT 1 CHECK (attempt > 0),
    outcome text NOT NULL CHECK (outcome IN (
        'ok', 'invalid_output', 'rate_limited', 'api_error', 'cache_hit'
    )),
    latency_ms integer CHECK (latency_ms >= 0),
    prompt_tokens integer CHECK (prompt_tokens >= 0),
    completion_tokens integer CHECK (completion_tokens >= 0),
    error text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX llm_calls_created_idx ON llm_calls (created_at DESC);

CREATE TABLE briefs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    hotel_id uuid NOT NULL REFERENCES hotels (id) ON DELETE CASCADE,
    week_start date NOT NULL CHECK (EXTRACT(ISODOW FROM week_start) = 1),
    lines jsonb NOT NULL CHECK (
        CASE
            WHEN jsonb_typeof(lines) = 'array' THEN jsonb_array_length(lines) BETWEEN 1 AND 3
            ELSE false
        END
    ),
    stats jsonb NOT NULL DEFAULT '{}'::jsonb,
    model text,
    prompt_version text,
    delivered_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT briefs_week_unique UNIQUE (hotel_id, week_start)
);
