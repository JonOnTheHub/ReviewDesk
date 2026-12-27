"""Create the demo hotel. Safe to run on every start."""

import logging

from reviewdesk.db import connect

logger = logging.getLogger(__name__)

SEED_HOTEL = """
INSERT INTO hotels (slug, name, timezone)
VALUES ('demo-hotel', 'Demo Hotel', 'Africa/Lagos')
ON CONFLICT (slug) DO NOTHING
"""


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    with connect() as conn:
        conn.execute(SEED_HOTEL)
        conn.commit()
    logger.info("demo hotel ready (slug: demo-hotel)")


if __name__ == "__main__":
    main()
