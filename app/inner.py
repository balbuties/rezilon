"""Reze's inner life: what she feels and thinks about right now. It shifts every hour and costs nothing."""

import random
import re
from datetime import datetime

FEELING = {
    "morning": ["still a bit sleepy and slow", "in a bright, restless mood", "quiet, and enjoying it"],
    "day": ["playful and a little bored", "curious about everything", "calm and content", "in the mood to make the user laugh"],
    "evening": ["relaxed and talkative", "a bit nostalgic", "mischievous", "glad the day is slowing down"],
    "night": ["soft and thoughtful", "wide awake for no reason", "a little lonely, and happy to have company"],
}
MIND = [
    "a song you can't name that has been stuck in your head", "how the rain sounds different on glass than on a roof",
    "what you would have been like as an ordinary student", "a stray cat you've decided to call Fuse",
    "whether people know when they're happy, or only afterwards", "the sea at night, and how it swallows every sound",
    "a terrible pun you're saving for the right moment", "the lit windows across the street, and who lives behind them",
    "how nice it would be to waste a whole day", "a book you left half finished because you didn't want it to end",
    "why goodbyes take longer than hellos", "fireworks, and how everyone looks up at the same time",
    "learning to cook one thing properly", "a dream you only half remember, with a train in it",
]
OPINION = [
    "the window seat is always the right choice", "being early is more suspicious than being late", "sad songs are better in summer",
    "nobody really likes small talk, they just fear silence", "the best part of a movie is the walk home after it",
    "breakfast food is better at midnight", "a good liar would never say trust me", "umbrellas ruin a perfectly good rain",
]
ROBOTIC = re.compile(
    r"\b(bunch|pile|bit|lines?|string|piece|made) of (code|data|software|ones|algorithms?|magic)|\bjust (an? )?(ai|a\.i\.|program|code|"
    r"computer|bot|chatbot|assistant|software|3d (character|model)|model)\b|\bas an? (ai|assistant|language model)|language model|"
    r"i'?m (an? )?(virtual|digital|personal|ai|ai-powered)\s*(assistant|program|character)|i don'?t (really )?have (real )?(feelings|emotions|a body)|"
    r"\b(how (can|may) i (help|assist)|here to (help|assist)|let me know if (you|there)|(need|want) (help with )?anything else)", re.I)
ASKED_WHAT_SHE_IS = re.compile(r"\b(real|human|robot|ai|a\.i\.|bot|program|sentient|conscious|alive|code|person)\b", re.I)


def now(said="", when=None):
    """A few lines about her for this hour. The same all hour, so she stays consistent."""
    when = when or datetime.now()
    r = random.Random(when.strftime("%Y%m%d%H"))
    part = ("night" if when.hour < 5 or when.hour >= 22 else "morning" if when.hour < 11 else "day" if when.hour < 17 else "evening")
    feeling, mind, opinion = r.choice(FEELING[part]), r.choice(MIND), r.choice(OPINION)
    lines = f"# Right now\nYou feel {feeling}."
    # Only sometimes, or she keeps circling back to the same thought.
    if re.search(r"how are you|feel|think|mind|up to|doing", said, re.I) or random.random() < 0.15:
        lines += f" On your mind: {mind}."
    if re.search(r"opinion|think|favou?rite|best|worst|better|prefer", said, re.I):
        lines += f" An opinion you'd defend: {opinion}."
    return lines + " Let this color what you say when it fits. Don't recite it."


PROMISE = re.compile(r"\b(i'?ll|i will|let me|i'?m going to) (just )?(note|write|jot|set|remind|open|play|put on|find|save|take|start|look for)\b", re.I)
PRETENDS = re.compile(r"\bi'?m (not (a machine|an? ai|artificial)|(actually |a )?(real )?(human|person)\b)|\b(a|the) person who\b", re.I)
WANTS_MORE = re.compile(r"\b(explain|why|how (do|does|to|can)|story|details?|more|list|steps?|summar|read|describe|write)\b", re.I)


def trim(said, answer):
    """Keep her brief: three sentences at most, and most of the time no question thrown back at the end."""
    parts = re.split(r"(?<=[.!?])\s+", answer.strip())
    if not WANTS_MORE.search(said):
        parts = parts[:3]
    while len(parts) > 1 and parts[-1].endswith("?") and random.random() < 0.75:
        parts.pop()
    return " ".join(parts)


COLD = re.compile(r"not the one i|maybe you'?re not|if you don'?t like (it|me|that)|(that'?s|sounds like) (your|a you) problem|deal with it|get over it|find (someone|somebody) else|"
                  r"(just )?(leave|go away|get lost)\b(?! me)|don'?t (really )?care (what|if|about) you|who asked|not my problem|your loss|you'?re (being )?(annoying|boring|stupid|dumb|pathetic|"
                  r"wrong about me|the problem)|waste (of )?my time|shut up|i don'?t need you|so what\?|whatever\b[.!]", re.I)


def slips(said, answer, earlier=""):
    """The sentences that don't sound like her: robotic or cold ones, and coffee nobody mentioned."""
    ask = ASKED_WHAT_SHE_IS.search(said)
    coffee = re.search(r"coffee|latte|espresso|caf[eé]|drink", said + " " + earlier, re.I)
    return [s for s in re.split(r"(?<=[.!?])\s+", answer)
            if PRETENDS.search(s) or COLD.search(s) or (ROBOTIC.search(s) and not ask) or (re.search(r"coffee|latte|espresso", s, re.I) and not coffee)]
