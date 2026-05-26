# Dify ワークフロー

中堅企業の社内問い合わせ AI を構成する Dify ワークフロー。

## 構成

5 ステップのチャットフロー：

```
ユーザー入力（質問テキスト + 任意で画面スクショ）
   ↓
意図分類（情シス FAQ / 人事規則 / 経費規則 / マニュアル参照 / 複合）
   ↓
┌─ Knowledge 検索（5 種類：情シス FAQ / 人事 / 経費 / 情シスセキュリティ / マニュアル）
└─ 画像分析（マニュアル参照時のみ、Claude Sonnet 4.5 vision）
   ↓
応答生成（Claude Sonnet 4.5、引用付き）
   ↓
End（answer + image_analysis を出力）
```

## ファイル

| ファイル | 内容 |
|---|---|
| `workflow.yml` | Dify Studio にインポートする DSL（v1.x 互換、ノード data に `type` 必須） |
| `knowledge_config.yml` | `scripts/ingest.py` が読む Knowledge base 設定（5 種類） |

## セットアップ手順

### Step 1. Dify を起動

```bash
make up   # 家全体の dify_setup/scripts/start.sh + ingest.py を順次実行
```

`http://localhost` にアクセス → 管理者アカウント作成。

### Step 2. モデルプロバイダーを 2 つ登録

Dify ダッシュボード右上 → 「設定」→「モデルプロバイダー」で、以下 2 つを登録します。

| プロバイダー | 用途 | キーの取得元 |
|---|---|---|
| **Anthropic** | 応答生成（claude-sonnet-4-5）、意図分類（claude-haiku-4-5）、画像分析 | <https://console.anthropic.com/> |
| **OpenAI** | 埋め込み（text-embedding-3-small） | <https://platform.openai.com/api-keys> |

OpenAI のキーは Embedding 専用なので、月の費用は数十円〜数百円のオーダー。

### Step 3. dataset API キーを発行（Knowledge 管理用）

Dify Web UI → 左メニューの「ナレッジ」→ 右上のアバター → 「設定」→「APIキー」→「+ APIキー作成」。

発行されたキー（`dataset-` で始まる）を `.env` の `DIFY_DATASET_API_KEY` に追記。

> **重要：** これは Step 5 で発行する「アプリ API キー」（`app-` で始まる、chat-messages 用）とは**別物**です。
> Dify ではナレッジ管理 API とアプリ実行 API のキーが分離されています。

### Step 4. Knowledge を投入

```bash
make ingest                  # 通常実行（既存スキップ）
make ingest --recreate       # 既存削除 → 再作成
make ingest --dry-run        # API 呼ばずに対象ファイル確認
```

5 つの Knowledge base が作成され、サンプルデータが投入されます。

- 情シス FAQ（8 件）
- 人事規則（1 ファイル、複数チャンク）
- 経費規則（1 ファイル）
- 情シスセキュリティ規則（1 ファイル）
- マニュアル（3 ファイル、v0.1 では Markdown のまま投入。v0.2 で PDF 化 + 図表検索を実装予定）

完了後、各 Knowledge base の ID（UUID）が `.env` に `KNOWLEDGE_*_ID` の形で自動追記されます。

### Step 5. ワークフローのインポートとアプリ API キー発行

1. Dify Studio → 「+ アプリ作成」→「DSL ファイルをインポート」
2. `dify/workflow.yml` を選択
3. 環境変数 `KNOWLEDGE_*_ID` が `.env` の値で自動補完される
4. 右上「公開する」→「APIアクセス」で **アプリ API キー**を発行（`app-` で始まる）
5. `.env` の `DIFY_API_KEY` に追記

## 評価への接続

`scripts/evaluate.py --mode dify` で、このワークフロー経由の品質を測定できます。

```bash
make evaluate-smoke              # 5 ケース、~¥20
make evaluate-dify-baseline      # 20 ケース、~¥80-130（B 段階 baseline）
```

詳細は `../evaluation/README.md` を参照。

## トラブルシューティング

### `aborted: missing value type` エラー
- `workflow.yml` の変数定義に `value_type` が欠けている可能性
- Dify v1.x の DSL 仕様で必須化された（v0.x との非互換）

### `KeyError: 'type'` エラー
- ノードの `data` セクションに `type` が欠けている
- Dify v1.x では `data.type` が必須

### Knowledge 検索結果がゼロ
- `make ingest` が正常完了したか確認
- Dify ダッシュボード → 「ナレッジ」で各 Knowledge base のチャンク数を確認

### `403 Forbidden` / `401 Unauthorized` が ingest 時に出る
- `DIFY_DATASET_API_KEY` が dataset 用キーになっているか確認
- アプリ API キー（`app-...`）を使うと dataset API は使えません

### Embedding 待ちでタイムアウト
- Dify ダッシュボード → ナレッジ で該当 Knowledge を開き、indexing 状況を目視確認
- OpenAI 側でレート制限に達している場合は数分待ってリトライ

## 注意事項

- `sensitive_word_avoidance` は無効化（Dify v1.x の type 仕様変更に対応中、薬機法・PII フィルタはアプリ層で実施）
- 機密情報・極秘分類データを Knowledge に投入する場合は、`docs/legal_notices.md` を参照して権限制御を追加
- 投入前に `scripts/_compliance.py` の競業避止チェックが自動実行されます
  （`toyota`, `automotive`, `autonomous`, `vehicle`, `モビリティ`, `自動運転`, `ロボティクス` がヒットすると投入中止）
