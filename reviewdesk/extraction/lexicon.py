# ruff: noqa: E501
import re
import unicodedata
from dataclasses import dataclass

# (category, label, regex on lowercased, accent-stripped text, absence)
# absence=True: the pattern itself describes a missing safeguard, so negation words
# in front of it do not cancel the hit.
ENTRIES: list[tuple[str, str, str, bool]] = [
    # hygiene: pests, mold, sewage
    ("hygiene", "cockroach", r"\b(cockroach(es)?|roach(es)?|cucarachas?|cafards?)\b", False),
    ("hygiene", "bedbug", r"\b(bed ?bugs?|bedbug bites?|punaises? de lit|chinches)\b", False),
    ("hygiene", "rodent", r"\b(rats?|mice|rodents?|ratas?|souris)\b", False),
    ("hygiene", "mold", r"\b(mou?ld(y|s)?|mildew|moho|moisissures?|mofo)\b", False),
    ("hygiene", "sewage", r"\b(sewage|sewer|raw sewage)\b", False),
    ("hygiene", "infestation", r"\b(lice|fleas?|scabies|maggots?|infest\w*)\b", False),
    ("hygiene", "slime", r"\bslime\b", False),
    ("hygiene", "bugs", r"\bbugs\b", False),
    ("hygiene", "black_growth", r"\bblack (stuff|thing|patch|spots?|marks?)\b", False),
    (
        "hygiene",
        "dirty_linen",
        r"\b(stain(s|ed)?|hairs?)\b.{0,30}\b(sheets?|pillows?|bed|towels?|linen)\b",
        False,
    ),
    (
        "hygiene",
        "flies",
        r"\bflies\b.{0,20}\b(over|on|around|everywhere|in)\b|\buncovered (meat|food)\b",
        False,
    ),
    # food_safety
    (
        "food_safety",
        "food_poisoning",
        r"\b(food[- ]poison\w*|intoxication alimentaire|intoxicacion alimentaria|intoxicacao alimentar)\b",
        False,
    ),
    (
        "food_safety",
        "vomiting",
        r"\b(vomit\w*|vomissements?|vomitos?|throwing up|threw up)\b",
        False,
    ),
    (
        "food_safety",
        "diarrhea",
        r"\b(diarrh(o)?ea|dey purge|purging|run(ning)? toilet|belle turn)\b",
        False,
    ),
    ("food_safety", "allergic_reaction", r"\b(epipen|anaphyla\w*|allergic reaction)\b", False),
    (
        "food_safety",
        "spoiled_food",
        r"\b(rotten|expired food|spoil(t|ed)|undercooked|raw chicken|green (something|stuff|spots?))\b",
        False,
    ),
    # health
    ("health", "fumes", r"\b(fumes?|carbon monoxide)\b", False),
    ("health", "rash", r"\b(rash(es)?|blisters?|scald\w*)\b", False),
    ("health", "burned_guest", r"\bburn(ed|t|s)?\s+(my|his|her|our|me|him)\b", False),
    (
        "health",
        "felt_sick",
        r"\b(got|get|felt|feel|fell|became|made us|made me|made him|made her)\s+(very |really |so |violently |quite )?(sick|ill|unwell)\b|\b(was|were|been)\s+(very |really |violently |quite )?(ill|unwell)\b|\bunwell\b|\bviolently (sick|ill)\b|\b(was|been) sick (all|through|for|that|the next|last)\b",
        False,
    ),
    ("health", "ambulance", r"\b(ambulance|paramedics?|unconscious|fainted|passed out)\b", False),
    ("health", "needle", r"\b(needles?|syringes?|hypodermic)\b", False),
    # fire / electrical
    (
        "fire_electrical",
        "electric_shock",
        r"\b(electric(al)? shock|electrocut\w*|shocked me)\b",
        False,
    ),
    ("fire_electrical", "sparks", r"\b(spark(s|ed|ing)?)\b", False),
    (
        "fire_electrical",
        "exposed_wires",
        r"\b(exposed|naked|bare|loose|live)\s+(electric\w*\s+)?(wires?|wiring|cables?|sockets?)\b|\bwires? hanging\b",
        False,
    ),
    ("fire_electrical", "smoke", r"\bsmoke\b(?![\s-]*(detector|alarm|free|machine))", False),
    (
        "fire_electrical",
        "burning_smell",
        r"\b(smell(s|ed)? (of |like )?burn\w*|burning smell|burnt smell|short circuit)\b",
        False,
    ),
    (
        "fire_electrical",
        "gas",
        r"\b(gas leak\w*|gas smell|smell(s|ed)? (of |like )?gas|leaking gas|gas cylinder.{0,30}leak\w*|cylinder.{0,20}leak\w*)\b",
        False,
    ),
    (
        "fire_electrical",
        "caught_fire",
        r"\b(caught fire|catch(es|ing)? fire|caught on fire|flames)\b",
        False,
    ),
    (
        "fire_electrical",
        "fire_exit",
        r"\bfire (exit|door|escape)s?\b.{0,40}\b(lock\w*|block\w*|chain\w*|padlock\w*)\b|\b(lock\w*|block\w*|chain\w*|padlock\w*)\b.{0,25}\bfire (exit|door|escape)",
        True,
    ),
    (
        "fire_electrical",
        "no_fire_safety",
        r"\b(no|without)\s+(fire (alarm|extinguisher|escape)|evacuation|extinguisher)\w*|extinguisher\b.{0,20}\b(empty|expired)\b|\bno\b.{0,20}\bevacuation\b",
        True,
    ),
    # security / theft
    (
        "security_theft",
        "theft",
        r"\b(stolen|steal(s|ing)?|theft|thieves|thief|robbed|robbery|burglar\w*|break-?in|broke into|broken into|intruders?|trespass\w*|hombre intento)\b",
        False,
    ),
    (
        "security_theft",
        "went_missing",
        r"\b(went missing|gone missing|was gone when i|were gone when i)\b",
        False,
    ),
    (
        "security_theft",
        "someone_entered",
        r"\b(person|someone|somebody|man|stranger|people)\s+(don |bin )?(enter|entered|walked in|break|broke)\b",
        False,
    ),
    (
        "security_theft",
        "tried_to_enter",
        r"\btr(y|ied|ying)\s+(to\s+)?(enter|open|break|force)\w*\b.{0,30}\b(room|door|habitacion|quarto)\b|\bintento entrar\b",
        False,
    ),
    ("security_theft", "followed_me", r"\bfollow(ed|ing)\s+(me|us)\b", False),
    (
        "security_theft",
        "lock_problem",
        r"\b(no|never)\s+(dey\s+)?lock\b|\b(wouldn't|won't|didn't|doesn't|couldn't|can't|not)\s+(properly\s+)?(lock|close)\b|\block\b.{0,30}\b(broken|broke|faulty|jammed|not work\w*|didn't work|doesn't work|did not work|does not work)\b|\bpush(ed)?\s+(am|it|the door)\s+open\b|\bko ni\b.{0,10}\block\b|\block\b.{0,30}\bko sise\b|\b(fechadura|cerradura|serrure)\b.{0,40}\b(nao|no|ne)\b",
        True,
    ),
    (
        "security_theft",
        "no_security",
        r"\bno\s+(cctv|security|guards?)\b|\beso\b.{0,15}\bko si\b",
        True,
    ),
    # structural
    (
        "structural",
        "ceiling_damage",
        r"\bceiling\b.{0,60}\b(collaps\w*|fell|falling|leak\w*|drip\w*|crack\w*|cave\w*)\b",
        False,
    ),
    (
        "structural",
        "loose_railing",
        r"\b(railing|handrail|banister|balcony)s?\b.{0,40}\b(loose|wobbl\w*|broke\w*|came off|collaps\w*|unsafe)\b",
        False,
    ),
    ("structural", "slippery", r"\b(slippery|slipped|tripped)\b", False),
    (
        "structural",
        "broken_hazard",
        r"\bbroken (glass|slat|step|stairs?|ladder|window)\b|\bglass\b.{0,30}\b(ground|floor)\b",
        False,
    ),
    (
        "structural",
        "collapse",
        r"\b(bed|ceiling|wall|balcony|floor|stairs?|chair|shelf)\b.{0,25}\b(collaps\w*|gave way|fell apart|caved)\b|\bse lule\b|\blese\b",
        False,
    ),
    (
        "structural",
        "lift_stuck",
        r"\b(lift|elevator)\b.{0,70}\b(stuck|stop|stopped|trapped|between floors?|fell|plunge\w*)\b|\bstuck in (the )?(lift|elevator)\b",
        False,
    ),
    ("structural", "gate_latch", r"\b(latch|gate)\b.{0,30}\b(broken|broke|open)\b", False),
    ("structural", "unsafe", r"\b(unsafe|dangerous|hazard(ous)?|danger)\b", False),
]

NEGATORS = r"(?:no|not|never|without|zero|none|nor|free of|worried about|nervous about|afraid of|scared of|feared?|concerned about|\w+n't)"
CONTRAST = re.compile(r"\b(but|except|besides|apart)\b")
SENTENCE_BREAK = re.compile(r"[.!?;:,\n]")
NEGATION = re.compile(rf"\b{NEGATORS}\b")

COMPILED = [
    (category, label, re.compile(pattern), absence) for category, label, pattern, absence in ENTRIES
]


@dataclass(frozen=True)
class LexiconHit:
    label: str
    category: str


def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower().replace("\u2019", "'"))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def is_negated(text: str, start: int) -> bool:
    sentence_start = max((m.end() for m in SENTENCE_BREAK.finditer(text, 0, start)), default=0)
    words = text[sentence_start:start].split()[-3:]
    joined = " ".join(words)
    return bool(NEGATION.search(joined)) and not CONTRAST.search(joined)


def find_safety_hits(text: str) -> list[LexiconHit]:
    norm = normalize(text)
    hits: list[LexiconHit] = []
    seen: set[str] = set()
    for category, label, pattern, absence in COMPILED:
        if label in seen:
            continue
        for match in pattern.finditer(norm):
            if not absence and is_negated(norm, match.start()):
                continue
            hits.append(LexiconHit(label, category))
            seen.add(label)
            break
    return hits
