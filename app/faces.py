"""Faces she can pull when you ask, without waking her brain."""

import re

SHOW = [("cheerful", 2.2), ("teasing", 2.2), ("surprised", 1.9), ("annoyed", 2.2), ("sad", 2.2), ("wink", 2.0)]
WORDS = {
    "wink": "wink", "smile": "cheerful", "grin": "cheerful", "laugh": "cheerful", "happy": "cheerful",
    "cheerful": "cheerful", "excited": "cheerful", "sad": "sad", "cry": "sad", "upset": "sad", "lonely": "sad",
    "angry": "annoyed", "mad": "annoyed", "annoyed": "annoyed", "pout": "annoyed", "grumpy": "annoyed",
    "surprised": "surprised", "shocked": "surprised", "scared": "surprised",
    "smirk": "teasing", "tease": "teasing", "flirty": "teasing", "teasing": "teasing",
}


def asked_for(text):
    """'show' for the whole set, a mood name for one face, or None if it isn't about her face."""
    t = re.sub(r"^\W*(hey|hi|ok|okay)?\W*(reze)?\W*", "", text.lower()).strip(" .!?")
    t = re.sub(r"^((can|could|will|would) you |please |now |just )+", "", t)
    t = re.sub(r"( for me| please| at me| again| now)+$", "", t)
    if re.fullmatch(r"(do|show|make|give|try|pull)( me| us)?( some| your| a few| all( of)?( your)?| any| different| more)*"
                    r"( facial| face)? ?(expressions?|emotions?|faces|moods)", t):
        return "show"
    m = re.fullmatch(r"(?:(?:look|act|be|get|do|make|pull|show|give)(?: me| us)?(?: a| an| your)? )?(?:really |very |so )?"
                     r"(\w+)(?: face| look| expression)?", t)
    alone = {"wink", "smile", "grin", "laugh", "pout", "smirk"}
    if m and m[1] in WORDS and (m[1] in alone or t != m[1]):
        return WORDS[m[1]]
    return None