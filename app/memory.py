"""What Reze remembers about you. It lives in memory.md on this PC: read it, edit it, or delete it any time.

One line per memory:  - [2026-12-27] You have a cat named Miso.
With a question for later:  - [2026-12-27] You have an exam on Tuesday. | ask 2026-12-30: How did the exam go?
"""

import difflib
import re
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

import places

FILE = places.DATA / "memory.md"
HEAD = "# What Reze remembers about you\n(Edit or delete any line. Delete this file and she forgets everything.)\n\n"
LINE = re.compile(r"^- (?:\[(\d{4}-\d\d-\d\d)\] )?(.+?)(?: \| ask (\d{4}-\d\d-\d\d): (.+))?$")
# Never written down, even if you ask.
SECRET = re.compile(r"pass ?(word|code|phrase)|\bpin\b|\bcvv\b|\botp\b|card number|bank account|api key|seed phrase|\d[\d -]{7,}\d", re.I)
COMMON = set("about after again also always because been before being could does doing dont from going good have having into just "
             "know like likes maybe more much need really should some that their them then there they thing think this today "
             "tomorrow very want wants were what when where which will with would your you're user".split())
LIMIT = 200


def words(text):
    return {w for w in re.findall(r"[a-z0-9']{3,}", text.lower()) if w not in COMMON}


class Memory:
    def __init__(self, file=None):
        self.file, self._lock, self.last = Path(file or FILE), threading.RLock(), ""

    def all(self):
        """Every memory, oldest first: {text, day, ask_on, ask}."""
        if not self.file.exists():
            return []
        found = (LINE.match(x.strip()) for x in self.file.read_text(encoding="utf-8").splitlines())
        return [{"day": m[1] or "", "text": m[2].strip(), "ask_on": m[3] or "", "ask": m[4] or ""} for m in found if m]

    def _write(self, items):
        rows = [f"- [{i['day'] or date.today()}] {i['text']}" + (f" | ask {i['ask_on']}: {i['ask']}" if i["ask"] else "") for i in items[-LIMIT:]]
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(HEAD + "\n".join(rows) + "\n", encoding="utf-8")

    def add(self, text, ask="", ask_on=""):
        """Returns True if it was new and got saved."""
        text = " ".join(str(text).replace("|", ",").split())[:220].strip(" -")
        ask = " ".join(str(ask).replace("|", ",").split())[:120]
        if len(text) < 6 or SECRET.search(text) or SECRET.search(ask):
            return False
        try:
            ask_on = date.fromisoformat(ask_on).isoformat() if ask else ""
        except ValueError:
            ask = ask_on = ""
        with self._lock:
            items = self.all()
            for i in items:
                same = difflib.SequenceMatcher(None, i["text"].lower(), text.lower()).ratio()
                if same > 0.82 or (words(text) and words(text) <= words(i["text"])):
                    return False
            items.append({"day": date.today().isoformat(), "text": text, "ask_on": ask_on, "ask": ask})
            self._write(items)
        return True

    def forget(self, about):
        """Drops memories about something. Returns how many went."""
        wanted = words(about)
        with self._lock:
            items = self.all()
            keep = [i for i in items if not wanted or not wanted <= words(i["text"])]
            if len(keep) < len(items):
                self._write(keep)
            return len(items) - len(keep)

    def forget_line(self, text):
        with self._lock:
            self._write([i for i in self.all() if i["text"] != text])

    def forget_all(self):
        with self._lock:
            self.file.unlink(missing_ok=True)

    def due(self):
        """One question whose day has come, asked once and then crossed off."""
        with self._lock:
            items, today = self.all(), date.today()
            for i in items:
                if i["ask"] and date.fromisoformat(i["ask_on"]) <= today:
                    fresh = today - date.fromisoformat(i["ask_on"]) <= timedelta(days=10)
                    question = i["ask"]
                    i["ask"] = i["ask_on"] = ""
                    self._write(items)
                    if fresh:
                        return question
            return None

    def prompt(self, said=""):
        """The memories worth having in mind now: ones about this topic first, then the newest."""
        items = self.all()
        if not items:
            return "# What you remember about the user\nNothing yet. You're still getting to know them."
        topic = words(said)
        related = [i for i in items if topic & words(i["text"])]
        chosen = (related[-12:] + [i for i in reversed(items) if i not in related])[:26]
        rows = "\n".join(f"- {i['text']} (told you {self._ago(i['day'])})" for i in chosen)
        return ("# What you remember about the user\n" + rows + "\nBring these up only when they fit, like a friend would. "
                "Never list them, and never add details that aren't here. If you're asked something about them that isn't here, say they haven't told you yet.")

    @staticmethod
    def _ago(day):
        try:
            days = (date.today() - date.fromisoformat(day)).days
        except ValueError:
            return "a while ago"
        return "today" if days < 1 else "yesterday" if days == 1 else f"{days} days ago" if days < 14 else f"{days // 7} weeks ago"


# What her brain has to hand back after a conversation.
SHAPE = {"type": "object", "required": ["facts"], "properties": {"facts": {"type": "array", "maxItems": 5, "items": {
    "type": "object", "required": ["fact", "ask", "ask_on"],
    "properties": {"fact": {"type": "string"}, "ask": {"type": "string"}, "ask_on": {"type": "string"}}}}}}


def learn_prompt():
    today = datetime.now()
    week = ", ".join(f"{(today + timedelta(days=n)):%A} = {(today + timedelta(days=n)):%Y-%m-%d}" for n in range(8))
    return (f"Today is {today:%A %Y-%m-%d}. Coming days: {week}.\n"
            "Read what the user said and write down only lasting things worth remembering about them: their name, people and pets in "
            "their life, likes and dislikes, work or school, plans, important events and how those went.\n"
            "Rules: only what the user clearly said about themselves. No guesses. Ignore commands, greetings, small talk, jokes, "
            "passing moods, and questions to Reze. Never write passwords or numbers of cards and accounts. "
            "Write each fact as one short sentence starting with You or Your.\n"
            "If a fact is a future event, put a short friendly question for afterwards in ask, and the day after the event in ask_on "
            "as YYYY-MM-DD. Otherwise leave both empty. If there is nothing worth keeping, return an empty list.")


DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
EVENT = re.compile(r"\b(tomorrow|tonight|next|coming|" + "|".join(DAYS) + r"|jan\w*|feb\w*|march|april|may \d|june|july|aug\w*|sep\w*|oct\w*|nov\w*|dec\w*|\d)\b", re.I)


def follow_up(fact, ask, ask_on):
    """(question, day) if this is really a coming event, asked the day after it. Otherwise nothing."""
    if not EVENT.search(fact) or not re.match(r"(how|did|was|were)\b", ask.strip(), re.I):
        return "", ""
    for n, name in enumerate(DAYS):
        if re.search(rf"\b{name}\b", fact, re.I):
            return ask, (date.today() + timedelta(days=((n - date.today().weekday()) % 7 or 7) + 1)).isoformat()
    if re.search(r"\b(tomorrow|tonight)\b", fact, re.I):
        return ask, (date.today() + timedelta(days=2 if "tomorrow" in fact.lower() else 1)).isoformat()
    try:
        return (ask, ask_on) if date.fromisoformat(ask_on) > date.today() else ("", "")
    except ValueError:
        return "", ""


def grounded(fact, said):
    """Small models invent things. Keep a fact only if its key words really came from you."""
    key = words(fact)
    heard = words(said)
    close = sum(1 for w in key if w in heard or difflib.get_close_matches(w, heard, n=1, cutoff=0.75))
    return bool(key) and close / len(key) >= 0.5 and not re.search(r"\breze\b|talking to me", fact, re.I)
