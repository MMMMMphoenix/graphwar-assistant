"""Perception benchmark: label templates, evaluation, synthetic self-test.

Subcommands:

    template   run the detector on saved frames and write editable JSON labels
    evaluate   compare the detector with verified labels and report metrics
    synthetic  generate frames with exact labels and evaluate the harness

Label JSON lives in capture pixels, so a human can correct it by looking at
the frame.  Set ``"verified": true`` after correcting; evaluation aggregates
only verified frames.  Acceptance thresholds follow plan 10.8 (soldier recall
>= 98%, precision >= 98%, centre median <= 2 px).

Usage (from botmain):

    py -3 scripts/perception_benchmark.py template \
        --frames debug/debug/live_check2.png,debug/debug/ga_battle1.png \
        --data data/perception_benchmark
    py -3 scripts/perception_benchmark.py evaluate --data data/perception_benchmark
    py -3 scripts/perception_benchmark.py synthetic --count 5 --data debug/perception_synthetic
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT / "src",):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from gwbot.perception import state as perception  # noqa: E402
from gwbot.perception.benchmark import (  # noqa: E402
    detection_pixels,
    evaluate_frame,
    summarize,
)

RECT = (60, 40, 830, 490)  # synthetic plot rect (x0, y0, x1, y1)


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def _round_points(points, digits: int = 2) -> list[list[float]]:
    return [[round(float(value), digits) for value in point] for point in points]


def template(args) -> int:
    data = args.data
    (data / "frames").mkdir(parents=True, exist_ok=True)
    (data / "labels").mkdir(parents=True, exist_ok=True)
    paths = [Path(item.strip()) for item in args.frames.split(",") if item.strip()]
    written = skipped = 0
    for path in paths:
        label_path = data / "labels" / f"{path.stem}.json"
        if label_path.exists() and not args.force:
            existing = _load_json(label_path)
            if existing.get("verified"):
                print(f"skip verified label: {label_path}")
                skipped += 1
                continue
        try:
            state, frame = perception.analyze_image(str(path))
        except Exception as exc:  # noqa: BLE001 - benchmark scanning
            print(f"skip {path}: {exc}")
            skipped += 1
            continue
        detection = detection_pixels(state, frame.shape[:2])
        frame_path = data / "frames" / path.name
        if not frame_path.exists():
            shutil.copyfile(path, frame_path)
        label = {
            "frame": path.name,
            "image_size": [int(frame.shape[1]), int(frame.shape[0])],
            "plot_rect": [int(value) for value in detection["plot_rect"]],
            "soldiers": _round_points(detection["soldiers"]),
            "obstacles": _round_points(detection["obstacles"]),
            "verified": False,
            "notes": (
                "Generated from the current detector. Correct soldier and "
                "obstacle centres by eye, then set verified=true. Coordinates "
                "are capture pixels (the same as the saved frame)."
            ),
        }
        _write_json(label_path, label)
        written += 1
        print(f"template: {label_path} ({len(label['soldiers'])} soldiers)")
    print(f"templates written={written} skipped={skipped}")
    return 0


def _evaluate_data(data: Path, args) -> tuple[list[dict], dict]:
    label_dir = data / "labels"
    frame_dir = data / "frames"
    rows: list[dict] = []
    for label_path in sorted(label_dir.glob("*.json")):
        label = _load_json(label_path)
        frame_path = frame_dir / label.get("frame", label_path.stem + ".png")
        if not frame_path.exists():
            print(f"skip {label_path}: missing frame {frame_path}")
            continue
        try:
            state, _frame = perception.analyze_image(str(frame_path))
        except Exception as exc:  # noqa: BLE001
            print(f"skip {label_path}: {exc}")
            continue
        detection = detection_pixels(state, (0, 0))
        row = evaluate_frame(
            label,
            detection,
            soldier_match_px=args.soldier_match_px,
            obstacle_match_px=args.obstacle_match_px,
        )
        rows.append(row)
        status = "verified" if row["verified"] else "RAW"
        print(
            f"{row['frame']:24s} [{status}] "
            f"soldiers r={row['soldiers']['recall']:.3f} "
            f"p={row['soldiers']['precision']:.3f} "
            f"err_med={row['soldiers']['centre_error_median_px']:.2f}px "
            f"| obstacles r={row['obstacles']['recall']:.3f} "
            f"p={row['obstacles']['precision']:.3f} "
            f"rect_err={row['plot_rect_error_px']}"
        )
    return rows, summarize(rows)


def evaluate(args) -> int:
    rows, summary = _evaluate_data(args.data, args)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "rows.json").write_text(
        json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (args.out / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(
        f"verified_frames={summary.get('verified_frames', 0)} "
        f"soldier_recall={summary.get('soldier_recall', 0):.3f} "
        f"precision={summary.get('soldier_precision', 0):.3f} "
        f"centre_median={summary.get('soldier_centre_error_median_px', 0):.2f}px "
        f"obstacle_recall={summary.get('obstacle_recall', 0):.3f} "
        f"obstacle_precision={summary.get('obstacle_precision', 0):.3f}"
    )
    if summary.get("verified_frames", 0) == 0:
        print("no verified labels yet; edit labels/*.json and set verified=true")
        return 2
    failed = []
    if summary["soldier_recall"] < args.min_soldier_recall:
        failed.append("soldier_recall")
    if summary["soldier_precision"] < args.min_soldier_precision:
        failed.append("soldier_precision")
    if summary["soldier_centre_error_median_px"] > args.max_centre_median:
        failed.append("centre_median")
    if failed:
        print(f"FAIL: {', '.join(failed)}")
        return 1
    print("PASS")
    return 0


def _make_synthetic_frame(seed: int) -> tuple[np.ndarray, dict]:
    rng = np.random.default_rng(seed)
    frame = np.full((600, 900, 3), 90, dtype=np.uint8)
    x0, y0, x1, y1 = RECT
    cv2.rectangle(frame, (x0, y0), (x1, y1), (255, 255, 255), thickness=-1)
    colours = [(0, 0, 255), (255, 0, 0), (0, 200, 0), (0, 200, 200)]
    soldiers: list[list[float]] = []
    for index in range(4):
        for _ in range(50):
            px = float(rng.uniform(x0 + 40, x1 - 40))
            py = float(rng.uniform(y0 + 40, y1 - 40))
            if all(
                (px - sx) ** 2 + (py - sy) ** 2 > 70**2
                for sx, sy in soldiers
            ):
                break
        cv2.circle(
            frame,
            (int(px), int(py)),
            7,
            colours[index % len(colours)],
            thickness=-1,
            lineType=cv2.LINE_AA,
        )
        soldiers.append([px, py])
    obstacles: list[list[float]] = []
    for _ in range(6):
        for _ in range(80):
            px = float(rng.uniform(x0 + 50, x1 - 50))
            py = float(rng.uniform(y0 + 50, y1 - 50))
            radius = float(rng.uniform(15, 40))
            if any(
                np.hypot(px - sx, py - sy) < radius + 25
                for sx, sy in soldiers
            ):
                continue
            if any(
                np.hypot(px - ox, py - oy) < radius + oradius + 5
                for ox, oy, oradius in obstacles
            ):
                continue
            break
        cv2.circle(
            frame,
            (int(px), int(py)),
            int(radius),
            (0, 0, 0),
            thickness=-1,
            lineType=cv2.LINE_AA,
        )
        obstacles.append([px, py, radius])
    label = {
        "frame": f"synthetic_{seed:03d}.png",
        "image_size": [frame.shape[1], frame.shape[0]],
        "plot_rect": list(RECT),
        "soldiers": soldiers,
        "obstacles": obstacles,
        "verified": True,
        "notes": "synthetic exact labels for harness self-test",
    }
    return frame, label


def synthetic(args) -> int:
    data = args.data
    (data / "frames").mkdir(parents=True, exist_ok=True)
    (data / "labels").mkdir(parents=True, exist_ok=True)
    for index in range(args.count):
        frame, label = _make_synthetic_frame(args.seed + index)
        cv2.imwrite(str(data / "frames" / label["frame"]), frame)
        _write_json(data / "labels" / f"synthetic_{args.seed + index:03d}.json", label)
    args.data = data
    return evaluate(args)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    tpl = sub.add_parser("template", help="write editable labels from detections")
    tpl.add_argument("--frames", required=True, help="comma-separated PNG paths")
    tpl.add_argument(
        "--data", type=Path, default=ROOT / "data" / "perception_benchmark"
    )
    tpl.add_argument("--force", action="store_true", help="overwrite labels")
    tpl.set_defaults(func=template)

    ev = sub.add_parser("evaluate", help="score detections against labels")
    ev.add_argument(
        "--data", type=Path, default=ROOT / "data" / "perception_benchmark"
    )
    ev.add_argument(
        "--out", type=Path, default=ROOT / "debug" / "perception_benchmark"
    )
    ev.add_argument("--soldier-match-px", type=float, default=20.0)
    ev.add_argument("--obstacle-match-px", type=float, default=40.0)
    ev.add_argument("--min-soldier-recall", type=float, default=0.98)
    ev.add_argument("--min-soldier-precision", type=float, default=0.98)
    ev.add_argument("--max-centre-median", type=float, default=2.0)
    ev.set_defaults(func=evaluate)

    syn = sub.add_parser("synthetic", help="self-test the harness on exact labels")
    syn.add_argument("--count", type=int, default=5)
    syn.add_argument("--seed", type=int, default=0)
    syn.add_argument(
        "--data", type=Path, default=ROOT / "debug" / "perception_synthetic"
    )
    syn.add_argument(
        "--out", type=Path, default=ROOT / "debug" / "perception_synthetic_eval"
    )
    syn.add_argument("--soldier-match-px", type=float, default=20.0)
    syn.add_argument("--obstacle-match-px", type=float, default=40.0)
    syn.add_argument("--min-soldier-recall", type=float, default=0.98)
    syn.add_argument("--min-soldier-precision", type=float, default=0.98)
    syn.add_argument("--max-centre-median", type=float, default=2.0)
    syn.set_defaults(func=synthetic)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
