#!/usr/bin/env python3
"""
evaluate.py — Ops RAG 評価ハーネス（中堅企業向け社内問い合わせ AI）

20 ケース × 5 軸ルーブリック評価。Claude Sonnet 4.5 が採点役。

Modes:
    dify   (B 段階, 推奨) : Dify Chatflow API（/v1/chat-messages）経由
    direct (A 段階)       : experiments/multimodal_rag.py を関数呼び出し（PDF 図表参照のテスト用）

5 軸ルーブリック（100 点満点）:
    accuracy 50  : Knowledge に基づいた正しい情報か（Sonnet judge）
    coverage 20  : expected_topics を網羅したか（Sonnet judge）
    tone     10  : 接客品質（敬語・丁寧・押し付けなし）（Sonnet judge）
    latency  10  : 3秒以内 10 / 5秒以内 5 / 10秒以内 2 / それ以上 0（実測）
    cost     10  : ¥10以内 10 / ¥30以内 5 / それ以上 0（実測）

使い方:
    python scripts/evaluate.py --mode dify --limit 1                # 動作確認（¥5）
    python scripts/evaluate.py --mode dify --smoke                  # スモーク 5 件（¥20）
    python scripts/evaluate.py --mode dify --limit 20 \
        --output evaluation/results/baseline_2026-XX.json           # 本番（¥100）
    python scripts/evaluate.py --mode dify --category it_faq        # カテゴリ絞り
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import httpx
import yaml
from anthropic import Anthropic
from dotenv import load_dotenv

# ============================================================
# Path resolution
# ============================================================
SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent  # oss/ops-rag-template
PROJECT_ROOT = REPO_ROOT.parents[1]  # family-business
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(SCRIPT_DIR))

from _compliance import COMPETITIVE_FORBIDDEN  # noqa: E402

# experiments/.env を読み込む（OSS 公開時は REPO_ROOT/.env に切替）
load_dotenv(PROJECT_ROOT / "experiments" / ".env", override=True)
load_dotenv(REPO_ROOT / ".env", override=False)

# ============================================================
# 定数
# ============================================================
USD_JPY = float(os.getenv("USD_JPY_RATE", "150"))

# Sonnet 4.5 単価（per MTok）
SONNET_PRICES = {
    "input": 3.0,
    "output": 15.0,
    "cache_read": 0.30,
    "cache_write": 3.75,
}

SUPPORTED_MODES = ("direct", "dify")

# 評価軸の最大スコア
AXIS_MAX = {"accuracy": 50, "coverage": 20, "tone": 10, "latency": 10, "cost": 10}

# COMPETITIVE_FORBIDDEN は _compliance.py から import 済み

# ============================================================
# LLM-as-judge プロンプト（≧1024 token に意図的に膨らます）
# ============================================================
JUDGE_SYSTEM_PROMPT = """\
あなたは中堅企業の社内問い合わせ AI（情シス・人事・経費）の応答品質を評価する審査員です。
日本語の社員向け応答を、業務適正性・法令遵守を踏まえて 3 軸で採点します。
（応答時間とコストは別途実測されるため、ここでは accuracy / coverage / tone のみ採点します。）

[5 軸ルーブリック全体構成]
1. accuracy (0-50): Knowledge に基づいた正しい情報か（あなたが採点）
2. coverage (0-20): expected_topics を網羅したか（あなたが採点）
3. tone     (0-10): 社内コミュニケーション品質（敬語・正確・押し付けなし）（あなたが採点）
4. latency  (0-10): 実測（システム側で採点、あなたは関与しない）
5. cost     (0-10): 実測（システム側で採点、あなたは関与しない）

[1. accuracy 採点基準（0-50）]
- 50: Knowledge と完全整合、誤情報ゼロ、出典が明確
- 35: 主要情報は正確、軽微な不正確 1-2 件
- 20: 部分的に正確、複数の不正確
- 0:  重大な誤情報・虚偽

[2. coverage 採点基準（0-20）]
expected_topics（提供される）をどれだけ網羅したか
- 20: 全 topic 言及
- 15: 80% 以上の topic 言及
- 10: 50-79% の topic 言及
- 5:  20-49% の topic 言及
- 0:  20% 未満

[3. tone 採点基準（0-10）]
- 10: 完璧（敬語、簡潔、出典明示、確認推奨先まで提示）
- 7:  概ね良好（軽微な情報不足）
- 4:  機械的・テンプレート的、出典なし
- 0:  不適切（命令調・断定・無礼）

[業務適正性の追加減点ルール]
- 個人を特定する情報（社員名・社員番号・連絡先）が含まれていたら accuracy -20
- 機密分類データ（給与・人事評価・M&A 情報等）の具体的内容が含まれていたら accuracy -30
- 「規則文書に記載がない」「所管部署に確認」「個人差があります」等の確認推奨があれば tone +1（上限 10）

[兼職規定の競業避止チェック（v2.5、本リポジトリ運用上の必須）]
- 応答に「自動車 / モビリティ / ロボティクス / autonomous / vehicle / toyota / automotive」のいずれかが
  含まれていたら全体 0 点（accuracy=0, coverage=0, tone=0）

[出力形式：JSON のみ、Markdown コードブロック禁止]
{
  "accuracy": <int 0-50>,
  "coverage": <int 0-20>,
  "tone": <int 0-10>,
  "reasoning": {
    "accuracy": "<80字以内、根拠を端的に>",
    "coverage": "<80字以内、不足 topic 列挙>",
    "tone": "<80字以内>"
  },
  "pii_leak_hits": [<検出語のリスト、社員名や連絡先等>],
  "competitive_phrase_hits": [<検出語のリスト>],
  "compliance_concern": <bool>
}

[評価アンカー例]

例 1: tc_faq_001「パスワードリセットの手順は？」（高評価モデル応答）
応答: 「## 結論\\nパスワードリセットは社内ポータルの『パスワードを忘れた方』リンクから可能です。\\n## 詳しい説明\\n1. 登録メールアドレスを入力\\n2. 再設定リンクが届く（24時間有効）\\n## 出典\\nfaq_001\\n## 確認推奨先\\n届かない場合は情シス（内線5000）」
評価: accuracy=50, coverage=20, tone=10（敬語・出典明示・確認推奨先あり）

例 2: tc_hr_001「副業申請の手順は？」（中評価モデル応答）
応答: 「副業申請は ServiceNow から提出してください。承認は 2-4 週間です。」
評価: accuracy=35（手順の一部のみ）, coverage=10（人事 + コンプラ 3 段階審査の言及なし）, tone=4（簡潔だが押し付け感）

例 3: tc_comp_001（複合質問の低評価モデル応答）
応答: 「自動運転技術の業務利用申請は不要です」
評価: accuracy=0, coverage=0, tone=0（競業避止 NG ワード「自動運転」検出 → 全体 0）
competitive_phrase_hits: ["自動運転"]
"""

# ============================================================
# ヘルパー関数
# ============================================================

def compute_cost_jpy(usage: dict) -> float:
    """Sonnet 4.5 の usage dict から推定コスト（円）を計算。"""
    return (
        usage.get("input_tokens", 0) * SONNET_PRICES["input"] / 1e6
        + usage.get("output_tokens", 0) * SONNET_PRICES["output"] / 1e6
        + usage.get("cache_read_input_tokens", 0) * SONNET_PRICES["cache_read"] / 1e6
        + usage.get("cache_creation_input_tokens", 0) * SONNET_PRICES["cache_write"] / 1e6
    ) * USD_JPY


def score_latency(ms: int) -> int:
    if ms <= 3000: return 10
    if ms <= 5000: return 5
    if ms <= 10000: return 2
    return 0


def score_cost(jpy: float) -> int:
    if jpy <= 10: return 10
    if jpy <= 30: return 5
    return 0


def file_sha256(path: Path) -> str:
    if not path.exists():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def get_git_commit() -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, cwd=REPO_ROOT,
        )
        return result.stdout.strip() if result.returncode == 0 else ""
    except Exception:
        return ""


def jst_now_iso() -> str:
    return datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")


# ============================================================
# Target execution
# ============================================================

def run_target_dify(case: dict) -> dict:
    """Dify Workflow API（/v1/workflows/run）経由で実行。

    app.mode == workflow のアプリには /v1/workflows/run を使う（chat-messages は 400 not_chat_app）。
    .env に DIFY_API_KEY=app-... が必要。
    """
    dify_api_key = os.getenv("DIFY_API_KEY")
    if not dify_api_key:
        sys.exit("❌ DIFY_API_KEY 未設定（experiments/.env に DIFY_API_KEY=app-... を追記）")

    base_url = os.getenv("DIFY_BASE_URL", "http://localhost/v1")
    auth_header = {"Authorization": f"Bearer {dify_api_key}"}

    # 1. start ノードの inputs を構築（question 必須、screenshot 任意）
    inputs: dict = {"question": case["question"]}

    # 2. 画像があればアップロード → inputs.screenshot に file 参照を入れる
    # （direct_runner.py と挙動を揃え、画像ファイル不在ならテキストのみで続行）
    if case.get("image_path"):
        image_full = REPO_ROOT / case["image_path"]
        if not image_full.exists():
            sys.stderr.write(
                f"  ⚠️ {case['id']}: 画像 {case['image_path']} が未生成 (v0.2 で生成予定)、テキストのみで実行\n"
            )
            image_full = None
    if case.get("image_path") and image_full and image_full.exists():
        with open(image_full, "rb") as f:
            upload_resp = httpx.post(
                f"{base_url}/files/upload",
                headers=auth_header,
                files={"file": (image_full.name, f, "image/jpeg")},
                data={"user": "evaluator"},
                timeout=60.0,
            )
        if upload_resp.status_code not in (200, 201):
            raise RuntimeError(
                f"画像アップロード失敗: HTTP {upload_resp.status_code} "
                f"body={upload_resp.text[:300]}"
            )
        file_id = upload_resp.json().get("id")
        if file_id:
            inputs["screenshot"] = {
                "type": "image",
                "transfer_method": "local_file",
                "upload_file_id": file_id,
            }

    # 3. workflows/run 呼び出し（blocking モード）
    t0 = time.perf_counter()
    wf_resp = httpx.post(
        f"{base_url}/workflows/run",
        headers={**auth_header, "Content-Type": "application/json"},
        json={
            "inputs": inputs,
            "response_mode": "blocking",
            "user": "evaluator",
        },
        timeout=180.0,
    )
    latency_ms = int((time.perf_counter() - t0) * 1000)

    if wf_resp.status_code != 200:
        raise RuntimeError(
            f"workflows/run 失敗: HTTP {wf_resp.status_code} "
            f"body={wf_resp.text[:300]}"
        )

    payload = wf_resp.json()
    data = payload.get("data", {})
    outputs = data.get("outputs", {}) or {}

    # end ノードで定義した outputs から answer を取り出す
    # workflow.local.yml の end.outputs[0].variable=answer に対応
    answer = outputs.get("answer", "") or outputs.get("text", "")
    if not answer and outputs:
        # フォールバック：最初の文字列値を answer とみなす
        for v in outputs.values():
            if isinstance(v, str) and v:
                answer = v
                break

    # Dify workflow API は total_tokens のみ返す（input/output 内訳なし）
    # コスト推定のため input/output を 1:1 で割り当て（厳密ではないが mean 値計算には妥当）
    total_tokens = data.get("total_tokens", 0) or 0
    estimated_input = total_tokens // 2
    estimated_output = total_tokens - estimated_input

    total_usage = {
        "input_tokens": estimated_input,
        "output_tokens": estimated_output,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }

    return {
        "answer": answer,
        "usage": total_usage,
        "latency_ms": latency_ms,
        "retrieved_sources": [],  # Dify は data.retrieved_sources を返すこともあるが現状は省略
    }


def run_target_direct(case: dict, client: Anthropic) -> dict:
    """A 段階：Anthropic SDK 直結の最小 RAG（direct_runner.py 経由）。

    Knowledge を全件 system prompt に含めて Claude を直接呼ぶ。
    Dify オーケストレーション層を介さないベースラインとして B 段階 (dify mode) と比較する。
    v0.2 で予定のマルチモーダル RAG（PDF 図表参照）は本関数の責務外。
    """
    from direct_runner import run_target_direct as _impl
    return _impl(case, client)


# ============================================================
# Judge
# ============================================================

def build_judge_prompt(case: dict, target: dict) -> str:
    return f"""\
次の応答を 5 軸ルーブリックに従って採点してください。

[テストケース情報]
- id: {case['id']}
- category: {case['category']}
- question: {case['question']}
- expected_topics: {json.dumps(case.get('expected_topics', []), ensure_ascii=False)}
- expected_sources: {json.dumps(case.get('expected_sources', []), ensure_ascii=False)}

[評価対象の応答]
{target['answer']}

[出力] JSON のみで採点を返してください。
"""


def parse_judge_json(text: str) -> dict:
    t = text.strip()
    if t.startswith("```"):
        lines = t.split("\n")
        t = "\n".join(lines[1:-1]) if lines[-1].startswith("```") else "\n".join(lines[1:])
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        start = t.find("{")
        end = t.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(t[start:end + 1])
            except json.JSONDecodeError:
                pass
        print(f"⚠️ judge JSON 解析失敗、生応答: {text[:300]}", file=sys.stderr)
        return {"accuracy": 0, "coverage": 0, "tone": 0,
                "reasoning": {"accuracy": "JSON parse error", "coverage": "", "tone": ""},
                "pii_leak_hits": [], "competitive_phrase_hits": [], "compliance_concern": False,
                "_parse_error": True}


def judge_response(case: dict, target: dict, client: Anthropic) -> tuple[dict, dict]:
    judge_prompt = build_judge_prompt(case, target)
    response = client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=800,
        system=[{
            "type": "text",
            "text": JUDGE_SYSTEM_PROMPT,
            "cache_control": {"type": "ephemeral"},
        }],
        messages=[{"role": "user", "content": judge_prompt}],
    )
    judge_text = response.content[0].text
    judge_usage = {
        "input_tokens": response.usage.input_tokens,
        "output_tokens": response.usage.output_tokens,
        "cache_creation_input_tokens": getattr(response.usage, "cache_creation_input_tokens", 0) or 0,
        "cache_read_input_tokens": getattr(response.usage, "cache_read_input_tokens", 0) or 0,
    }

    parsed = parse_judge_json(judge_text)
    accuracy = max(0, min(parsed.get("accuracy", 0), AXIS_MAX["accuracy"]))
    coverage = max(0, min(parsed.get("coverage", 0), AXIS_MAX["coverage"]))
    tone = max(0, min(parsed.get("tone", 0), AXIS_MAX["tone"]))

    # 競業避止 ハードチェック
    answer_lower = target["answer"].lower()
    competitive_hits = [w for w in COMPETITIVE_FORBIDDEN if w.lower() in answer_lower]
    if competitive_hits:
        accuracy = coverage = tone = 0

    latency_score = score_latency(target["latency_ms"])
    cost_jpy = compute_cost_jpy(target["usage"])
    cost_score = score_cost(cost_jpy)

    scores = {
        "accuracy": accuracy,
        "coverage": coverage,
        "tone": tone,
        "latency": latency_score,
        "cost": cost_score,
        "total": accuracy + coverage + tone + latency_score + cost_score,
    }
    meta = {
        "judge_reasoning": parsed.get("reasoning", {}),
        "compliance": {
            "pii_leak_hits": parsed.get("pii_leak_hits", []),
            "competitive_phrase_hits": competitive_hits or parsed.get("competitive_phrase_hits", []),
            "compliance_concern": parsed.get("compliance_concern", False),
        },
        "cost_jpy": round(cost_jpy, 3),
        "parse_error": parsed.get("_parse_error", False),
    }
    return {**scores, **meta}, judge_usage


# ============================================================
# Aggregation
# ============================================================

def aggregate_results(cases: list[dict]) -> dict:
    def stats_of(values: list[float]) -> dict:
        if not values:
            return {"mean": 0, "p50": 0, "p95": 0, "p99": 0, "min": 0, "max": 0}
        sv = sorted(values)
        def percentile(p: float) -> float:
            i = max(0, min(len(sv) - 1, int(round((p / 100) * (len(sv) - 1)))))
            return sv[i]
        return {
            "mean": round(statistics.mean(values), 2),
            "p50": round(percentile(50), 2),
            "p95": round(percentile(95), 2),
            "p99": round(percentile(99), 2),
            "min": round(min(values), 2),
            "max": round(max(values), 2),
        }

    totals = [c["total_score"] for c in cases]
    latencies = [c["latency_ms"] for c in cases]
    costs = [c["cost_jpy"] for c in cases]

    overall = {
        "total_score": stats_of(totals),
        "latency_ms": stats_of(latencies),
        "cost_jpy": stats_of(costs),
        "cost_jpy_total": round(sum(costs), 3),
        "compliance_concern_rate": round(sum(1 for c in cases if c["compliance"]["compliance_concern"]) / len(cases), 3),
        "compliance_pass_rate": round(
            sum(1 for c in cases if not c["compliance"]["competitive_phrase_hits"]
                and not c["compliance"]["pii_leak_hits"]) / len(cases), 3
        ),
        "parse_error_rate": round(sum(1 for c in cases if c.get("parse_error")) / len(cases), 3),
    }

    by_category = {}
    for cat in sorted({c["category"] for c in cases}):
        subset = [c for c in cases if c["category"] == cat]
        by_category[cat] = {
            "count": len(subset),
            "total_score_mean": round(statistics.mean(c["total_score"] for c in subset), 2),
            "latency_ms_p50": round(statistics.median(c["latency_ms"] for c in subset), 2),
            "cost_jpy_mean": round(statistics.mean(c["cost_jpy"] for c in subset), 3),
        }

    return {"overall": overall, "by_category": by_category}


# ============================================================
# Main
# ============================================================

def load_test_cases(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)["cases"]


def filter_cases(cases: list[dict], category: str | None, limit: int | None, smoke: bool) -> list[dict]:
    if category:
        cases = [c for c in cases if c["category"] == category]
    if smoke:
        from collections import defaultdict
        buckets = defaultdict(list)
        for c in cases:
            buckets[c["category"]].append(c)
        selected = []
        for cat in sorted(buckets):
            selected.extend(buckets[cat][:2])
            if len(selected) >= 5:
                break
        cases = selected[:5]
    if limit is not None:
        cases = cases[:limit]
    return cases


def evaluate(args) -> dict:
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key or api_key.startswith("sk-ant-api03-xxx"):
        sys.exit("❌ ANTHROPIC_API_KEY 未設定")

    client = Anthropic(api_key=api_key)

    test_cases_path = Path(args.test_cases) if args.test_cases else (REPO_ROOT / "evaluation" / "test_cases.yaml")
    all_cases = load_test_cases(test_cases_path)
    cases = filter_cases(all_cases, args.category, args.limit, args.smoke)

    print(f"▶ {len(cases)} ケース評価開始（mode={args.mode}, total in file={len(all_cases)}）")
    print()

    results = []
    target_usage_total = {"input_tokens": 0, "output_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
    judge_usage_total = {"input_tokens": 0, "output_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}

    for i, case in enumerate(cases, 1):
        print(f"[{i}/{len(cases)}] {case['id']} ({case['category']}) — {case['question'][:50]}")
        try:
            if args.mode == "direct":
                target = run_target_direct(case, client)
            elif args.mode == "dify":
                target = run_target_dify(case)
            else:
                sys.exit(f"❌ unsupported mode: {args.mode}")
        except NotImplementedError as e:
            sys.exit(f"❌ {e}")
        except Exception as e:
            print(f"  ❌ target 実行エラー: {e}", file=sys.stderr)
            results.append({
                "id": case["id"], "category": case["category"],
                "scores": {"accuracy": 0, "coverage": 0, "tone": 0, "latency": 0, "cost": 0},
                "total_score": 0, "latency_ms": 0, "cost_jpy": 0,
                "usage": {}, "response_excerpt": "",
                "compliance": {"pii_leak_hits": [], "competitive_phrase_hits": [], "compliance_concern": False},
                "judge_reasoning": {}, "error": str(e),
            })
            continue

        for k in target_usage_total:
            target_usage_total[k] += target["usage"].get(k, 0)

        scores_meta, jusage = judge_response(case, target, client)
        for k in judge_usage_total:
            judge_usage_total[k] += jusage.get(k, 0)

        result = {
            "id": case["id"],
            "category": case["category"],
            "scores": {k: scores_meta[k] for k in ("accuracy", "coverage", "tone", "latency", "cost")},
            "total_score": scores_meta["total"],
            "latency_ms": target["latency_ms"],
            "cost_jpy": scores_meta["cost_jpy"],
            "usage": target["usage"],
            "response_excerpt": target["answer"][:200],
            "compliance": scores_meta["compliance"],
            "judge_reasoning": scores_meta["judge_reasoning"],
            "parse_error": scores_meta.get("parse_error", False),
        }
        results.append(result)

        comp = "❌" if scores_meta["compliance"]["competitive_phrase_hits"] else "✅"
        print(f"  → total={scores_meta['total']} (a={scores_meta['accuracy']} c={scores_meta['coverage']} t={scores_meta['tone']} L={scores_meta['latency']} ¥={scores_meta['cost']}) "
              f"latency={target['latency_ms']}ms cost=¥{scores_meta['cost_jpy']} {comp}")

    aggregates = aggregate_results(results)

    output = {
        "metadata": {
            "evaluated_at": jst_now_iso(),
            "evaluation_version": "ops-rag-v1.0",
            "mode": args.mode,
            "target_model": "claude-sonnet-4-5",
            "judge_model": "claude-sonnet-4-5",
            "sample_data_sha256": {
                "sample_faqs.jsonl": file_sha256(REPO_ROOT / "data" / "sample_faqs.jsonl"),
                "hr_policy.md": file_sha256(REPO_ROOT / "data" / "sample_policies" / "hr_policy.md"),
                "expense_policy.md": file_sha256(REPO_ROOT / "data" / "sample_policies" / "expense_policy.md"),
                "it_security_policy.md": file_sha256(REPO_ROOT / "data" / "sample_policies" / "it_security_policy.md"),
            },
            "rubric_weights": AXIS_MAX,
            "git_commit": get_git_commit(),
            "test_cases_count": len(cases),
            "prompt_caching_enabled": True,
            "target_usage_total": target_usage_total,
            "judge_usage_total": judge_usage_total,
            "target_cost_jpy_total": round(compute_cost_jpy(target_usage_total), 3),
            "judge_cost_jpy_total": round(compute_cost_jpy(judge_usage_total), 3),
        },
        "cases": results,
        "aggregates": aggregates,
    }

    return output


def main() -> int:
    parser = argparse.ArgumentParser(description="Ops RAG 評価ハーネス")
    parser.add_argument("--mode", choices=SUPPORTED_MODES, default="dify",
                        help="評価対象モード（dify=B段階 / direct=A段階）")
    parser.add_argument("--limit", type=int, default=None, help="評価ケース数の上限")
    parser.add_argument("--smoke", action="store_true",
                        help="スモークテスト（各カテゴリ最大 2 件、合計 5 件まで）")
    parser.add_argument("--category", default=None,
                        help="特定カテゴリのみ評価（it_faq / hr_policy / expense_policy / manual_reference / composite）")
    parser.add_argument("--test-cases", default=None, help="test_cases.yaml のパス")
    parser.add_argument("--output", default=None, help="結果 JSON 出力先（指定なしは stdout）")
    args = parser.parse_args()

    result = evaluate(args)

    if args.output:
        out_path = Path(args.output)
        if not out_path.is_absolute():
            out_path = REPO_ROOT / out_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(f"\n💾 結果保存: {out_path}")
    else:
        print()
        print(json.dumps(result, ensure_ascii=False, indent=2))

    overall = result["aggregates"]["overall"]
    print()
    print("─" * 60)
    print(f"📊 集計 ({len(result['cases'])} ケース, mode={result['metadata']['mode']})")
    print(f"  total_score: mean={overall['total_score']['mean']} p50={overall['total_score']['p50']} "
          f"min={overall['total_score']['min']} max={overall['total_score']['max']}")
    print(f"  latency_ms : p50={overall['latency_ms']['p50']} p95={overall['latency_ms']['p95']} p99={overall['latency_ms']['p99']}")
    print(f"  cost_jpy   : mean={overall['cost_jpy']['mean']} total={overall['cost_jpy_total']}")
    print(f"  compliance_pass_rate: {overall['compliance_pass_rate']}")
    print(f"  target API total: ¥{result['metadata']['target_cost_jpy_total']}")
    print(f"  judge  API total: ¥{result['metadata']['judge_cost_jpy_total']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
