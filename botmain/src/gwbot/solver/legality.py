"""Hard-constraint checks for expressions handed to the game client.

The solver only generates text from four function families, so most legality
questions are settled by construction.  Two things still need an explicit
check because they depend on the *text* that will be typed:

* the client's token grammar.  Its parser lowercases, expands ``-`` into
  ``+ -``, rewrites ``exp`` as ``e^`` and silently drops unknown characters.
  A typo would therefore not raise an error in the game; it would quietly
  change the shot.  We parse the text with the same token set instead.
* finiteness over the actual firing interval.  ``Genome.evaluate`` clamps the
  exponent, the client does not, so a text that is finite for the solver can
  still overflow in the game.

Path-level constraints (no teammate hit, no NaN stop, bounded expression) are
checked on the result of :func:`gwbot.sim.simulate`.  They are applied to the
final candidates, not inside the search loop: rejecting every candidate that
crosses a teammate would remove useful exploratory steps, while the evaluator
already penalizes them.

The parser accepts the client's whole expression language (including
``sqrt``/``log``/``ln``/``cos``/``tan``) because a future family may use it.
It is deliberately strict about unknown identifiers and unbalanced
parentheses; the game is not.
"""

from __future__ import annotations

import math
from typing import Callable, Sequence

import numpy as np

from gwbot.sim import ShotContext

from .families import Genome

MAX_EXPRESSION_CHARS = 240

_FUNCTIONS: dict[str, Callable[[float], float]] = {
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "abs": abs,
    "exp": math.exp,
    "sqrt": math.sqrt,
    "log": math.log10,
    "ln": math.log,
}

_CONSTANTS: dict[str, float] = {"e": math.e, "pi": math.pi}


class ExpressionError(ValueError):
    """The text cannot be parsed by the game's token grammar."""


# Token kinds: ("num", float), ("x", None), ("const", name), ("func", name),
# ("op", char), ("(", None), (")", None).
Token = tuple[str, object]


def _scan(text: str) -> list[Token]:
    tokens: list[Token] = []
    i = 0
    lower = text.lower()
    while i < len(lower):
        ch = lower[i]
        if ch.isspace():
            i += 1
            continue
        if ch.isdigit() or ch == ".":
            start = i
            seen_dot = False
            while i < len(lower):
                current = lower[i]
                if current.isdigit():
                    i += 1
                elif current == "." and not seen_dot:
                    seen_dot = True
                    i += 1
                else:
                    break
            body = lower[start:i]
            if body == ".":
                raise ExpressionError(f"stray '.' at column {start}")
            # "2..5" would otherwise split into two numbers and silently turn
            # into an implicit multiplication.
            if i < len(lower) and lower[i] == ".":
                raise ExpressionError(f"malformed number at column {start}")
            tokens.append(("num", float(body)))
            continue
        if ch == "x":
            tokens.append(("x", None))
            i += 1
            continue
        if ch == "(":
            tokens.append(("(", None))
            i += 1
            continue
        if ch == ")":
            tokens.append((")", None))
            i += 1
            continue
        if ch in "+-*/^":
            tokens.append(("op", ch))
            i += 1
            continue
        if ch.isalpha():
            match = next(
                (name for name in _FUNCTIONS if lower.startswith(name, i)),
                None,
            )
            if match is not None:
                tokens.append(("func", match))
                i += len(match)
                continue
            match = next(
                (name for name in _CONSTANTS if lower.startswith(name, i)),
                None,
            )
            if match is not None:
                tokens.append(("const", match))
                i += len(match)
                continue
        raise ExpressionError(f"unknown character {ch!r} at column {i}")
    return tokens


class _Parser:
    def __init__(self, tokens: Sequence[Token]) -> None:
        self.tokens = list(tokens)
        self.index = 0

    def peek(self) -> Token | None:
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def take(self) -> Token:
        token = self.peek()
        if token is None:
            raise ExpressionError("unexpected end of expression")
        self.index += 1
        return token

    def parse(self) -> Callable[[float], float]:
        value = self.expr()
        if self.index != len(self.tokens):
            raise ExpressionError(f"unexpected token {self.peek()!r}")
        return value

    def expr(self) -> Callable[[float], float]:
        value = self.term()
        while True:
            token = self.peek()
            if token is None or token[0] != "op" or token[1] not in "+-":
                return value
            op = str(self.take()[1])
            right = self.term()
            if op == "+":
                left = value
                value = lambda x, a=left, b=right: a(x) + b(x)  # noqa: E731
            else:
                left = value
                value = lambda x, a=left, b=right: a(x) - b(x)  # noqa: E731

    def term(self) -> Callable[[float], float]:
        value = self.unary()
        while True:
            token = self.peek()
            if token is None:
                return value
            if token[0] == "op" and token[1] in "*/":
                op = str(self.take()[1])
                right = self.unary()
                left = value
                if op == "*":
                    value = lambda x, a=left, b=right: a(x) * b(x)  # noqa: E731
                else:
                    value = lambda x, a=left, b=right: a(x) / b(x)  # noqa: E731
                continue
            # Implicit multiplication: "2x", "2(x+1)", "sin(x)cos(x)".
            if self._starts_primary(token):
                right = self.unary()
                left = value
                value = lambda x, a=left, b=right: a(x) * b(x)  # noqa: E731
                continue
            return value

    @staticmethod
    def _starts_primary(token: Token) -> bool:
        return token[0] in ("num", "x", "const", "func", "(")

    def unary(self) -> Callable[[float], float]:
        token = self.peek()
        if token is not None and token[0] == "op" and token[1] in "+-":
            op = str(self.take()[1])
            inner = self.unary()
            if op == "+":
                return inner
            return lambda x, f=inner: -f(x)
        return self.power()

    def power(self) -> Callable[[float], float]:
        base = self.primary()
        token = self.peek()
        if token is not None and token[0] == "op" and token[1] == "^":
            self.take()
            exponent = self.unary()  # right-associative
            return lambda x, a=base, b=exponent: a(x) ** b(x)
        return base

    def primary(self) -> Callable[[float], float]:
        token = self.take()
        kind, value = token
        if kind == "num":
            number = float(value)
            return lambda _x, v=number: v
        if kind == "x":
            return lambda x: x
        if kind == "const":
            number = _CONSTANTS[str(value)]
            return lambda _x, v=number: v
        if kind == "func":
            if self.peek() is None or self.peek()[0] != "(":
                raise ExpressionError(f"{value} needs parentheses")
            self.take()
            argument = self.expr()
            closing = self.take()
            if closing[0] != ")":
                raise ExpressionError("missing ')'")
            function = _FUNCTIONS[str(value)]
            return lambda x, f=function, a=argument: f(a(x))
        if kind == "(":
            inner = self.expr()
            closing = self.take()
            if closing[0] != ")":
                raise ExpressionError("missing ')'")
            return inner
        raise ExpressionError(f"unexpected token {token!r}")


def compile_expression(text: str) -> Callable[[float], float]:
    """Parse ``text`` with the client's token grammar and return f(x)."""
    stripped = text.strip()
    if not stripped:
        raise ExpressionError("empty expression")
    return _Parser(_scan(stripped)).parse()


def evaluate_safely(function: Callable[[float], float], x: float) -> float:
    try:
        value = float(function(x))
    except (ArithmeticError, ValueError, OverflowError):
        return math.nan
    return value if math.isfinite(value) else math.nan


def expression_problems(
    text: str,
    *,
    max_chars: int = MAX_EXPRESSION_CHARS,
) -> list[str]:
    """Return every reason ``text`` cannot be typed safely (empty if legal)."""
    problems: list[str] = []
    if not text.strip():
        return ["empty expression"]
    if len(text) > max_chars:
        problems.append(f"expression has {len(text)} characters (> {max_chars})")
    try:
        compile_expression(text)
    except ExpressionError as exc:
        problems.append(f"parser: {exc}")
    return problems


def _facing_range(context: ShotContext) -> tuple[float, float]:
    """World-facing x from the shooter to the far edge of the plane.

    In the facing frame the shot always travels towards +x, and the origin
    cross is the plane centre, so the far edge is always +25 (for the 770 px
    plane).  The shooter's facing x is negative on its own side.
    """
    rules = context.rules
    far = rules.plane_width_px / (2.0 * rules.px_per_unit)
    return context.shooter_facing_x, far


def genome_problems(
    genome: Genome,
    context: ShotContext,
    *,
    samples: int = 400,
    max_chars: int = MAX_EXPRESSION_CHARS,
) -> list[str]:
    """Check the exact text the player would type for this shooter."""
    text = genome.expression_at(context.shooter_facing_x)
    problems = expression_problems(text, max_chars=max_chars)
    if problems:
        return problems

    function = compile_expression(text)
    start, far = _facing_range(context)
    if far <= start:
        return ["no firing range in front of the shooter"]
    us = np.linspace(start, far, max(2, samples))
    finite = 0
    for x in us:
        if math.isfinite(evaluate_safely(function, float(x))):
            finite += 1
    if finite != len(us):
        problems.append(
            f"expression is non-finite on {len(us) - finite}/{len(us)} samples "
            "of the firing interval"
        )
    return problems


def trajectory_problems(
    trajectory,
    *,
    friendly_hits: int,
    allow_friendly: bool = False,
    max_steps: int = 20000,
) -> list[str]:
    """Path-level hard constraints for a candidate that will be offered."""
    problems: list[str] = []
    if trajectory.stop_reason == "nan":
        problems.append("trajectory stops on a non-finite value")
    if trajectory.stop_reason == "max_steps":
        problems.append(f"trajectory hit the {max_steps}-step cap")
    if friendly_hits and not allow_friendly:
        problems.append(f"hits {friendly_hits} teammate(s)")
    return problems
