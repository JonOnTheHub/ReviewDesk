"""Shared label vocabulary. Mirrors the CHECK lists in the database migrations.

Severity (1-5) = how serious the problem is for the hotel:
  1 = praise or no problem
  2 = minor annoyance
  3 = moderate complaint
  4 = serious complaint likely to put off guests
  5 = severe or urgent (health, safety or legal risk)

safety_flag is true when the review reports or strongly implies a hazard to a guest's
health, physical safety or security: pests, food poisoning or illness, mold, visibly
unsanitary bathroom/kitchen/linen, fire or electrical hazards, broken locks, theft or
intruders, structural danger. Plain untidiness or dust is NOT a safety issue.
"""

from typing import Literal, get_args

Topic = Literal[
    "cleanliness",
    "room_condition",
    "noise",
    "staff_service",
    "food_beverage",
    "check_in_out",
    "facilities",
    "location",
    "value_price",
    "safety_security",
    "other",
]
SafetyCategory = Literal[
    "none",
    "hygiene",
    "food_safety",
    "fire_electrical",
    "security_theft",
    "health",
    "structural",
]
Language = Literal["en", "pcm", "yo", "mixed", "other"]

TOPICS: tuple[str, ...] = get_args(Topic)
SAFETY_CATEGORIES: tuple[str, ...] = get_args(SafetyCategory)
LANGUAGES: tuple[str, ...] = get_args(Language)
