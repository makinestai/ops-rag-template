#!/usr/bin/env python3
"""
compare_modes.py — A 段階 (direct) と B 段階 (dify) baseline JSON の比較表生成

evaluate.py が出力する 2 つの baseline JSON を読み込み、5 軸 + カテゴリ別の
比較表を Markdown 形式で出力する。Zenn 2 記事の核素材になる差分表を作る目的。

使い方:
    python scripts/compare_modes.py \\
        --direct evaluation/results/baseline_2026-05_direct.json \\
        --dify   evaluation/results/baseline_2026-05_dify.json \\
        --output evaluation/results/comparison_2026-05.md

    # 標準出力に出すなら --output 省略
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load_baseline(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def fmt_diff(direct: float, dify: float, lower_is_better: bool = False) -> str:
    """差分（B - A）を符号付きで整形。改善方向は ✅、悪化は ⚠️ を付ける。"""
    diff = dify - direct
    if abs(diff) < 0.01:
        return "±0"
    sign = "+" if diff > 0 else ""
    if lower_is_better:
        marker = "✅" if diff < 0 else "⚠️"
    else:
        marker = "✅" if diff > 0 else "⚠️"
    return f"{sign}{diff:.2f} {marker}"


def fmt_pct_diff(direct: float, dify: float, lower_is_better: bool = False) -> str:
    if direct == 0:
        return "n/a"
    pct = (dify - direct) / direct * 100
    if abs(pct) < 0.5:
        return "±0%"
    sign = "+" if pct > 0 else ""
    if lower_is_better:
        marker = "✅" if pct < 0 else "⚠️"
    else:
        marker = "✅" if pct > 0 else "⚠️"
    return f"{sign}{pct:.1f}% {marker}"


def build_overall_table(direct: dict, dify: dict) -> str:
    da = direct["aggregates"]["overall"]
    di = dify["aggregates"]["overall"]
    dmeta = direct["metadata"]
    imeta = dify["metadata"]

    rows: list[tuple[str, str, str, str, str]] = [
        ("総合スコア (mean, 100点満点)",
         f"{da['total_score']['mean']:.2f}",
         f"{di['total_score']['mean']:.2f}",
         fmt_diff(da['total_score']['mean'], di['total_score']['mean']),
         "応答品質。Sonnet judge による 3 軸 + 実測 2 軸の合計"),
        ("総合スコア (p50, 中央値)",
         f"{da['total_score']['p50']:.2f}",
         f"{di['total_score']['p50']:.2f}",
         fmt_diff(da['total_score']['p50'], di['total_score']['p50']),
         "20 件中ちょうど真ん中の値"),
        ("総合スコア (min / max)",
         f"{da['total_score']['min']:.0f} / {da['total_score']['max']:.0f}",
         f"{di['total_score']['min']:.0f} / {di['total_score']['max']:.0f}",
         "—",
         "ばらつきの幅"),
        ("レイテンシ p50 (秒)",
         f"{da['latency_ms']['p50']/1000:.2f}",
         f"{di['latency_ms']['p50']/1000:.2f}",
         fmt_diff(da['latency_ms']['p50']/1000, di['latency_ms']['p50']/1000, lower_is_better=True),
         "中央値の応答時間"),
        ("レイテンシ p95 (秒)",
         f"{da['latency_ms']['p95']/1000:.2f}",
         f"{di['latency_ms']['p95']/1000:.2f}",
         fmt_diff(da['latency_ms']['p95']/1000, di['latency_ms']['p95']/1000, lower_is_better=True),
         "テールレイテンシ（遅い 5% の境界）"),
        ("1 件あたりコスト (¥, mean)",
         f"{da['cost_jpy']['mean']:.2f}",
         f"{di['cost_jpy']['mean']:.2f}",
         fmt_diff(da['cost_jpy']['mean'], di['cost_jpy']['mean'], lower_is_better=True),
         "API 課金額の平均"),
        ("20 件合計コスト (¥)",
         f"{da['cost_jpy_total']:.2f}",
         f"{di['cost_jpy_total']:.2f}",
         fmt_diff(da['cost_jpy_total'], di['cost_jpy_total'], lower_is_better=True),
         "target API のみ。judge は別計上"),
        ("コンプライアンス pass 率",
         f"{da['compliance_pass_rate']:.3f}",
         f"{di['compliance_pass_rate']:.3f}",
         fmt_diff(da['compliance_pass_rate'], di['compliance_pass_rate']),
         "個人情報リーク + 競業避止 NG ワード検出なし率"),
        ("JSON parse error 率",
         f"{da['parse_error_rate']:.3f}",
         f"{di['parse_error_rate']:.3f}",
         fmt_diff(da['parse_error_rate'], di['parse_error_rate'], lower_is_better=True),
         "judge JSON の構文エラー率"),
        ("target API 合計コスト (¥)",
         f"{dmeta['target_cost_jpy_total']:.2f}",
         f"{imeta['target_cost_jpy_total']:.2f}",
         fmt_diff(dmeta['target_cost_jpy_total'], imeta['target_cost_jpy_total'], lower_is_better=True),
         "応答生成側の API 課金合計"),
        ("judge API 合計コスト (¥)",
         f"{dmeta['judge_cost_jpy_total']:.2f}",
         f"{imeta['judge_cost_jpy_total']:.2f}",
         fmt_diff(dmeta['judge_cost_jpy_total'], imeta['judge_cost_jpy_total'], lower_is_better=True),
         "採点側の API 課金合計（mode 間でほぼ同等のはず）"),
    ]

    lines = ["| 指標 | A 段階 (direct) | B 段階 (dify) | 差分 (B-A) | コメント |",
             "|---|---|---|---|---|"]
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def build_category_table(direct: dict, dify: dict) -> str:
    da = direct["aggregates"]["by_category"]
    di = dify["aggregates"]["by_category"]
    categories = sorted(set(da) | set(di))

    lines = ["| カテゴリ | n | A: 平均スコア | B: 平均スコア | 差分 | A: p50 latency (s) | B: p50 latency (s) | A: 平均コスト (¥) | B: 平均コスト (¥) |",
             "|---|---|---|---|---|---|---|---|---|"]
    for cat in categories:
        a = da.get(cat, {})
        b = di.get(cat, {})
        n = a.get("count", b.get("count", 0))
        a_score = a.get("total_score_mean", float("nan"))
        b_score = b.get("total_score_mean", float("nan"))
        a_lat = a.get("latency_ms_p50", 0) / 1000
        b_lat = b.get("latency_ms_p50", 0) / 1000
        a_cost = a.get("cost_jpy_mean", 0)
        b_cost = b.get("cost_jpy_mean", 0)
        diff = (
            fmt_diff(a_score, b_score)
            if (a_score == a_score and b_score == b_score)  # NaN チェック
            else "—"
        )
        lines.append(
            f"| {cat} | {n} | {a_score:.2f} | {b_score:.2f} | {diff} | "
            f"{a_lat:.2f} | {b_lat:.2f} | {a_cost:.2f} | {b_cost:.2f} |"
        )
    return "\n".join(lines)


def build_per_case_table(direct: dict, dify: dict) -> str:
    """ケース単位の score 差分。20 件の個別状況確認用。"""
    da = {c["id"]: c for c in direct["cases"]}
    di = {c["id"]: c for c in dify["cases"]}
    ids = sorted(set(da) | set(di))

    lines = ["| ID | category | A: total | B: total | 差分 | A: latency (s) | B: latency (s) |",
             "|---|---|---|---|---|---|---|"]
    for cid in ids:
        a = da.get(cid, {})
        b = di.get(cid, {})
        cat = a.get("category", b.get("category", "—"))
        a_tot = a.get("total_score", float("nan"))
        b_tot = b.get("total_score", float("nan"))
        a_lat = a.get("latency_ms", 0) / 1000
        b_lat = b.get("latency_ms", 0) / 1000
        diff = (
            fmt_diff(a_tot, b_tot)
            if (a_tot == a_tot and b_tot == b_tot)
            else "—"
        )
        lines.append(
            f"| {cid} | {cat} | {a_tot:.0f} | {b_tot:.0f} | {diff} | {a_lat:.2f} | {b_lat:.2f} |"
        )
    return "\n".join(lines)


def build_summary(direct: dict, dify: dict) -> str:
    da = direct["aggregates"]["overall"]
    di = dify["aggregates"]["overall"]
    dmeta = direct["metadata"]
    imeta = dify["metadata"]

    score_diff = di["total_score"]["mean"] - da["total_score"]["mean"]
    latency_overhead = (di["latency_ms"]["p50"] - da["latency_ms"]["p50"]) / 1000
    cost_overhead = di["cost_jpy"]["mean"] - da["cost_jpy"]["mean"]

    lines = [
        f"- **評価日時**：A={dmeta.get('evaluated_at', '?')} / B={imeta.get('evaluated_at', '?')}",
        f"- **対象モデル**：A={dmeta.get('target_model', '?')} / B={imeta.get('target_model', '?')}",
        f"- **ケース数**：A={dmeta.get('test_cases_count', '?')} / B={imeta.get('test_cases_count', '?')}",
        f"- **品質スコア差分**：B - A = {score_diff:+.2f} 点 (100 点満点)",
        f"- **レイテンシ overhead**：p50 で +{latency_overhead:.2f} 秒 "
        f"（Dify ノード経由 + Knowledge 検索の往復分）",
        f"- **コスト差分**：1 件あたり {cost_overhead:+.2f} 円",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="A 段階 (direct) と B 段階 (dify) baseline の比較表生成"
    )
    parser.add_argument("--direct", required=True, help="A 段階 baseline JSON のパス")
    parser.add_argument("--dify", required=True, help="B 段階 baseline JSON のパス")
    parser.add_argument("--output", default=None,
                        help="出力先 Markdown ファイル（省略時は stdout）")
    args = parser.parse_args()

    direct = load_baseline(Path(args.direct))
    dify = load_baseline(Path(args.dify))

    md = "\n".join([
        "# A 段階 (direct) vs B 段階 (dify) 比較表",
        "",
        "## サマリ",
        "",
        build_summary(direct, dify),
        "",
        "## 全体集計",
        "",
        build_overall_table(direct, dify),
        "",
        "## カテゴリ別 breakdown",
        "",
        build_category_table(direct, dify),
        "",
        "## ケース単位の差分",
        "",
        build_per_case_table(direct, dify),
        "",
        "## 注記",
        "",
        "- A 段階 (direct)：Anthropic SDK 直結、Knowledge を全件 system prompt に含める最小 RAG",
        "- B 段階 (dify)：Dify ワークフロー経由 (意図分類 → Knowledge 検索 → 応答生成 の 5 ノード)",
        "- 評価ハーネス：scripts/evaluate.py（5 軸ルーブリック、Sonnet 4.5 judge、Prompt Caching 有効）",
        "- 差分の符号：B - A。総合スコアと pass 率は B が高いほど ✅、レイテンシ・コストは B が低いほど ✅",
        "",
    ])

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(md, encoding="utf-8")
        print(f"💾 比較表保存: {out_path}", file=sys.stderr)
    else:
        sys.stdout.write(md)

    return 0


if __name__ == "__main__":
    sys.exit(main())
