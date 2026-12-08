"""Function families for the genetic solver.

Every family is anchored at the shooter: f(0) = 0.  Graphwar draws the graph in
shooter-relative coordinates, so a candidate that does not pass through the
origin cannot start at the soldier.  The offset term is therefore derived from
the other parameters instead of being searched.

This module only knows the mathematical representation.  Whether a candidate
is legal, hits a target, or is worth recommending is decided by an evaluator
(see ``objective.py``) backed by the calibrated simulator later.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Iterable

import numpy as np

MAX_POLY_DEGREE = 5
MIN_POLY_DEGREE = 1
POLY_COEFF_BOUND = 8.0

PARAM_BOUNDS: dict["Family", tuple[tuple[float, float], ...]] = {}


class Family(str, Enum):
    POLY = "poly"
    SIN = "sin"
    ABS = "abs"
    EXP = "exp"
    # A broad polynomial trend with a small high-frequency sine riding on it:
    # f(x) = c1*x + c2*x^2 + a*sin(w*x + phi).  The trend carries the shot
    # towards the enemy group; the ripple sweeps vertically around it so one
    # arc can cross several soldiers at different heights.
    RIPPLE = "ripple"
    # Deterministic piecewise-linear path from solver/path.py.  It is not
    # drawn by the random GA; its parameters are the knot coordinates and its
    # text is a sum of abs() terms.
    PATH = "path"


PARAM_BOUNDS[Family.SIN] = ((-20.0, 20.0), (0.01, 3.0), (-2.0 * math.pi, 2.0 * math.pi))
PARAM_BOUNDS[Family.ABS] = ((-20.0, 20.0), (-30.0, 30.0))
PARAM_BOUNDS[Family.EXP] = ((-20.0, 20.0), (-0.8, 0.8), (-30.0, 30.0))
# (c1, c2, amplitude, angular frequency, phase).  The quadratic curvature is
# kept small on purpose: this family is a trend plus a ripple, not a free cubic.
PARAM_BOUNDS[Family.RIPPLE] = (
    (-8.0, 8.0),
    (-0.5, 0.5),
    (0.0, 6.0),
    (0.5, 8.0),
    (-2.0 * math.pi, 2.0 * math.pi),
)


def _fmt(value: float) -> str:
    if abs(value) < 5e-7:
        return "0"
    text = f"{value:.5f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _mul(value: float, body: str) -> str:
    if abs(value - 1.0) < 5e-7:
        return body
    if abs(value + 1.0) < 5e-7:
        return f"-{body}"
    return f"{_fmt(value)}*{body}"


def _add_offset(expr: str, offset: float) -> str:
    if abs(offset) < 5e-7:
        return expr
    sign = "+" if offset > 0 else "-"
    return f"{expr} {sign} {_fmt(abs(offset))}"


def _x_minus(shift: float) -> str:
    if abs(shift) < 5e-7:
        return "x"
    if shift > 0:
        return f"x - {_fmt(shift)}"
    return f"x + {_fmt(-shift)}"


def _shifted_x(shift: float) -> str:
    """Parenthesised ``x - shift`` for the game's world-frame expression."""
    body = _x_minus(shift)
    return body if abs(shift) < 5e-7 else f"({body})"


def _poly_text(coeffs: Iterable[float], variable: str) -> str:
    """Join ``c1*variable + c2*variable^2 + ...`` without zero terms."""
    terms: list[str] = []
    for power, coeff in enumerate(coeffs, start=1):
        if abs(coeff) < 5e-7:
            continue
        body = variable if power == 1 else f"{variable}^{power}"
        term = _mul(abs(coeff), body)
        if not terms:
            terms.append(term if coeff > 0 else f"-{term}")
        else:
            terms.append(f"{'+' if coeff > 0 else '-'} {term}")
    return " ".join(terms)


def _join_terms(left: str, right: str, right_negative: bool = False) -> str:
    if not left:
        return f"-{right}" if right_negative else right
    if not right:
        return left
    return f"{left} {'-' if right_negative else '+'} {right}"


def _ripple_text(amplitude: float, frequency: float, phase: float, variable: str) -> str:
    """Text for ``a*sin(w*variable + phi)`` (empty when the ripple is zero)."""
    if abs(amplitude) < 5e-7:
        return ""
    body = f"sin({_add_offset(_mul(frequency, variable), phase)})"
    return _mul(abs(amplitude), body)


def _x_plus(shift: float) -> str:
    if abs(shift) < 5e-7:
        return "x"
    if shift > 0:
        return f"x + {_fmt(shift)}"
    return f"x - {_fmt(-shift)}"


@dataclass(frozen=True)
class Genome:
    """One candidate expression in shooter-relative coordinates."""

    family: Family
    params: tuple[float, ...]
    degree: int = 0

    @property
    def complexity(self) -> int:
        if self.family is Family.POLY:
            return len(self.params) + 1
        if self.family is Family.RIPPLE:
            return 6
        return 4 if self.family in (Family.SIN, Family.EXP) else 3

    def offset(self) -> float:
        """The derived constant that makes f(0) == 0."""
        if self.family is Family.POLY:
            return 0.0
        if self.family is Family.SIN:
            a, _b, c = self.params
            return -a * math.sin(c)
        if self.family is Family.ABS:
            a, b = self.params
            return -a * abs(b)
        if self.family is Family.RIPPLE:
            _c1, _c2, a, _w, phi = self.params
            return -a * math.sin(phi)
        a, b, c = self.params
        return -a * math.exp(float(np.clip(-b * c, -50.0, 50.0)))

    def evaluate(self, x: Iterable[float] | float) -> np.ndarray:
        xs = np.asarray(x, dtype=float)
        if self.family is Family.POLY:
            coeffs = np.concatenate(([0.0], np.asarray(self.params, dtype=float)))
            return np.polynomial.polynomial.polyval(xs, coeffs)
        if self.family is Family.SIN:
            a, b, c = self.params
            return a * np.sin(b * xs + c) + self.offset()
        if self.family is Family.ABS:
            a, b = self.params
            return a * np.abs(xs - b) + self.offset()
        if self.family is Family.RIPPLE:
            c1, c2, a, w, _phi = self.params
            return c1 * xs + c2 * xs * xs + a * np.sin(w * xs + _phi) + self.offset()
        a, b, c = self.params
        exponent = np.clip(b * (xs - c), -50.0, 50.0)
        return a * np.exp(exponent) + self.offset()

    def evaluate_scalar(self, x: float) -> float:
        """Scalar version of :meth:`evaluate` without numpy overhead."""
        try:
            if self.family is Family.POLY:
                value = x
                total = 0.0
                for coeff in self.params:
                    total += coeff * value
                    value *= x
                return total
            if self.family is Family.SIN:
                a, b, c = self.params
                return a * math.sin(b * x + c) - a * math.sin(c)
            if self.family is Family.ABS:
                a, b = self.params
                return a * abs(x - b) - a * abs(b)
            if self.family is Family.RIPPLE:
                c1, c2, a, w, phi = self.params
                return (
                    c1 * x
                    + c2 * x * x
                    + a * math.sin(w * x + phi)
                    - a * math.sin(phi)
                )
            a, b, c = self.params
            exponent = max(-50.0, min(50.0, b * (x - c)))
            offset = -a * math.exp(max(-50.0, min(50.0, -b * c)))
            return a * math.exp(exponent) + offset
        except (OverflowError, ValueError):
            return math.inf

    def expression(self) -> str:
        if self.family is Family.POLY:
            return self._poly_expression()
        if self.family is Family.SIN:
            a, b, c = self.params
            body = f"sin({_mul(b, 'x')} {'+' if c >= 0 else '-'} {_fmt(abs(c))})"
            return _add_offset(_mul(a, body), self.offset())
        if self.family is Family.ABS:
            a, b = self.params
            return _add_offset(_mul(a, f"abs({_x_minus(b)})"), self.offset())
        if self.family is Family.RIPPLE:
            c1, c2, a, w, phi = self.params
            trend = _poly_text((c1, c2), "x")
            ripple = _ripple_text(a, w, phi, "x")
            body = _join_terms(trend, ripple, right_negative=a < 0) or "0"
            return _add_offset(body, self.offset())
        a, b, c = self.params
        inner = _mul(b, f"({_x_minus(c)})")
        return _add_offset(_mul(a, f"exp({inner})"), self.offset())

    def expression_at(self, shooter_x: float) -> str:
        """Expression to type into the game when the shooter is at ``x``.

        The game's ``x`` is the world/facing-frame coordinate; the genome is
        anchored at the shooter.  Substituting ``x -> (x - shooter_x)`` maps
        one to the other.  A constant term is omitted on purpose: the game
        shifts the curve vertically so it leaves the soldier's circle, which
        cancels any additive constant.
        """
        shifted = _shifted_x(shooter_x)
        if self.family is Family.POLY:
            terms: list[str] = []
            for power, coeff in enumerate(self.params, start=1):
                if abs(coeff) < 5e-7:
                    continue
                body = shifted if power == 1 else f"{shifted}^{power}"
                term = _mul(abs(coeff), body)
                if not terms:
                    terms.append(term if coeff > 0 else f"-{term}")
                else:
                    terms.append(f"{'+' if coeff > 0 else '-'} {term}")
            return " ".join(terms) if terms else "0"

        if self.family is Family.SIN:
            a, b, c = self.params
            body = f"sin({_add_offset(_mul(b, shifted), c)})"
            return _mul(a, body)
        if self.family is Family.ABS:
            a, b = self.params
            return _mul(a, f"abs({_add_offset(shifted, -b)})")
        if self.family is Family.RIPPLE:
            c1, c2, a, w, phi = self.params
            trend = _poly_text((c1, c2), shifted)
            ripple = _ripple_text(a, w, phi, shifted)
            return _join_terms(trend, ripple, right_negative=a < 0) or "0"
        a, b, c = self.params
        inner = _mul(b, f"({_add_offset(shifted, -c)})")
        return _mul(a, f"exp({inner})")

    def _poly_expression(self) -> str:
        terms: list[str] = []
        for power, coeff in enumerate(self.params, start=1):
            if abs(coeff) < 5e-7:
                continue
            body = "x" if power == 1 else f"x^{power}"
            term = _mul(abs(coeff), body)
            if not terms:
                terms.append(term if coeff > 0 else f"-{term}")
            else:
                terms.append(f"{'+' if coeff > 0 else '-'} {term}")
        return " ".join(terms) if terms else "0"

    def key(self) -> tuple:
        return (self.family.value, self.degree, tuple(round(p, 8) for p in self.params))


def bounds(genome: Genome) -> tuple[tuple[float, float], ...]:
    if genome.family is Family.POLY:
        return tuple((-POLY_COEFF_BOUND, POLY_COEFF_BOUND) for _ in genome.params)
    if genome.family is Family.PATH:
        # Path genomes are built, not mutated by the GA.
        return ()
    return PARAM_BOUNDS[genome.family]


def _clip(value: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, value))


def _finite(value: float, fallback: float = 0.0) -> float:
    return value if math.isfinite(value) else fallback


def repair(genome: Genome) -> Genome:
    """Return a legal genome, clipping parameters and fixing degenerate terms."""
    if genome.family is Family.PATH:
        return genome
    if genome.family is Family.POLY:
        degree = int(_clip(round(genome.degree or len(genome.params)), MIN_POLY_DEGREE, MAX_POLY_DEGREE))
        params = list(genome.params[:degree])
        params.extend([0.0] * (degree - len(params)))
        params = [_clip(_finite(p), -POLY_COEFF_BOUND, POLY_COEFF_BOUND) for p in params]
        if all(abs(p) < 1e-9 for p in params):
            params[0] = 0.1
        return Genome(Family.POLY, tuple(params), degree)

    lo_hi = PARAM_BOUNDS[genome.family]
    params = list(genome.params)
    while len(params) < len(lo_hi):
        params.append(0.0)
    params = params[: len(lo_hi)]
    repaired = [
        _clip(_finite(p), lo, hi) for p, (lo, hi) in zip(params, lo_hi)
    ]

    if genome.family is Family.SIN:
        a, b, c = repaired
        if abs(b) < 0.01:
            b = 0.01
        repaired = [a, b, c]
    elif genome.family is Family.EXP:
        a, b, c = repaired
        if abs(b) < 0.01:
            b = 0.01 if b >= 0 else -0.01
        repaired = [a, b, c]
    elif genome.family is Family.RIPPLE:
        c1, c2, amplitude, frequency, phase = repaired
        if abs(frequency) < 0.5:
            frequency = 0.5
        amplitude = abs(amplitude)
        if abs(c1) < 1e-9 and abs(c2) < 1e-9 and amplitude < 1e-9:
            c1 = 0.1
        repaired = [c1, c2, amplitude, frequency, phase]

    return Genome(genome.family, tuple(repaired), 0)


def random_genome(family: Family, rng: np.random.Generator) -> Genome:
    if family is Family.PATH:
        raise ValueError("path genomes are built by solver/path.py, not drawn")
    if family is Family.POLY:
        degree = int(rng.integers(MIN_POLY_DEGREE, 4))
        params = rng.uniform(-3.0, 3.0, size=degree)
        params[1:] *= 0.08
        return repair(Genome(family, tuple(float(p) for p in params), degree))

    if family is Family.SIN:
        a = float(rng.uniform(-10.0, 10.0))
        b = float(rng.uniform(0.05, 1.5))
        c = float(rng.uniform(-math.pi, math.pi))
        return repair(Genome(family, (a, b, c)))

    if family is Family.ABS:
        a = float(rng.uniform(-8.0, 8.0))
        b = float(rng.uniform(-15.0, 15.0))
        return repair(Genome(family, (a, b)))

    if family is Family.RIPPLE:
        c1 = float(rng.uniform(-3.0, 3.0))
        c2 = float(rng.uniform(-0.12, 0.12))
        amplitude = float(rng.uniform(0.2, 2.4))
        frequency = float(rng.uniform(1.2, 6.0))
        phase = float(rng.uniform(-math.pi, math.pi))
        return repair(Genome(family, (c1, c2, amplitude, frequency, phase)))

    a = float(rng.uniform(-12.0, 12.0))
    b = float(rng.uniform(-0.35, 0.35))
    c = float(rng.uniform(-15.0, 15.0))
    return repair(Genome(family, (a, b, c)))
