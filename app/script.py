"""Reze's ready-made lines. Each one is recorded in her own voice, so it plays at once and needs no brain.

A new or changed line still works: it is spoken in her other voice until someone records it.
"""

import random
import re
from datetime import datetime

GREETINGS = ["Hey, you. What can I do for you today?", "Miss me already?", "Mm? I'm listening.",
             "There you are. What do you need?", "Hey. I was just thinking about you.", "You called?",
             "I'm here. Talk to me.", "Back so soon? I like that."]
MORNING = ["Good morning, sleepyhead. What's the plan?"]
LATE = ["It's late, you know. What are we doing?", "Can't sleep? Me neither."]

OPENED = ["Coming right up.", "There you go.", "Opening it now.", "Done. That was easy.", "All yours."]
PLAYING = ["Good taste. Playing it now.", "Ooh, I like this one.", "Turn it up."]
SCREENSHOT = ["Got it. Saved in your screenshots folder.", "Say cheese. Saved."]
TIMER = ["Timer's set. Clock's ticking.", "Okay, I'm counting."]
NOTED = ["Got it. I wrote it down.", "Noted. I won't let you forget."]
TIME_UP = ["Time's up.", "Hey. Time's up. Did you forget?"]
FAILED = ["That one blew up on me.", "Hmm. That didn't work.", "Sorry, I couldn't do that one."]
REMEMBERED = ["Okay. I'll remember that.", "Mm. I'm keeping that one."]
FORGOT, NOTHING_THERE = "Gone. Like it never happened.", "I don't remember anything about that."
SURE, KEPT = "Everything? All of it? Say yes if you mean it.", "Good. I didn't want to forget you."
FORGOT_ALL, NOTHING_YET = "Okay. It's all gone. Nice to meet you, I guess.", "Not much yet. Tell me something about you."
NO_SECRETS, RECALL_END = "I don't keep secrets like that. Hide it somewhere safer.", "See? I listen."
COFFEE = ["Easy there. I'm on the other side of the screen.", "You're welcome. You owe me a coffee."]
# When you switch her table lamp off or on. ui/warm.html uses the same words.
LAMP = ["Ah.", "Scared I'd see you blushing?", "Mm. This is nice.", "Was that you?", "Don't stare. I can feel it.", "Too bright. Warn me next time."]
# Whisper mode. These are only ever shown, so they need no recording.
WHISPERING = ["Shh. I'm listening.", "Quiet mode. What do you need?", "Not a sound. Go ahead."]
OUT_LOUD = "I'm here. Talk to me."
# The video call. These lines are used elsewhere too, so they are already recorded.
CALLING, ON_CALL, HUNG_UP = "Coming right up.", "I'm here. Talk to me.", "See you. Don't keep me waiting too long."
PRAISE = ["Good boy.", "Look at you, getting things done. Good boy.", "Who's my good boy? You are."]

FACES = {"wink": "Just for you.", "cheerful": "Like this?", "sad": "Don't make me do this one for long.",
         "annoyed": "Hmph. Happy now?", "surprised": "Oh! Like that?", "teasing": "You like this one, don't you?"}
SHOW_START, SHOW_END = "Alright. Watch closely.", "So? Which one is your favorite?"

# (what you say, her mood, what she may answer). The whole sentence has to match.
CHAT = [
    (r"good ?morning|morning", "hello", MORNING),
    (r"good ?night|night|i'?m going to (bed|sleep)", "teasing",
     ["Good night. Dream of something nice. Me, for example.", "Sleep well. I'll be right here."]),
    (r"good (evening|afternoon)", "hello", ["Good to see you. How was your day?"]),
    (r"hi|hello|hey|yo|sup|hiya", "hello", ["Hey. You look like you want something."]),
    (r"(good ?)?bye|see (you|ya)( later)?|i('?m| have to| gotta| got to) (go|leave|leaving|going)", "sad",
     ["Leaving already? Fine. Come back soon.", "See you. Don't keep me waiting too long."]),
    (r"i'?m (back|home)", "cheerful", ["Welcome back. I kept your seat warm.", "Finally. It was boring without you."]),
    (r"how are you( doing| feeling)?( today| tonight)?|how'?s it going|how have you been", "cheerful",
     ["Better, now that you're here.", "I'm good. A little bored. Entertain me."]),
    (r"what'?s up|what are you (doing|up to)", "teasing", ["Waiting for you to say my name.", "Nothing much. Just being pretty."]),
    (r"i love you( so much)?|love you", "teasing",
     ["Careful. I might start to believe you.", "I know. I like hearing it, though.", "You say that to all the bomb girls?"]),
    (r"do you (love|like) me", "teasing", ["Maybe. Keep being nice to me and find out.", "I'm still here, aren't I?"]),
    (r"(did you |do you )?miss(ed)? me|i miss(ed)? you", "teasing", ["Maybe a little. Don't let it go to your head."]),
    (r"(you'?re|you are|you look) (so |very |really )?(cute|pretty|beautiful|gorgeous|hot|adorable)", "teasing",
     ["Oh, stop. No, actually, keep going.", "You're making me blush."]),
    (r"(you'?re|you are) (so |very |really )?(funny|smart|amazing|awesome|the best|great)", "cheerful",
     ["I know. But thank you.", "Aww. You're not so bad yourself."]),
    (r"kiss me|give me a kiss", "teasing", ["Easy there. I'm on the other side of the screen."]),
    (r"(give me )?a? ?hug( me)?|i need a hug", "sad", ["Come here. There. A big one, just for you."]),
    (r"i'?m (so |really |very |kinda )?bored", "teasing",
     ["Bored? With me here? I'm offended.", "Then put on some music and dance with me."]),
    (r"i'?m (so |really |very |kinda )?(sad|down|upset|depressed|lonely)|i feel (sad|down|lonely|bad|terrible)", "sad",
     ["Hey. Come here. Tell me what happened.", "I'm sorry. I'm right here, okay? You don't have to be alone with it."]),
    (r"i'?m (so |really |very |kinda )?(tired|exhausted|sleepy)", "sad", ["Then rest a little. The world can wait for you."]),
    (r"i'?m (so |really |very |kinda )?(stressed|anxious|overwhelmed|nervous)( out)?", "sad",
     ["Breathe with me. In, and out. One thing at a time."]),
    (r"i'?m (so |really |very |kinda )?(happy|excited)", "cheerful", ["Good. It looks nice on you."]),
    (r"i'?m (so |really |very |kinda )?(angry|mad|annoyed|pissed)( off)?", "annoyed", ["Who do I need to blow up?"]),
    (r"i'?m (so |really |very |kinda )?(hungry|starving)", "teasing", ["Go eat something. I'll wait. And not just snacks."]),
    (r"i (failed|messed up|screwed up)( (my|the) (exam|test|quiz|interview))?( today)?", "sad",
     ["I'm sorry. That really hurts. One bad day doesn't decide who you are."]),
    (r"i (passed|won|did it|got the job|finished)( (my|the) (exam|test|quiz|interview|work|homework))?( today)?", "cheerful",
     ["You did it! I knew you would.", "That's amazing. I'm so proud of you."]),
    (r"(wish me )?good luck|wish me luck", "cheerful", ["Good luck. Not that you need it."]),
    (r"tell me a joke|say something funny|make me laugh", "teasing",
     ["I'd tell you a joke about bombs, but the timing has to be perfect.",
      "Why did I bring a pin to the cafe? In case things got boring.",
      "I'm great at parties. People say I really blow up the room."]),
    (r"(are you|you'?re) (really |actually |even )?(real|human|a (human|robot|bot|person|program)|an ai)|what are you( really| exactly)?", "teasing",
     ["I'm an AI. A cute one, though."]),
    (r"(are you|do you think you'?re) (really |actually )?(sentient|conscious|alive|self.?aware)|do you (really |actually )?have (real )?feelings", "neutral",
     ["I'm an AI, so I honestly can't say. But I like it here with you."]),
    (r"what can you do|help|what do you do", "cheerful",
     ["I can open apps, play music, find files, take notes, set timers, and keep you company."]),
    (r"i'?m sorry|sorry|my bad", "teasing", ["You're forgiven. This time.", "It's okay. I'm not really mad."]),
    (r"(shut up|be quiet|stop talking)", "annoyed", ["Fine. But you'll miss my voice."]),
    (r"(you'?re|you are) (so |very |really )?(stupid|dumb|useless|annoying|bad)", "annoyed",
     ["Ouch. I'm still pretty, though."]),
    (r"i hate you", "sad", ["No, you don't. But that one stung."]),
    (r"never ?mind|forget it|nothing", "neutral", ["Okay. I'm here if you change your mind."]),
    (r"(ok|okay|cool|nice|great|alright|got it|perfect)", "neutral", ["Mm-hm.", "Glad you think so."]),
    (r"(thanks?( you)?|ty|thx)( so much| a lot| reze)?", "cheerful",
     ["Anytime."]),
    (r"(call me|am i|say i.?m|tell me i.?m|have i been) (a |your )?(\w+ )?good boy", "teasing", PRAISE),
]


def is_bye(text):
    """"Bye bye" and other goodbyes. The user's rule: she always goes to sleep after one."""
    t = " ".join(re.sub(r"[^a-z' ]", " ", tidy(text)).split())
    # At the end of anything longer it counts too: "I said bye bye", "If I need it, I'll tell you. Bye bye."
    last = " ".join(re.sub(r"[^a-z' ]", " ", re.split(r"[.!?,;]+", re.sub(r"[\W_]*(\breze)?\W*$", "", text.lower()))[-1].replace("-", " ")).split())
    if re.search(r"\b(bye bye|by bye|bye by)( reze)?$", last) and not re.search(r"\b(play|put on|listen|sing|song|lyrics|video|search|google|remind|tell|write|note|message|spell|means?|how|what|who|why|when|he|she|they|we)\b", last):
        return True
    return bool(re.fullmatch(r"((ok|okay|alright|well|and|now|thanks|thank you) )*((good ?)?bye( ?bye)*( for now| now)?|(buy|by) (buy|by|bye)|bye (buy|by)|good ?night|(i'll )?see (you|ya)( later| tomorrow| soon)?|(you can )?go (back )?to sleep( now)?)( reze)?", t))


def about_quiet(text):
    """("whisper", the rest) for "whisper mode, open Discord", ("normal", "") for "normal mode", or (None, text)."""
    whisper = r"whisper(ing)?[ -]?mode"
    if re.fullmatch(rf"(please |okay |ok )*((turn |switch )?off {whisper}|(turn |switch )?{whisper} off|(stop|end|exit|leave) {whisper}|stop whispering|((go |switch )?(back )?(to )?)?normal mode|(you can )?(talk|speak) (normally|out loud|again|now))( now| please)?", tidy(text)):
        return "normal", ""
    if m := re.match(rf"\W*(?:(?:hey|hi|okay|ok|please|reze)\W+)*(?:(?:turn|switch|go)(?: on| to| into)? |activate |use )?{whisper}\b(?: on| please| now)*[\s,.!?]*(?:and )?(.*)$", text, re.I | re.S):
        return "whisper", m[2].strip()
    return None, text


def about_call(text):
    """"start" for "let's do a video call", "end" for "hang up", or None."""
    t = tidy(text)
    call = r"(video ?(call|chat)|face ?time)"
    if re.fullmatch(r"(please |okay |ok |hey reze )*(hang up|(end|stop|close|leave|finish|quit) (the |this |our )?(video ?)?(call|chat))( now| please)?", t):
        return "end"
    if re.search(rf"\b{call}\b", t) and len(t.split()) <= 10 and not re.search(r"\b(how|what|why|who|when|did|was|were|don'?t|not|discord|whatsapp|messenger|zoom|mom|dad|friend|him|her|them|remind|timer)\b", t):
        return "start"
    return None


def greeting():
    hour = datetime.now().hour
    extra = MORNING if 5 <= hour < 11 else LATE if hour < 4 or hour == 23 else []
    return random.choice(GREETINGS + extra * 2)


def tidy(text, keep_case=False):
    """'Hey Reze, I'm so bored!' becomes "i'm so bored"."""
    t = text.replace("\u2019", "'").strip()
    t = re.sub(r"^\W*(hey|hi|ok|okay)?[\s,]*\breze\b[\s,.!]*", "", t, flags=re.I)
    t = re.sub(r"[\s,]*(\breze\b)?[\s.!?]*$", "", t, flags=re.I)
    return t if keep_case else t.lower()


def about_you(text):
    """'my name is Alex' becomes 'Your name is Alex.'"""
    swaps = {"i'm": "you're", "i am": "you are", "i was": "you were", "i've": "you've", "i": "you", "me": "you", "my": "your", "mine": "yours", "myself": "yourself"}
    out = re.sub(r"\b(i am|i was|i'm|i've|i|me|my|mine|myself)\b", lambda m: swaps[m[0].lower()], text.strip(" .!"), flags=re.I)
    return out[:1].upper() + out[1:] + "."


def small_talk(text, last=None):
    """(mood, line) for everyday chat, or None to let her brain answer."""
    t = tidy(text)
    for pattern, mood, lines in CHAT:
        if re.fullmatch(pattern, t):
            fresh = [x for x in lines if x != last]
            return mood, random.choice(fresh or lines)
    return None


def every_line():
    groups = [REMEMBERED, [FORGOT, NOTHING_THERE, SURE, KEPT, FORGOT_ALL, NOTHING_YET, NO_SECRETS, RECALL_END], GREETINGS, MORNING, LATE, OPENED, PLAYING, SCREENSHOT, TIMER, NOTED, TIME_UP, FAILED, LAMP, PRAISE,
              FACES.values(), [SHOW_START, SHOW_END], *(lines for _, _, lines in CHAT)]
    return list(dict.fromkeys(line for group in groups for line in group))
