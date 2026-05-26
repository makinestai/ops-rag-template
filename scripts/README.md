# スクリプト一覧

Ops RAG テンプレートを動かすための補助スクリプト群。

## 含まれるスクリプト

### `generate_sample_data.py`（サンプルデータの生成）

架空企業 Sample Corp のサンプルデータ（FAQ・規則・PDF マニュアル）を生成。

```bash
# Claude API を使って FAQ 文章を生成
python scripts/generate_sample_data.py --faq-count 8 --lang ja

# Claude API なしで生成（テンプレートだけで、コスト ¥0）
python scripts/generate_sample_data.py --no-claude

# Markdown を PDF 化（pdf2image / weasyprint 等を使用）
python scripts/generate_sample_data.py --build-pdfs
```

**生成されるもの：**

- `data/sample_faqs.jsonl`（情シス FAQ 8 件）
- `data/sample_policies/{hr,expense,it_security}_policy.md`（社内規則 3 ファイル）
- `data/sample_manuals/{vpn_setup_guide,expense_workflow,onboarding_checklist}.pdf`（マニュアル PDF 3 ファイル）

**必要なライブラリ：** `anthropic`、`faker`、`weasyprint`（PDF 生成時）、`Pillow`

---

### `ingest.py`（Dify Knowledge へのデータ投入）

生成済みのサンプルデータを、Dify の Knowledge base に一括登録。

```bash
python scripts/ingest.py
```

**処理の流れ：**

1. Dify の API にログイン
2. 4 つの Knowledge base を作成（情シス FAQ / 人事規則 / 経費規則 / マニュアル）
3. データを適切なサイズに分割（設定は `dify/knowledge_config.yml`）
4. 各データを数値化（埋め込みベクトル）して Weaviate に保存
5. 完了するまで進捗を表示
6. **競業避止チェック**（自動車・モビリティ・ロボティクスなどの禁止語が含まれていないか確認）

**必要なライブラリ：** `requests`、`PyYAML`

---

### `evaluate.py`（品質評価）

**20 件のテストケース** で、応答の品質を 100 点満点で採点。

```bash
# 20 件すべて評価（B 段階、Dify 経由、~¥45-100）
python scripts/evaluate.py --mode dify --limit 20 \
  --output evaluation/results/baseline_2026-XX.json

# 5 件だけサクッと確認（スモーク、~¥20）
python scripts/evaluate.py --mode dify --smoke

# 特定カテゴリだけ評価
python scripts/evaluate.py --mode dify --category it_faq
python scripts/evaluate.py --mode dify --category manual_reference
```

**処理の流れ：**

1. `evaluation/test_cases.yaml` を読み込み
2. 各ケースを実行
   - **B 段階（`--mode dify`、推奨）**：Dify の chat-messages API に POST
   - **A 段階（`--mode direct`）**：`experiments/multimodal_rag.py` を直接呼ぶ（実装後）
3. 5 つの観点で採点（正確性 50 / 網羅性 20 / トーン 10 / 応答時間 10 / コスト 10）
   - 正確性・網羅性・トーンは **Claude (Sonnet 4.5) が採点役**（再利用機能を有効化）
   - 応答時間・コストは実測値
4. 業務適正性チェック（個人情報・機密データの混入、競業避止 NG ワード）
5. 結果を `evaluation/results/YYYY-MM-DD.json` に保存

**必要なライブラリ：** `anthropic`、`python-dotenv`、`PyYAML`、`httpx`

**実装方式：** 自前 Python（pytest 風、Anthropic SDK を直接呼ぶ）。
Claude の **再利用機能（Prompt Caching）** を `cache_control: ephemeral` で細かく制御しています。

---

### `check_regression.py`（品質劣化のチェック、CI で使用）

ベースラインと、今回の評価結果を比較して、品質が下がっていないかチェック。

```bash
python scripts/check_regression.py \
  --baseline evaluation/results/baseline_2026-XX.json \
  --current /tmp/current.json \
  --warn-threshold -5 \
  --fail-threshold -15
```

平均点（`total_score_mean`）を比較し、`-5%` で警告（warn）、`-15%` でテスト失敗（exit 1）。

---

## 設計思想（Phase 1 cs-rag-template からの継承）

このスクリプト群は、`oss/cs-rag-template/scripts/` の設計思想を参考に新規実装しています：

| 流用した発想 | 流用しなかったもの |
|---|---|
| 5 軸ルーブリック（正確性 50 / 網羅性 20 / トーン 10 / 応答時間 10 / コスト 10） | cs-rag-template のコード（直接コピーはせず、ロジックを書き直し） |
| Claude を採点役として使う発想（LLM-as-judge） | 美容ドメインの文言（薬機法配慮、肌診断軸） |
| Prompt Caching を `cache_control: ephemeral` で活用 | 6 軸肌診断、商品カード、`PREMIUM_APPEAL_TEMPLATES` |
| Dify chat-messages API の呼び出しパターン | `oss/cs-rag-template/` 配下のすべてのファイル（参照のみで触らない） |
| YAML スキーマ（id / category / question / expected_topics / expected_sources） | 肌診断用 test_images / synthetic_face.jpg |

`oss/cs-rag-template/` は Phase 1 完了済みの資産として残し、こちら ops-rag-template は独立して進化します。
