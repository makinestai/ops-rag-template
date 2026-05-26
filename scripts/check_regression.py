#!/usr/bin/env python3
"""
check_regression.py — ベースラインと現在の評価結果の差分チェック

`total_score_mean` を比較し、変化率（%）に応じて warn / fail を判定。
CI（main マージ時）で使用。

Usage:
    python scripts/check_regression.py \
        --baseline evaluation/results/baseline_2026-XX.json \
        --current /tmp/current.json \
        --warn-threshold -5 \
        --fail-threshold -15

Exit codes:
    0 : OK または warn のみ
    1 : fail（fail-threshold を下回る）または baseline ファイル不在
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load_mean(path: Path) -> float:
    if not path.exists():
        sys.exit(f"❌ ファイル不在: {path}")
    d = json.loads(path.read_text(encoding="utf-8"))
    return d["aggregates"]["overall"]["total_score"]["mean"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Ops RAG 評価結果の差分チェック")
    parser.add_argument("--baseline", required=True, help="ベースライン JSON のパス")
    parser.add_argument("--current", required=True, help="現在の評価結果 JSON のパス")
    parser.add_argument("--warn-threshold", type=float, default=-5,
                        help="warn 閾値（%、負の値）")
    parser.add_argument("--fail-threshold", type=float, default=-15,
                        help="fail 閾値（%、負の値）")
    args = parser.parse_args()

    baseline_mean = load_mean(Path(args.baseline))
    current_mean = load_mean(Path(args.current))

    if baseline_mean <= 0:
        print(f"⚠️ ベースラインの平均点が 0 以下、比較不可: {baseline_mean}")
        return 0

    delta_pct = (current_mean - baseline_mean) / baseline_mean * 100
    print(f"baseline = {baseline_mean:.2f}")
    print(f"current  = {current_mean:.2f}")
    print(f"delta    = {delta_pct:+.2f}%")

    if delta_pct < args.fail_threshold:
        print(f"::error::品質劣化 FAIL: {delta_pct:.2f}% < fail-threshold {args.fail_threshold}%")
        return 1
    elif delta_pct < args.warn_threshold:
        print(f"::warning::品質劣化 WARN: {delta_pct:.2f}% < warn-threshold {args.warn_threshold}%")
        return 0
    else:
        print(f"✅ OK ({delta_pct:+.2f}%, threshold warn={args.warn_threshold}% fail={args.fail_threshold}%)")
        return 0


if __name__ == "__main__":
    sys.exit(main())
