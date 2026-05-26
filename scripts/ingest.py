#!/usr/bin/env python3
"""
ingest.py — Dify Knowledge へのサンプルデータ一括投入

dify/knowledge_config.yml で定義された 5 つの Knowledge base を Dify に作成し、
data/ 配下のサンプルデータ（FAQ JSONL / 規則 MD / マニュアル MD）を投入する。

主な機能:
    - 投入前の競業避止チェック（_compliance.py）
    - 既存 Knowledge の重複検知（--skip-existing デフォルト / --recreate / --dry-run）
    - JSONL は 1 行 = 1 ドキュメント、Markdown はファイル単位で投入
    - Embedding 完了までポーリング待機
    - 生成された Knowledge base ID を .env に自動追記

使い方:
    python scripts/ingest.py                  # 通常実行（既存スキップ）
    python scripts/ingest.py --recreate       # 同名 Knowledge があれば削除して再作成
    python scripts/ingest.py --dry-run        # API を呼ばずに対象ファイル一覧表示

前提:
    - .env に DIFY_BASE_URL, DIFY_DATASET_API_KEY が設定済み
    - Dify Web UI でモデルプロバイダー（Anthropic + OpenAI）が登録済み
    - 「設定 > APIキー」で dataset API キーが発行済み
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

import httpx
import yaml
from dotenv import load_dotenv

# ============================================================
# Path resolution & local imports
# ============================================================
SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent  # oss/ops-rag-template
PROJECT_ROOT = REPO_ROOT.parents[1]  # family-business

sys.path.insert(0, str(SCRIPT_DIR))
from _compliance import scan_files, format_violations_jp  # noqa: E402

# experiments/.env を先に読み、REPO_ROOT/.env で上書き許容
load_dotenv(PROJECT_ROOT / "experiments" / ".env", override=False)
load_dotenv(REPO_ROOT / ".env", override=True)

# ============================================================
# 定数
# ============================================================

# Dify dataset API のデフォルトタイムアウト（秒）
HTTP_TIMEOUT = 60.0

# Embedding 完了待ちの最大時間（秒）
INDEXING_TIMEOUT = 300

# ポーリング間隔（秒）
POLL_INTERVAL = 3.0

# Knowledge 名と .env 環境変数名のマッピング
# knowledge_config.yml の name と一致させる
NAME_TO_ENV = {
    "Ops RAG - 情シス FAQ": "KNOWLEDGE_IT_FAQ_ID",
    "Ops RAG - 人事規則": "KNOWLEDGE_HR_POLICY_ID",
    "Ops RAG - 経費規則": "KNOWLEDGE_EXPENSE_POLICY_ID",
    "Ops RAG - 情シスセキュリティ規則": "KNOWLEDGE_IT_SECURITY_ID",
    "Ops RAG - マニュアル": "KNOWLEDGE_MANUALS_ID",
}


# ============================================================
# Dify API クライアント
# ============================================================
class DifyDatasetClient:
    """Dify dataset API の最小ラッパー。

    httpx.Client を内包し、エラー時は HTTP ステータスとボディを RuntimeError で raise。
    """

    def __init__(self, base_url: str, api_key: str) -> None:
        if not base_url.endswith("/v1"):
            base_url = base_url.rstrip("/") + "/v1"
        self.base_url = base_url
        self._auth = {"Authorization": f"Bearer {api_key}"}
        self._client = httpx.Client(timeout=HTTP_TIMEOUT)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "DifyDatasetClient":
        return self

    def __exit__(self, *a) -> None:
        self.close()

    def _raise_for_status(self, resp: httpx.Response, action: str) -> None:
        if resp.status_code >= 400:
            raise RuntimeError(
                f"{action} 失敗: HTTP {resp.status_code}\n"
                f"  URL: {resp.request.url}\n"
                f"  Body: {resp.text[:500]}"
            )

    def list_datasets(self) -> list[dict]:
        """全 dataset を取得。100 件超は page 進めて取得。"""
        all_items: list[dict] = []
        page = 1
        while True:
            resp = self._client.get(
                f"{self.base_url}/datasets",
                headers=self._auth,
                params={"page": page, "limit": 100},
            )
            self._raise_for_status(resp, "list_datasets")
            data = resp.json()
            items = data.get("data", [])
            all_items.extend(items)
            if not data.get("has_more"):
                break
            page += 1
        return all_items

    def create_dataset(
        self,
        name: str,
        description: str,
        indexing_technique: str = "high_quality",
        embedding_model_provider: str = "openai",
        embedding_model: str = "text-embedding-3-small",
    ) -> dict:
        """新規 dataset を作成。embedding_model は Dify 側で登録済みのもの。"""
        payload = {
            "name": name,
            "description": description,
            "indexing_technique": indexing_technique,
            "permission": "only_me",
            "embedding_model_provider": embedding_model_provider,
            "embedding_model": embedding_model,
        }
        resp = self._client.post(
            f"{self.base_url}/datasets",
            headers={**self._auth, "Content-Type": "application/json"},
            json=payload,
        )
        self._raise_for_status(resp, f"create_dataset({name})")
        return resp.json()

    def delete_dataset(self, dataset_id: str) -> None:
        resp = self._client.delete(
            f"{self.base_url}/datasets/{dataset_id}",
            headers=self._auth,
        )
        # 204 No Content または 200 OK
        if resp.status_code not in (200, 204):
            self._raise_for_status(resp, f"delete_dataset({dataset_id})")

    def create_document_by_text(
        self,
        dataset_id: str,
        name: str,
        text: str,
        chunk_settings: dict,
        indexing_technique: str = "high_quality",
    ) -> dict:
        """テキストからドキュメント作成。FAQ JSONL 各行で使用。"""
        process_rule = self._build_process_rule(chunk_settings)
        payload = {
            "name": name,
            "text": text,
            "indexing_technique": indexing_technique,
            "process_rule": process_rule,
        }
        resp = self._client.post(
            f"{self.base_url}/datasets/{dataset_id}/document/create_by_text",
            headers={**self._auth, "Content-Type": "application/json"},
            json=payload,
        )
        self._raise_for_status(resp, f"create_document_by_text({name})")
        return resp.json()

    def create_document_by_file(
        self,
        dataset_id: str,
        file_path: Path,
        chunk_settings: dict,
        indexing_technique: str = "high_quality",
    ) -> dict:
        """ファイル（Markdown / PDF）からドキュメント作成。multipart upload。"""
        process_rule = self._build_process_rule(chunk_settings)
        data_payload = {
            "indexing_technique": indexing_technique,
            "process_rule": process_rule,
        }
        # Markdown は text/markdown、PDF は application/pdf
        suffix = file_path.suffix.lower()
        if suffix == ".md":
            mime = "text/markdown"
        elif suffix == ".pdf":
            mime = "application/pdf"
        else:
            mime = "application/octet-stream"

        with open(file_path, "rb") as f:
            files = {
                "file": (file_path.name, f, mime),
                "data": (None, json.dumps(data_payload), "application/json"),
            }
            resp = self._client.post(
                f"{self.base_url}/datasets/{dataset_id}/document/create_by_file",
                headers=self._auth,
                files=files,
            )
        self._raise_for_status(resp, f"create_document_by_file({file_path.name})")
        return resp.json()

    def get_indexing_status(self, dataset_id: str, batch: str) -> dict:
        """ドキュメント作成 API のレスポンスに含まれる batch ID で indexing 状況確認。"""
        resp = self._client.get(
            f"{self.base_url}/datasets/{dataset_id}/documents/{batch}/indexing-status",
            headers=self._auth,
        )
        self._raise_for_status(resp, f"get_indexing_status({batch})")
        return resp.json()

    @staticmethod
    def _build_process_rule(chunk_settings: dict) -> dict:
        """knowledge_config.yml の chunk_settings を Dify の process_rule 形式に変換。

        Dify 側仕様:
            mode = "automatic" or "custom"
            custom の場合は rules.segmentation.{separator, max_tokens} を指定
        """
        mode = chunk_settings.get("mode", "automatic")
        if mode == "automatic":
            return {"mode": "automatic"}

        # custom: max_tokens, separators 等を反映
        max_tokens = chunk_settings.get("max_tokens", 500)
        separators = chunk_settings.get("separators", ["\n"])
        # Dify の segmentation.separator は単一文字列。複数 separator は最初のものを採用
        separator = separators[0] if separators else "\n"

        return {
            "mode": "custom",
            "rules": {
                "pre_processing_rules": [
                    {"id": "remove_extra_spaces", "enabled": True},
                    {"id": "remove_urls_emails", "enabled": False},
                ],
                "segmentation": {
                    "separator": separator,
                    "max_tokens": max_tokens,
                },
            },
        }


# ============================================================
# データ投入ロジック
# ============================================================
def resolve_data_paths(repo_root: Path, data_path_pattern: str) -> list[Path]:
    """knowledge_config.yml の data_path（相対パス、glob 可）を絶対パスに解決。"""
    base = repo_root / data_path_pattern
    if "*" in data_path_pattern:
        parent = base.parent
        pattern = base.name
        return sorted(parent.glob(pattern))
    return [base] if base.exists() else []


def ingest_jsonl(
    client: DifyDatasetClient,
    dataset_id: str,
    jsonl_path: Path,
    chunk_settings: dict,
) -> list[str]:
    """JSONL の各行をドキュメントとして投入。各行は {id, question, answer, ...} を想定。

    Returns:
        作成された document/batch ID のリスト
    """
    batch_ids: list[str] = []
    with open(jsonl_path, encoding="utf-8") as f:
        for line_no, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as e:
                print(f"  ⚠️ {jsonl_path.name}:{line_no} JSON 解析失敗、スキップ: {e}",
                      file=sys.stderr)
                continue

            doc_id = row.get("id", f"row_{line_no}")
            question = row.get("question", "")
            answer = row.get("answer", "")
            text = f"Q: {question}\n\nA: {answer}"
            if row.get("tags"):
                text += f"\n\nTags: {', '.join(row['tags'])}"

            result = client.create_document_by_text(
                dataset_id=dataset_id,
                name=f"{doc_id} - {question[:30]}",
                text=text,
                chunk_settings=chunk_settings,
            )
            # Dify レスポンス: {"document": {...}, "batch": "..."}
            batch = result.get("batch") or result.get("document", {}).get("batch", "")
            if batch:
                batch_ids.append(batch)
    return batch_ids


def ingest_files(
    client: DifyDatasetClient,
    dataset_id: str,
    file_paths: list[Path],
    chunk_settings: dict,
) -> list[str]:
    """Markdown / PDF をファイル単位で投入。"""
    batch_ids: list[str] = []
    for fp in file_paths:
        result = client.create_document_by_file(
            dataset_id=dataset_id,
            file_path=fp,
            chunk_settings=chunk_settings,
        )
        batch = result.get("batch") or result.get("document", {}).get("batch", "")
        if batch:
            batch_ids.append(batch)
    return batch_ids


def wait_indexing(
    client: DifyDatasetClient,
    dataset_id: str,
    batch_ids: list[str],
    timeout: int = INDEXING_TIMEOUT,
) -> tuple[int, int]:
    """全 batch の indexing 完了を待機。

    Returns:
        (completed_doc_count, total_chunk_count)
    """
    start = time.perf_counter()
    completed_docs = 0
    total_chunks = 0
    pending = set(batch_ids)

    while pending:
        if time.perf_counter() - start > timeout:
            print(f"  ⚠️ indexing タイムアウト ({timeout}s)。pending {len(pending)} batch",
                  file=sys.stderr)
            break

        for batch in list(pending):
            try:
                status = client.get_indexing_status(dataset_id, batch)
            except RuntimeError as e:
                # 一部の batch は polling 早すぎると 404 → 1 回はリトライ
                if "404" in str(e):
                    time.sleep(POLL_INTERVAL)
                    continue
                raise
            data_list = status.get("data", [])
            all_completed = True
            for item in data_list:
                if item.get("indexing_status") == "completed":
                    completed_docs += 1
                    total_chunks += item.get("completed_segments", 0) or 0
                elif item.get("indexing_status") == "error":
                    completed_docs += 1
                    print(f"  ❌ {batch} indexing error: {item.get('error', '')[:200]}",
                          file=sys.stderr)
                else:
                    all_completed = False
            if all_completed:
                pending.discard(batch)
        if pending:
            time.sleep(POLL_INTERVAL)
    return completed_docs, total_chunks


# ============================================================
# .env 自動追記
# ============================================================
def upsert_env_keys(env_path: Path, mapping: dict[str, str]) -> None:
    """`.env` の対象キーを冪等更新。既存行があれば置換、なければ末尾追記。"""
    if env_path.exists():
        original_lines = env_path.read_text(encoding="utf-8").splitlines()
    else:
        original_lines = []

    remaining = dict(mapping)
    new_lines: list[str] = []
    for line in original_lines:
        m = re.match(r"^([A-Z_][A-Z0-9_]*)\s*=", line)
        if m and m.group(1) in remaining:
            key = m.group(1)
            new_lines.append(f"{key}={remaining.pop(key)}")
        else:
            new_lines.append(line)

    if remaining:
        if new_lines and new_lines[-1] != "":
            new_lines.append("")
        new_lines.append("# === ingest.py が自動追記した Knowledge ID ===")
        for key, value in remaining.items():
            new_lines.append(f"{key}={value}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


# ============================================================
# 競業避止チェック
# ============================================================
def precheck_competitive_words(data_dir: Path) -> None:
    """data/ 配下の MD / JSONL を全件スキャン。違反検出時は sys.exit。"""
    targets: list[Path] = []
    for pattern in ("**/*.md", "**/*.jsonl", "**/*.txt"):
        targets.extend(data_dir.glob(pattern))
    print(f"🔍 競業避止チェック対象: {len(targets)} ファイル")

    hits = scan_files(targets)
    print(format_violations_jp(hits))
    if hits:
        sys.exit(1)


# ============================================================
# Main
# ============================================================
def load_config(config_path: Path) -> dict:
    with open(config_path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def main() -> int:
    parser = argparse.ArgumentParser(description="Dify Knowledge へのサンプルデータ一括投入")
    parser.add_argument("--recreate", action="store_true",
                        help="同名 Knowledge があれば削除して再作成")
    parser.add_argument("--skip-existing", action="store_true", default=True,
                        help="既存 Knowledge があれば skip（デフォルト）")
    parser.add_argument("--dry-run", action="store_true",
                        help="API を呼ばずに対象ファイル一覧と設定を表示")
    parser.add_argument("--config", default=None,
                        help="knowledge_config.yml のパス")
    args = parser.parse_args()

    if args.recreate:
        args.skip_existing = False

    config_path = Path(args.config) if args.config else REPO_ROOT / "dify" / "knowledge_config.yml"
    if not config_path.exists():
        sys.exit(f"❌ 設定ファイル未検出: {config_path}")
    config = load_config(config_path)
    knowledge_bases = config.get("knowledge_bases", [])
    print(f"📋 {len(knowledge_bases)} 件の Knowledge base 定義を読み込み: {config_path.name}")

    # 競業避止チェック（dry-run でも実施、データ品質の早期検出として有用）
    data_dir = REPO_ROOT / "data"
    precheck_competitive_words(data_dir)

    # データソース解決
    plan: list[dict] = []
    for kb in knowledge_bases:
        name = kb["name"]
        data_path = kb["data_path"]
        paths = resolve_data_paths(REPO_ROOT, data_path)
        plan.append({
            "name": name,
            "description": kb.get("description", ""),
            "data_format": kb.get("data_format", "markdown"),
            "indexing_technique": kb.get("indexing_technique", "high_quality"),
            "chunk_settings": kb.get("chunk_settings", {}),
            "files": paths,
            "data_path_pattern": data_path,
        })

    # Dry-run: 設定確認のみで終了
    if args.dry_run:
        print()
        print("=== Dry Run ===")
        for i, p in enumerate(plan, 1):
            print(f"[{i}/{len(plan)}] {p['name']}")
            print(f"  format: {p['data_format']}, chunk: {p['chunk_settings']}")
            print(f"  pattern: {p['data_path_pattern']}")
            print(f"  files ({len(p['files'])}件):")
            for fp in p["files"]:
                print(f"    - {fp.relative_to(REPO_ROOT)}")
            if not p["files"]:
                print(f"    ⚠️ 対象ファイルが存在しません！")
        print()
        print("✅ Dry run 完了。実投入するには --dry-run を外して再実行してください。")
        return 0

    # Dify 認証
    base_url = os.getenv("DIFY_BASE_URL", "http://localhost/v1")
    api_key = os.getenv("DIFY_DATASET_API_KEY")
    if not api_key:
        sys.exit(
            "❌ DIFY_DATASET_API_KEY 未設定\n"
            "  Dify Web UI → 設定 > APIキー で dataset 用キーを発行し .env に追記してください。\n"
            "  注意：アプリ API キー（chat-messages 用、DIFY_API_KEY）とは別物です。"
        )

    knowledge_ids: dict[str, str] = {}

    with DifyDatasetClient(base_url, api_key) as client:
        existing = {ds["name"]: ds for ds in client.list_datasets()}
        print(f"📦 既存 Knowledge: {len(existing)} 件")

        for i, p in enumerate(plan, 1):
            name = p["name"]
            print(f"\n[{i}/{len(plan)}] {name}")

            existing_ds = existing.get(name)
            if existing_ds:
                if args.recreate:
                    print(f"  🗑️  既存削除: id={existing_ds['id']}")
                    client.delete_dataset(existing_ds["id"])
                    existing_ds = None
                else:
                    print(f"  ⏭️  既存スキップ: id={existing_ds['id']}")
                    env_key = NAME_TO_ENV.get(name)
                    if env_key:
                        knowledge_ids[env_key] = existing_ds["id"]
                    continue

            files = p["files"]
            if not files:
                print(f"  ⚠️  対象ファイルが存在しません、スキップ: {p['data_path_pattern']}")
                continue

            # Knowledge 作成
            ds = client.create_dataset(
                name=name,
                description=p["description"],
                indexing_technique=p["indexing_technique"],
            )
            dataset_id = ds["id"]
            print(f"  ✅ 作成: id={dataset_id}")

            # データ投入
            t0 = time.perf_counter()
            if p["data_format"] == "jsonl":
                batch_ids = ingest_jsonl(client, dataset_id, files[0], p["chunk_settings"])
            else:
                # markdown / pdf を file upload で投入
                batch_ids = ingest_files(client, dataset_id, files, p["chunk_settings"])
            upload_sec = time.perf_counter() - t0
            print(f"  📤 投入: {len(batch_ids)} batch (upload {upload_sec:.1f}s)")

            # Embedding 完了待機
            t1 = time.perf_counter()
            docs, chunks = wait_indexing(client, dataset_id, batch_ids)
            indexing_sec = time.perf_counter() - t1
            print(f"  🧠 Embedding: {docs} docs, {chunks} chunks (indexing {indexing_sec:.1f}s)")

            # .env 用に ID 記録
            env_key = NAME_TO_ENV.get(name)
            if env_key:
                knowledge_ids[env_key] = dataset_id

    # .env 自動追記
    if knowledge_ids:
        env_path = REPO_ROOT / ".env"
        upsert_env_keys(env_path, knowledge_ids)
        print(f"\n💾 .env に {len(knowledge_ids)} 件の Knowledge ID を書き込み: {env_path}")
        for key, value in knowledge_ids.items():
            print(f"   {key}={value}")

    print("\n✅ ingest 完了。次のステップ:")
    print("   1. Dify Studio で workflow.yml を DSL インポート")
    print("   2. アプリ公開 → APIアクセス でアプリ API キー発行、.env の DIFY_API_KEY に追記")
    print("   3. make evaluate-smoke で動作確認")
    return 0


if __name__ == "__main__":
    sys.exit(main())
