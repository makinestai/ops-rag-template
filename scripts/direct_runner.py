"""
direct_runner.py — A 段階：Anthropic SDK 直結の最小 RAG

knowledge_config.yml に列挙された Knowledge データを全件 system prompt に含めて
Anthropic Claude を呼ぶ、最小構成の RAG（検索拡張生成）。
Dify オーケストレーション層を介さない「素の Claude にナレッジを丸ごと渡す」ベースライン。

Zenn 2 で「ノーコード抽象化（Dify）の overhead を測る」ための比較対照軸。

Prompt Caching:
    knowledge コンテキストは ephemeral cache で再利用。
    20 ケース連続実行時、2 件目以降は cache_read で 10 分の 1 コスト。

使い方:
    from direct_runner import run_target_direct
    result = run_target_direct(case, anthropic_client)
"""
from __future__ import annotations

import json
import sys
import time
from functools import lru_cache
from pathlib import Path

import yaml

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent


SYSTEM_INSTRUCTION = """\
あなたは中堅企業 Sample Corp の社内問い合わせ AI アシスタントです。
情シス・人事・経費・セキュリティ・社内マニュアルの 5 領域について、
社員からの質問に対し、提供される Knowledge コンテキストのみに基づいて回答します。

[応答ルール]
1. Knowledge コンテキストに明記された事実のみを根拠にする。憶測や一般論で補完しない。
2. 関連する FAQ ID / ポリシー名 / マニュアル名を引用する（例：「faq_001 によれば...」）。
3. 不確実な点は「規則文書に記載がない」「所管部署に確認」と正直に伝える。
4. 敬語・簡潔・押し付けなしの社内コミュニケーション品質を保つ。
5. 個人を特定する情報（社員名・社員番号・連絡先）は出力しない。
6. 機密分類データ（給与・人事評価・M&A 情報）の具体的内容を出力しない。
7. 自動車・モビリティ・ロボティクス領域の話題は本テンプレの範囲外として丁寧にお断りする。

[応答フォーマット]
## 結論
（1-2 文で端的に）

## 詳しい説明
（手順や根拠を箇条書きや段落で）

## 出典
（参照した FAQ ID / ポリシー名 / マニュアル名）

## 確認推奨先
（必要に応じて所管部署や追加問い合わせ先を提示）
"""


@lru_cache(maxsize=1)
def load_knowledge_context() -> str:
    """knowledge_config.yml の data_path を読み、全データを 1 つの文字列に結合。

    lru_cache でプロセス内 1 回のみ読み込み（20 ケース連続実行時のオーバーヘッド削減）。
    """
    config_path = REPO_ROOT / "dify" / "knowledge_config.yml"
    with open(config_path, encoding="utf-8") as f:
        config = yaml.safe_load(f)

    sections: list[str] = []
    for kb in config.get("knowledge_bases", []):
        name = kb["name"]
        data_path = kb["data_path"]
        data_format = kb.get("data_format", "markdown")

        base = REPO_ROOT / data_path
        if "*" in data_path:
            files = sorted(base.parent.glob(base.name))
        else:
            files = [base] if base.exists() else []

        if not files:
            continue

        sections.append(f"\n\n========== {name} ==========")
        for fp in files:
            sections.append(f"\n--- ファイル: {fp.relative_to(REPO_ROOT)} ---")
            try:
                content = fp.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError) as e:
                sections.append(f"[読み込み失敗: {e}]")
                continue

            if data_format == "jsonl":
                # JSONL は各行を整形して表示
                for line_no, line in enumerate(content.splitlines(), start=1):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                        rendered = f"[{row.get('id', f'row_{line_no}')}] "
                        if row.get("question"):
                            rendered += f"Q: {row['question']}\n  A: {row.get('answer', '')}"
                        else:
                            rendered += json.dumps(row, ensure_ascii=False)
                        if row.get("tags"):
                            rendered += f"\n  Tags: {', '.join(row['tags'])}"
                        sections.append(rendered)
                    except json.JSONDecodeError:
                        sections.append(line)
            else:
                sections.append(content)

    return "\n".join(sections)


def run_target_direct(case: dict, client) -> dict:
    """A 段階：Knowledge を全件 system prompt に含めて Anthropic Claude を直接呼ぶ。

    Args:
        case: test_cases.yaml の 1 ケース（id, category, question, ...）
        client: anthropic.Anthropic クライアント

    Returns:
        {"answer": str, "usage": dict, "latency_ms": int, "retrieved_sources": list}
        evaluate.py の judge_response で受け取れる形式。
    """
    knowledge_text = load_knowledge_context()

    # system プロンプトは [instruction, knowledge] の 2 ブロック。
    # knowledge は ephemeral cache で再利用（2 件目以降 90% 削減）
    system_blocks = [
        {
            "type": "text",
            "text": SYSTEM_INSTRUCTION,
        },
        {
            "type": "text",
            "text": f"[Knowledge コンテキスト]\n{knowledge_text}",
            "cache_control": {"type": "ephemeral"},
        },
    ]

    user_message = case["question"]
    if case.get("image_path"):
        # マルチモーダル（v0.2 で実装）は現状非対応、テキストのみ
        sys.stderr.write(
            f"  ⚠️ {case['id']}: image_path は direct mode (v0.1) では非対応、テキストのみで実行\n"
        )

    t0 = time.perf_counter()
    response = client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=1500,
        system=system_blocks,
        messages=[{"role": "user", "content": user_message}],
    )
    latency_ms = int((time.perf_counter() - t0) * 1000)

    answer_text = ""
    for block in response.content:
        if hasattr(block, "text"):
            answer_text += block.text

    usage = {
        "input_tokens": response.usage.input_tokens,
        "output_tokens": response.usage.output_tokens,
        "cache_creation_input_tokens": getattr(
            response.usage, "cache_creation_input_tokens", 0
        ) or 0,
        "cache_read_input_tokens": getattr(
            response.usage, "cache_read_input_tokens", 0
        ) or 0,
    }

    return {
        "answer": answer_text,
        "usage": usage,
        "latency_ms": latency_ms,
        "retrieved_sources": [],  # direct mode は明示的な retrieval なし
    }
