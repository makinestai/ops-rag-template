# Ops RAG Template

> **中堅企業向け、社内問い合わせ AI（情シス・人事・経費）のオープンソーステンプレート**
> Claude（Anthropic 社の AI）+ Dify（ノーコード AI 開発ツール）で構築。
> **品質を数字で測れる評価ハーネス付き、A 段階（最小 RAG）と B 段階（Dify 経由）の比較込み**。
> Fork して `make up` するだけで、1 時間で動くデモが立ち上がります。

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Dify](https://img.shields.io/badge/Dify-1.x-blue)](https://dify.ai/)
[![Claude](https://img.shields.io/badge/Claude-Sonnet_4.5-purple)](https://claude.com/)
[![Version](https://img.shields.io/badge/version-0.1-orange)](#)

---

## このテンプレートに含まれるもの（v0.1）

- ✅ **テキスト RAG**：「VPN 接続できない」「副業申請の手順は？」のような社内問い合わせに、FAQ・規則文書を検索して引用付きで答える
- ✅ **2 段階の評価ハーネス**：
  - **A 段階（direct）**：Anthropic SDK 直結の最小 RAG（Knowledge を全件 system prompt）
  - **B 段階（dify）**：Dify ワークフロー経由（意図分類 → Knowledge 検索 → 応答生成）
  - 20 件のテストで 5 軸（accuracy / coverage / tone / latency / cost）採点、Claude Sonnet 4.5 が judge
- ✅ **Dify ワークフロー**（インポート用の `.yml` 同梱、5 ステップで構成：意図分類 → Knowledge 検索 × 4 → 応答生成 + 画像解析ノード）
- ✅ **サンプルデータ**（架空企業 Sample Corp の情シス FAQ 8 件 + 人事/経費/情シス規則 3 件 + マニュアル 3 件、**個人情報ゼロ**）
- ✅ **競業避止チェック**：ingest 時に自動スキャン（`scripts/_compliance.py`、業界制約を構造化）
- ✅ **自社データへの差し替えガイド** 同梱（3 ステップで業界転用可能）

### v0.2 で予定（未実装）

- ⏳ **マルチモーダル RAG**：PDF 図表検索 + Claude Sonnet 4.5 vision の統合（現状はマニュアルを Markdown のまま投入）
- ⏳ **CI 連動の品質劣化検知**（GitHub Actions の `.github/workflows/ci.yml`）
- ⏳ **`generate_sample_data.py`**：Faker + Claude でのサンプル再生成（現状は同梱データを直接利用）

---

## ⚠️ 重要な注意事項

> このテンプレートは **中堅企業の社内問い合わせ自動化** の参考実装です。**公式な業務判断・契約の意思決定の代替は意図していません**。
>
> - 応答は AI の生成物であり、必ず一次資料・担当部署の確認を併用してください
> - 機密情報・個人情報を含むデータを扱う場合は、`docs/legal_notices.md` を **必ず読んでください**
> - 商用デプロイ前に個人情報保護法（特に第 25 条 委託先監督義務）の遵守体制を整備してください

---

## 動かし方（クイックスタート）

```bash
# 1. リポジトリを取得
git clone https://github.com/makinestai/ops-rag-template
cd ops-rag-template

# 2. 環境変数を設定
cp .env.example .env
# .env を編集：ANTHROPIC_API_KEY, DIFY_API_KEY, DIFY_DATASET_API_KEY を記入

# 3. Dify 起動 + サンプルデータ投入
make up
# 別途 Dify Web UI でモデルプロバイダー (Anthropic + OpenAI) を登録 → DSL インポート

# 4. 評価実行
make evaluate-smoke              # 5 ケース、~¥20
make evaluate-direct-baseline    # 20 ケース A 段階、~¥70
make evaluate-dify-baseline      # 20 ケース B 段階、~¥80-130
```

詳細は [`dify/README.md`](dify/README.md) のセットアップ手順を参照。

---

## 全体の流れ（アーキテクチャ）

詳しい説明は [`docs/architecture.md`](docs/architecture.md) を参照。

```
ユーザーの入力（質問テキスト + 任意で画面スクショ）
   ↓
質問の意図を判別（情シス FAQ / 人事規則 / 経費規則 / マニュアル参照）
   ↓
┌─ 知識検索（情シス / 人事 / 経費 / マニュアル PDF の 4 種類）
└─ マルチモーダル検索（マニュアル参照時のみ、Claude Sonnet 4.5 vision で PDF 図表ページを特定）
   ↓
Claude Sonnet 4.5 が、引用付きで応答を組み立てる
   ↓
応答（出典明記、必要なら担当部署への確認を促す）
```

---

## 評価結果（v0.1 baseline、2026-05 計測）

20 件のテスト質問を A 段階（Anthropic SDK 直結の最小 RAG）と B 段階（Dify 経由）の両方で実行した実測値です。

### A 段階 (direct mode)

| 指標 | 実測値 |
|---|---|
| 総合スコア（100 点満点、20 件 mean） | **89.45** |
| 総合スコア（p50 / min / max） | 90 / 75 / 92 |
| レイテンシ p50 / p95 | 11.29 秒 / 13.63 秒 |
| 1 件あたりコスト | ¥1.65（mean） |
| 20 件合計コスト（target API） | ¥33.05 |
| コンプライアンス pass 率 | 100%（競業避止 + 個人情報 NG なし） |

### A 段階のカテゴリ別

| カテゴリ | n | 平均スコア | レイテンシ p50 (秒) | 平均コスト (¥) |
|---|---|---|---|---|
| it_faq | 8 | 90.50 | 11.37 | 1.77 |
| hr_policy | 5 | 88.80 | 10.43 | 1.53 |
| expense_policy | 5 | 87.80 | 12.10 | 1.62 |
| manual_reference | 2 | 91.00 | 10.64 | 1.58 |

### B 段階 (dify mode)

| 指標 | 実測値 |
|---|---|
| 総合スコア（100 点満点、20 件 mean） | **89.10** |
| 総合スコア（p50 / min / max） | 90 / 83 / 90 |
| レイテンシ p50 / p95 | 17.80 秒 / 22.43 秒 |
| 1 件あたりコスト | ¥3.91（mean） |
| 20 件合計コスト（target API） | ¥78.23 |
| コンプライアンス pass 率 | 100%（競業避止 + 個人情報 NG なし） |

### A vs B 比較サマリ

| 指標 | A 段階 | B 段階 | 差分 |
|---|---|---|---|
| 総合スコア mean | 89.45 | 89.10 | -0.35（ほぼ同等品質） |
| レイテンシ p50 | 11.29 秒 | 17.80 秒 | +6.51 秒（Dify overhead +58%） |
| 1 件あたりコスト | ¥1.65 | ¥3.91 | +¥2.26（約 2.4 倍） |

「Dify を選ぶといくら払うのか」を可視化した結果、**品質はほぼ同等、速度とコストだけ 1.5-2.4 倍**。Dify は「規模に強い設計」を買うための支払いであって、品質を上げるための支払いではない。

詳しい解説：Zenn 記事「[【Dify vs 素の Claude】社内問い合わせ AI を 20 ケースで測り比べた — ノーコード抽象化の overhead は ¥2.26 / +6.51 秒だった](https://zenn.dev/makinestai/articles/dify-vs-claude-ops-rag-20-cases)」
生データ：[`evaluation/results/baseline_2026-05_direct.json`](evaluation/results/baseline_2026-05_direct.json) / [`baseline_2026-05_dify.json`](evaluation/results/baseline_2026-05_dify.json)
A vs B 比較：[`evaluation/results/comparison_2026-05.md`](evaluation/results/comparison_2026-05.md)

---

## 自社のデータに差し替える方法

3 つのステップで、自社のデータに置き換えられます。

1. `data/sample_faqs.jsonl` を自社の社内 FAQ に置き換え
2. `data/sample_policies/*.md` を自社の規則文書に置き換え
3. `data/sample_manuals/*.md` を自社のマニュアル（v0.1 は Markdown、v0.2 で PDF 対応予定）に置き換え

その後 `make ingest` で再投入。投入前に `scripts/_compliance.py` の競業避止チェックが自動実行されます。

---

## 業界別の使い方

| 業界 | 置き換え内容 |
|---|---|
| **中堅企業の情シス部** | このテンプレートをそのまま使う |
| **総務・人事部門** | `sample_faqs.jsonl` を社員問い合わせに、`sample_policies/hr_policy.md` を就業規則に置換 |
| **経理・財務部門** | `sample_policies/expense_policy.md` を経理規程に置換、`sample_manuals/` を経費精算マニュアルに |
| **法務部門** | `sample_policies/` を契約レビューチェックリストに、`sample_manuals/` を契約テンプレに |

---

## 使っている技術

- [Anthropic Claude](https://claude.com/)（Sonnet 4.5：テキスト + 再利用機能（Prompt Caching）を使用）
- [Dify](https://dify.ai/)（ノーコード AI 開発プラットフォーム、v1.x DSL 対応）
- [OpenAI Embeddings](https://platform.openai.com/)（text-embedding-3-small、Dify 内 Weaviate にベクトル化）
- 自前 Python 評価スクリプト（pytest 風、Claude Sonnet 4.5 が judge）
- [Weaviate](https://weaviate.io/)（ベクトル検索データベース、Dify 同梱）
- v0.2 で追加予定：[weasyprint](https://weasyprint.org/)（MD → PDF）+ Claude Sonnet 4.5 vision（PDF 図表検索）

---

## ライセンス

[MIT](LICENSE)

---

## MakiNest AI について

**MakiNest AI**：仕事を巻き取り、可能性を育てる AI の巣。散らばった情報や繰り返し作業を AI で整理し、人とチームがもっと創造的に働ける余白をつくります。

代表は AI / コンピュータビジョンのエンジニア（**CVPR**（Computer Vision and Pattern Recognition、画像認識・AI 分野で世界最大級の査読付き国際学会）の **2025 年 Workshop に研究採択**、製造業現場 3 年 → 大学（CV・機械学習専攻）→ 企業の研究開発職）。

公式サイト：[https://makinestai.github.io](https://makinestai.github.io)
関連 OSS：[`cs-rag-template`](https://github.com/makinestai/cs-rag-template)（Zenn 1 の評価ハーネス + Prompt Caching 参考実装）

このリポジトリは、中堅企業向けの「実務で使える RAG」の参考実装として公開しています。
