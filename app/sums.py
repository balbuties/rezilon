"""Reze's calculator. It works sums out exactly, so her brain never has to guess."""

import ast
import operator
import re
from decimal import Decimal, InvalidOperation, getcontext

getcontext().prec = 40
SCALE = {"hundred": 100, "k": 10**3, "thousand": 10**3, "lakh": 10**5, "lac": 10**5, "m": 10**6, "mil": 10**6, "million": 10**6,
         "crore": 10**7, "b": 10**9, "bil": 10**9, "billion": 10**9, "t": 10**12, "trillion": 10**12}
SMALL = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                                    "sixteen seventeen eighteen nineteen".split())}
TENS = {w: n * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
       ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos}


def _number_words(text):
    """'twenty five' becomes '25'."""
    tens, small = "|".join(TENS), "|".join(sorted(SMALL, key=len, reverse=True))
    text = re.sub(rf"\b({tens})[ -]({small})\b", lambda m: str(TENS[m[1]] + SMALL[m[2]]), text)
    return re.sub(rf"\b({tens}|{small})\b", lambda m: str(TENS.get(m[1], SMALL.get(m[1]))), text)


def to_expression(text):
    """Turns a spoken sum into symbols, or returns None if there is anything else in the sentence."""
    t = text.lower().replace("\u2019", "'").replace("\u00d7", "*").replace("\u00f7", "/").replace("\u2212", "-").strip(" ?.!=")
    t = re.sub(r"^(hey |ok(ay)? )?(reze[, ]+)?((can|could) you )?(please )?(tell me |calculate |compute |solve |work out |do the math on )?"
               r"(what'?s|what is|whats|how much is|how much'?s|what are)?\s*", "", t)
    t = re.sub(r"\s*(equal(s)?( to)?|please|for me|again)$", "", t)
    t = re.sub(r"(?<=\d),(?=\d{2,3}\b)", "", _number_words(t))
    t = re.sub(r"\b(the )?square root of ([\d.]+)", r"sqrt(\2)", t)
    t = re.sub(r"([\d.]+) ?(%|percent) of ", r"\1/100*", t)
    t = re.sub(r"\bhalf of ", "0.5*", t)
    t = re.sub(r"([\d.]+) squared\b", r"\1**2", t)
    t = re.sub(r"([\d.]+) cubed\b", r"\1**3", t)
    for words, sign in ((r"to the power of|raised to|\^", "**"), (r"multiplied by|times|x(?= ?[\d.])", "*"), (r"divided by|over", "/"),
                        (r"plus|added to", "+"), (r"minus|take away", "-"), (r"modulo|mod", "%")):
        t = re.sub(rf"(?:\b(?:{words})\b)|(?:{words})(?=\s*[\d.(])" if sign != "**" else words, f" {sign} ", t)
    units = "|".join(sorted(SCALE, key=len, reverse=True))
    for _ in range(3):       # "2 hundred thousand"
        t = re.sub(rf"([\d.]+) ?({units})\b", lambda m: format(Decimal(m[1]) * SCALE[m[2]], "f"), t)
    t = " ".join(t.split())
    return t if re.search(r"\d", t) and re.fullmatch(r"(sqrt|[\d.+\-*/%() ])+", t) else None


def _work(node):
    if isinstance(node, ast.Expression):
        return _work(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return Decimal(str(node.value))
    if isinstance(node, ast.UnaryOp) and type(node.op) in OPS:
        return OPS[type(node.op)](_work(node.operand))
    if isinstance(node, ast.BinOp):
        a, b = _work(node.left), _work(node.right)
        if isinstance(node.op, ast.Pow):
            if abs(b) > 200 or abs(a) > 10**12:
                raise ValueError("that's too big for me")
            return a ** b
        if type(node.op) in OPS:
            if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and b == 0:
                raise ZeroDivisionError
            return OPS[type(node.op)](a, b)
    if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "sqrt" and len(node.args) == 1:
        x = _work(node.args[0])
        if x < 0:
            raise ValueError("there's no real square root of a negative number")
        return x.sqrt()
    raise ValueError("I can't work that out")


def work_out(expression):
    if len(expression) > 200:
        raise ValueError("that's too long for me")
    return _work(ast.parse(expression.strip(), mode="eval"))


def say(x):
    """10000000000 becomes '10 billion', and 0.3333333 becomes 'about 0.333'."""
    if abs(x) >= 10**15:
        return f"about {x:.3e}".replace("e+", " times 10 to the ")
    for size, name in ((10**12, "trillion"), (10**9, "billion"), (10**6, "million")):
        if abs(x) >= size and x / size == round(x / size, 3):
            return f"{(x / size).normalize():f} {name}"
    short = round(x, 3)
    text = f"{short.normalize():,f}" if short else ("0" if x == 0 else f"{x:.2e}")
    return text if short == x else f"about {text}"


def answer(text):
    """The spoken answer to a plain sum, or None if it isn't one."""
    expression = to_expression(text)
    if not expression or not re.search(r"[+\-*/%]|sqrt", expression):
        return None
    try:
        return f"{say(work_out(expression)).capitalize()}."
    except ZeroDivisionError:
        return "You can't divide by zero. Even I won't try that one."
    except (ValueError, SyntaxError, InvalidOperation, OverflowError):
        return None
