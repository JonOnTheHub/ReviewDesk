-- One embedding per review, computed from the English summary.
CREATE TABLE embeddings (
    review_id uuid PRIMARY KEY REFERENCES reviews (id) ON DELETE CASCADE,
    model text NOT NULL CHECK (length(model) > 0),
    embedding vector(384) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
