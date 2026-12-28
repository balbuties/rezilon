"""Picks Reze's mood with fixed rules. Her brain is never asked: doing that made it forget to use its tools."""

import random
import re

import script

# Checked in order against what you said. The first match wins.
USER = [
    ("annoyed", r"useless|stupid|shut up|hate you|dumb|idiot|retard|you suck|annoying"),
    ("surprised", r"spider|snake|fire|no way|omg|oh my god|guess what|accident|earthquake|holy"),
    ("cheerful", r"got the job|i passed|i won|we won|yay|let'?s go+|awesome|amazing|good news|birthday|finally did|i did it|thank"),
    ("sad", r"\bfail|\bsad\b|died|dead|passed away|lonely|depress|\bcry|broke up|heartbroken|\bsick\b|hurts?\b|stress|"
            r"anxious|worried|tired|exhausted|bad day|lost my|i can'?t do this|miss (her|him|my|them)"),
    ("teasing", r"like me|love (me|you)|miss me|cute|pretty|beautiful|gorgeous|\bdate\b|kiss|flirt|blush|good boy|marry"),
]
# She only pouts at insults now and then; mostly she stays soft.
REPLY = [("sad", r"\bsorry\b|that'?s (tough|rough|awful)|unfortunately"), ("cheerful", r"congrat|that'?s (great|amazing|awesome)")]


def _first(rules, text):
    return next((mood for mood, words in rules if re.search(words, text, re.I)), None)


def after(said, answer, worked):
    """The mood for a reply. worked: True or False if she used tools, None if she only talked."""
    if worked is not None:
        return "cheerful" if worked else "sad"
    return (_first(USER, said) or _first(REPLY, answer)
            or random.choices(("neutral", "teasing", "cheerful"), (5, 3, 2))[0])


def mood_of(line):
    """The mood for one of her ready-made lines."""
    if line in script.FAILED:
        return "sad"
    return "teasing" if re.search(r"\bboy\b|miss me", line, re.I) else "cheerful"


def clean(answer):
    """Drop anything that shouldn't be read aloud: thoughts, stage directions, mood tags, emoji."""
    answer = re.sub(r"(?s)<think>.*?</think>|^.*</think>", "", answer)
    answer = " ".join(s for s in re.split(r"(?<=[.!?])[ \t]+", answer) if not re.search(r"\bno[ _-]?think\b|\bslash command", s, re.I)) or "Hm? Say that again?"      # her software's own command, not yours
    answer = re.sub(r"\*(?:[a-z]+ )?(?:winks?|smiles?|smirks?|grins?|giggles?|laughs?|chuckles?|sighs?|blush(?:es)?|leans?|tilts?|nods?|shrugs?|pouts?|looks?|pauses?|whispers?)(?: [a-z]+){0,4}\*|\[\w+\]\s*|[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", answer)
    return re.sub(r"[ \t]{2,}", " ", answer).strip() or "Hm."