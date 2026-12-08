"""Train the K-head MLP shot generator on the GA-labelled dataset (plan 5.15).

Example (from ``botmain``)::

    py -3 scripts/train_mlp.py --data data/mlp --epochs 50 --hidden 256
    py -3 scripts/train_mlp.py --data data/mlp --init models/mlp_v1.npz \
        --out models/mlp_v5.npz --epochs 60 --curve-weight 0.3

The script reads the ``train`` and ``val`` JSONL splits, trains with WTA loss
and Adam, then writes the weights (``.npz``), a model card and a training
report.  It does not touch the test splits; use ``scripts/eval_mlp.py`` for
those.  ``--init`` warm-starts from an existing model, which is how the curve
auxiliary loss is added without destabilising the family classifier.
``models/`` is not committed.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from gwbot.learning.encoding import INPUT_DIM  # noqa: E402
from gwbot.learning.mlp import (  # noqa: E402
    MLPConfig,
    ModelCard,
    fit,
    init_params,
    load_model,
    loss_and_grads,
    save_model,
)
from gwbot.learning.tensors import (  # noqa: E402
    FAMILY_NAMES,
    load_split_many,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data/mlp"))
    parser.add_argument("--out", type=Path, default=Path("models/mlp_v1.npz"))
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--hidden", type=int, default=256)
    parser.add_argument("--heads", type=int, default=5)
    parser.add_argument("--param-weight", type=float, default=1.0)
    parser.add_argument(
        "--curve-weight",
        type=float,
        default=0.0,
        help=(
            "weight of the curve-level auxiliary loss (0 disables it, which is "
            "the baseline; v4 used 0.1 and regressed)"
        ),
    )
    parser.add_argument(
        "--target-weight",
        type=float,
        default=0.0,
        help=(
            "weight of the target-point soft hit loss (0 disables it); "
            "penalises the predicted curve at the enemies the label killed"
        ),
    )
    parser.add_argument(
        "--target-region-width",
        type=float,
        default=2.0,
        help="half-width in world units of the enemy region for the target loss",
    )
    parser.add_argument(
        "--target-hit-radius",
        type=float,
        default=0.45,
        help="reporting-only hit radius in world units (7 px / 15.4)",
    )
    parser.add_argument(
        "--extra-data",
        type=Path,
        action="append",
        default=[],
        help=(
            "additional dataset root(s) with train/ and val/ JSONL shards, "
            "e.g. data/mlp_dagger for combined DAgger fine-tuning"
        ),
    )
    parser.add_argument("--max-labels", type=int, default=5)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--init",
        type=Path,
        default=None,
        help="warm-start from an existing .npz (architecture must match)",
    )
    parser.add_argument("--limit-train", type=int, default=0, help="0 = all")
    parser.add_argument("--limit-val", type=int, default=0, help="0 = all")
    parser.add_argument("--log-every", type=int, default=5)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.epochs < 1 or args.batch_size < 1 or args.lr <= 0:
        print("epochs, batch-size and lr must be positive", file=sys.stderr)
        return 2

    started = time.perf_counter()
    extra = tuple(args.extra_data)
    train = load_split_many(
        args.data,
        "train",
        extra=extra,
        limit=args.limit_train or None,
        max_labels=args.max_labels,
    )
    if train.size == 0:
        print(f"no train records under {args.data / 'train'}", file=sys.stderr)
        return 1
    val = load_split_many(
        args.data,
        "val",
        extra=extra,
        limit=args.limit_val or None,
        max_labels=args.max_labels,
    )
    if train.inputs.shape[1] != INPUT_DIM:
        print(
            f"unexpected input dimension {train.inputs.shape[1]}; regenerate the dataset",
            file=sys.stderr,
        )
        return 1

    config = MLPConfig(
        input_dim=int(train.inputs.shape[1]),
        hidden=args.hidden,
        heads=args.heads,
        param_weight=args.param_weight,
        curve_weight=args.curve_weight,
        target_weight=args.target_weight,
        target_region_width=args.target_region_width,
        target_hit_radius=args.target_hit_radius,
        seed=args.seed,
    )
    if args.init is not None:
        params, card = load_model(args.init)
        mismatched = [
            name
            for name in ("input_dim", "hidden", "heads", "families", "param_dim")
            if getattr(card.config, name) != getattr(config, name)
        ]
        if mismatched:
            print(
                f"{args.init}: architecture mismatch in {', '.join(mismatched)}; "
                f"expected {config}, got {card.config}",
                file=sys.stderr,
            )
            return 1
        print(f"warm start: {args.init} ({card.created_at})")
    else:
        params = init_params(config)
    initial, _, initial_stats = loss_and_grads(params, train, config)
    print(
        f"train={train.size} val={val.size} labels(train)={int(train.label_mask.sum())} "
        f"hidden={config.hidden} heads={config.heads} "
        f"curve_weight={config.curve_weight:g} "
        f"target_weight={config.target_weight:g} "
        f"initial_loss={initial:.4f} initial_family_acc={initial_stats['family_accuracy']:.3f}"
        + (
            f" initial_curve_mae={initial_stats['curve_mae']:.3f}"
            if "curve_mae" in initial_stats
            else ""
        )
        + (
            f" initial_target_mae={initial_stats['target_mae']:.3f}"
            if "target_mae" in initial_stats
            else ""
        )
    )

    def log(entry: dict) -> None:
        if entry["epoch"] % args.log_every == 0 or entry["epoch"] == args.epochs:
            text = (
                f"epoch {entry['epoch']:4d} train_loss={entry['train_loss']:.4f} "
                f"family_acc={entry['train_family_accuracy']:.3f}"
            )
            if "val_loss" in entry:
                text += (
                    f" val_loss={entry['val_loss']:.4f} "
                    f"val_family_acc={entry['val_family_accuracy']:.3f}"
                )
            if "val_curve_mae" in entry:
                text += f" val_curve_mae={entry['val_curve_mae']:.3f}"
            if "val_target_mae" in entry:
                text += f" val_target_mae={entry['val_target_mae']:.3f}"
            print(text, flush=True)

    history = fit(
        params,
        train,
        config,
        val=val if val.size else None,
        epochs=args.epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        seed=args.seed,
        log=log,
    )
    final_loss, _, final_stats = loss_and_grads(params, train, config)
    elapsed = time.perf_counter() - started

    card = ModelCard.from_config(config, created_at=_now())
    model_extra = {
        "dataset": str(args.data),
        "train_states": train.size,
        "val_states": val.size,
        "initial_loss": initial,
        "final_train_loss": final_loss,
        "families": list(FAMILY_NAMES),
        "trained_at": _now(),
        "elapsed_s": elapsed,
    }
    save_model(args.out, params, card, extra=model_extra)
    report = {
        "model": str(args.out),
        "created_at": _now(),
        "elapsed_s": round(elapsed, 1),
        "config": card.to_dict()["config"],
        "dataset": {
            "path": str(args.data),
            "extra_data": [str(item) for item in args.extra_data],
            "train": train.size,
            "val": val.size,
        },
        "initial_loss": initial,
        "final_train_loss": final_loss,
        "final_family_accuracy": final_stats["family_accuracy"],
        "final_curve_mae": final_stats.get("curve_mae"),
        "final_target_mae": final_stats.get("target_mae"),
        "final_target_hit_rate": final_stats.get("target_hit_rate"),
        "history": history.epochs,
    }
    report_path = args.out.with_suffix(".report.json")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        f"done: final_loss={final_loss:.4f} family_acc={final_stats['family_accuracy']:.3f} "
        + (
            f"curve_mae={final_stats['curve_mae']:.3f} "
            if "curve_mae" in final_stats
            else ""
        )
        + (
            f"target_mae={final_stats['target_mae']:.3f} "
            f"target_hit_rate={final_stats['target_hit_rate']:.3f} "
            if "target_mae" in final_stats
            else ""
        )
        + f"elapsed={elapsed:.1f}s"
    )
    print(f"model: {args.out}")
    print(f"report: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
