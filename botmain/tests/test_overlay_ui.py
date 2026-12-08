"""Pure helpers of the live overlay panel (no window is created)."""

from __future__ import annotations

import sys
import types
from pathlib import Path

import cv2
import numpy as np
import pytest

pytest.importorskip("tkinter")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import overlay  # noqa: E402
from gwbot.sim import ShotContext, ShotTarget  # noqa: E402


def test_parse_team_accepts_commas_and_semicolons() -> None:
    assert overlay.parse_team("1, 2;3") == {1, 2, 3}
    assert overlay.parse_team("") == set()


@pytest.mark.parametrize("text", ["1,x", "-2"])
def test_parse_team_rejects_bad_indices(text: str) -> None:
    with pytest.raises(ValueError):
        overlay.parse_team(text)


def _frame(*, active: bool) -> np.ndarray:
    frame = np.zeros((620, 800, 3), dtype=np.uint8)
    x0, y0, x1, y1 = overlay.FORMULA_BOX
    frame[y0:y1, x0:x1] = 255 if active else 180
    x0, y0, x1, y1 = overlay.FIRE_BUTTON
    frame[y0:y1, x0:x1] = (0, 200, 255) if active else (150, 150, 150)
    return frame


def test_fire_ready_tracks_formula_and_button_state() -> None:
    assert overlay.fire_ready(_frame(active=True)) is True
    assert overlay.fire_ready(_frame(active=False)) is False


def test_occluded_ring_fallback_finds_partial_ring() -> None:
    frame = np.full((200, 300, 3), 255, dtype=np.uint8)
    cv2.circle(frame, (150, 100), 10, (106, 106, 255), 1)
    # A black obstacle hides the right half of the ring.
    frame[85:116, 150:170] = 0
    soldiers = [types.SimpleNamespace(index=0, px=150.0, py=100.0)]
    ring = overlay.find_active_ring_fallback(
        frame, (0, 0, 300, 200), soldiers
    )
    assert ring is not None
    assert abs(ring[0] - 150.0) <= 12.0
    assert abs(ring[1] - 100.0) <= 12.0


def test_waiting_message_translates_common_capture_errors() -> None:
    assert "大厅" in overlay.waiting_message(ValueError("no soldiers detected"))
    assert "窗口" in overlay.waiting_message(
        ValueError("Game window not found; start it")
    )


def test_resolve_allies_supports_team_and_solo() -> None:
    assert overlay.resolve_allies({1, 2, 3}, 2, 4, solo=False) == {1, 3}
    assert overlay.resolve_allies({1, 2, 3}, 2, 4, solo=True) == set()


def test_reindex_left_to_right_orders_soldiers_by_x() -> None:
    soldiers = [
        types.SimpleNamespace(index=7, px=300.0, py=100.0),
        types.SimpleNamespace(index=2, px=100.0, py=120.0),
        types.SimpleNamespace(index=5, px=200.0, py=110.0),
    ]
    ordered = overlay.reindex_left_to_right(soldiers)
    assert [soldier.index for soldier in ordered] == [0, 1, 2]
    assert [soldier.px for soldier in ordered] == [100.0, 200.0, 300.0]


def test_infer_facing_uses_enemy_majority() -> None:
    soldiers = [
        types.SimpleNamespace(index=0, px=400),
        types.SimpleNamespace(index=1, px=350),
        types.SimpleNamespace(index=2, px=450),
        types.SimpleNamespace(index=3, px=500),
    ]
    assert overlay.infer_facing(soldiers, 0, {1}) == 1
    assert overlay.infer_facing(soldiers, 0, {2, 3}) == -1


def test_infer_side_allies_uses_shooter_half() -> None:
    soldiers = [
        types.SimpleNamespace(index=index, px=px)
        for index, px in enumerate((100, 200, 300, 500, 600))
    ]
    assert overlay.infer_side_allies(soldiers, 0) == {1, 2}
    assert overlay.infer_side_allies(soldiers, 4) == {3}
    # Team 2 spawns at x >= 392; a shooter at 390 must still be on the right.
    boundary = [
        types.SimpleNamespace(index=0, px=390),
        types.SimpleNamespace(index=1, px=450),
        types.SimpleNamespace(index=2, px=200),
    ]
    assert overlay.infer_side_allies(boundary, 0) == {1}


def test_resolve_allies_refuses_ambiguous_multi_soldier_frame() -> None:
    with pytest.raises(overlay.TurnError):
        overlay.resolve_allies(set(), 0, 4, solo=False)
    with pytest.raises(overlay.TurnError):
        overlay.resolve_allies({0}, 0, 4, solo=False)
    assert overlay.resolve_allies(set(), 0, 2, solo=False) == set()


def test_place_window_survives_missing_game(monkeypatch) -> None:
    fake = types.ModuleType("game_window")

    def missing() -> int:
        raise SystemExit("Graphwar window not found")

    fake.find_game_window = missing  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "game_window", fake)

    class Root:
        geometry_spec = ""

        def winfo_screenwidth(self) -> int:
            return 1920

        def winfo_screenheight(self) -> int:
            return 1080

        def geometry(self, spec: str) -> None:
            self.geometry_spec = spec

        def minsize(self, _width: int, _height: int) -> None:
            pass

    class App:
        root = Root()

    overlay.OverlayApp._place_window(App())  # type: ignore[arg-type]
    assert "+" in App.root.geometry_spec


def test_ripple_augmentation_turns_one_hit_into_a_pair() -> None:
    origin = (400.0, 240.0)
    ppu = 15.4
    context = ShotContext(
        shooter_px=origin,
        origin_px=origin,
        facing=1,
        targets=(
            ShotTarget(origin[0] + 8.0 * ppu, origin[1]),
            ShotTarget(origin[0] + 12.0 * ppu, origin[1] + 2.0 * ppu),
        ),
    )
    flat = overlay.compile_expression("0")
    base = overlay.CandidateView(
        rank=1,
        expression="0",
        hits=(0,),
        friendly=0,
        angle=0.0,
        family="poly",
        score=10.0,
        trajectory=overlay.simulate(
            overlay._vector_curve(flat), context, scalar=flat
        ),
    )
    extras = overlay.oscillate_candidates(
        context, [base], [1, 2], set()
    )
    assert extras
    assert all(extra.friendly == 0 for extra in extras)
    assert max(len(extra.hits) for extra in extras) == 2
    assert all(extra.source.endswith("+ripple") for extra in extras)
    # The anchor enemy survives unchanged: a variant that only reaches the
    # far enemy is not useful here, so at least the pair must be covered.
    assert any(set(extra.hits) == {1, 2} for extra in extras)
