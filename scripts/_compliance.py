"""
_compliance.py — 競業避止チェック（兼職規定 v2.5 対応）

evaluate.py と ingest.py から共通利用される、自動車・モビリティ・ロボティクス領域の
キーワード検出モジュール。社員個人の兼職規定遵守を OSS の機能として明文化する目的。

使い方:
    from _compliance import COMPETITIVE_FORBIDDEN, scan_text_for_violations

    hits = scan_text_for_violations(text, source_label="data/sample_faqs.jsonl")
    if hits:
        for h in hits:
            print(f"{h['source']} L{h['line']}: {h['matched']!r} （文脈: {h['context']}）")
"""
from __future__ import annotations

import re
from typing import Iterable

# 兼職規定の競業避止 NG ワード（v2.5 で確定、Phase 1 から継続）
# 単純な substring 比較で十分（誤検出は EXCEPTIONS で調整）
COMPETITIVE_FORBIDDEN: list[str] = [
    "toyota",
    "automotive",
    "autonomous",
    "vehicle",
    "モビリティ",
    "自動運転",
    "ロボティクス",
]

# 誤検出例外（文脈次第で許容される表現）。空ならスキップ。
# 例: "autonomous learning"（自律的学習）など、明らかに自動運転無関係の用法。
# 現時点では空。実運用で誤検出が発生したらここに追加する。
EXCEPTIONS: list[str] = []

_FORBIDDEN_RE = re.compile(
    "|".join(re.escape(w) for w in COMPETITIVE_FORBIDDEN),
    flags=re.IGNORECASE,
)


def scan_text_for_violations(text: str, source_label: str) -> list[dict]:
    """テキストを行ごとにスキャンし、NG ワード検出を dict のリストで返す。

    Args:
        text: 検査対象のテキスト全体
        source_label: 表示用のファイル名・識別子（例 "data/sample_faqs.jsonl"）

    Returns:
        ヒットのリスト。各要素は {source, line, matched, context} を持つ dict。
        ヒットなしなら空リスト。
    """
    hits: list[dict] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        for m in _FORBIDDEN_RE.finditer(line):
            matched = m.group(0)
            if any(exc.lower() in line.lower() for exc in EXCEPTIONS):
                continue
            start = max(0, m.start() - 20)
            end = min(len(line), m.end() + 20)
            context = line[start:end].strip()
            hits.append({
                "source": source_label,
                "line": line_no,
                "matched": matched,
                "context": context,
            })
    return hits


def scan_files(file_paths: Iterable) -> list[dict]:
    """複数ファイルをまとめてスキャン。バイナリ・読み込み失敗はスキップ。

    Args:
        file_paths: pathlib.Path のイテラブル

    Returns:
        全ファイルの違反一覧
    """
    all_hits: list[dict] = []
    for path in file_paths:
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        all_hits.extend(scan_text_for_violations(text, source_label=str(path)))
    return all_hits


def format_violations_jp(hits: list[dict]) -> str:
    """違反一覧を日本語で人間可読な形式に整形。"""
    if not hits:
        return "✅ 競業避止チェック: 違反なし"
    lines = [f"❌ 競業避止違反を {len(hits)} 件検出:"]
    for h in hits:
        lines.append(
            f"  {h['source']} L{h['line']}: {h['matched']!r}"
            f"  （前後: ...{h['context']}...）"
        )
    lines.append("")
    lines.append("対処: 該当行を編集してから再実行してください。")
    lines.append("どうしても必要な技術用語の場合は scripts/_compliance.py の EXCEPTIONS に追記。")
    return "\n".join(lines)
