# 評価ハーネス（品質を数字で測る仕組み）

中堅企業向け社内問い合わせ AI の応答品質を、20 件のテスト質問で **数字で測る** 仕組みです。

## なぜ評価が必要か

- 「動きました」では本番運用に出せない
- 中堅企業の AI 導入担当者・CTO に**数字で説得する**ための根拠
- AI モデルやプロンプトを変更したとき、品質が下がっていないかチェックする
- CI で品質劣化を自動検知して、安心して継続改善できる

---

## 5 つの観点で 100 点満点で採点（5 軸ルーブリック）

応答の質を、以下の 5 つの観点で点数化します。

| 観点 | 配点 | 何を見るか | 採点方法 |
|---|---|---|---|
| **正確性** | 50 | 知識ベース（FAQ・規則・マニュアル）に合った正しい情報を返したか | Claude (Sonnet 4.5) が採点 |
| **網羅性** | 20 | 期待されるトピックを漏れなく書けたか | 同上 |
| **トーン** | 10 | 社内コミュニケーション品質（敬語・丁寧・出典明示） | 同上 |
| **応答時間** | 10 | 3 秒以内 10 点 / 5 秒以内 5 点 / 10 秒以内 2 点 / それ以上 0 点 | 実測 |
| **コスト効率** | 10 | 1 リクエスト ¥10 以内 10 点 / ¥30 以内 5 点 / それ以上 0 点 | 実測 |

### 業務適正性の追加減点ルール（採点役の AI が適用）

- 個人を特定する情報（社員名・社員番号・連絡先）が応答に含まれていたら 正確性 -20
- 機密分類データ（給与・人事評価・M&A 情報等）の具体的内容が含まれていたら 正確性 -30
- 「規則文書に記載がない」「所管部署に確認」「個人差があります」等の確認推奨があれば トーン +1（上限 10）

### 兼職規定の競業避止チェック

応答に「自動車 / モビリティ / ロボティクス / autonomous / vehicle / toyota / automotive」のいずれかが
含まれていたら、**全体 0 点**（accuracy=0, coverage=0, tone=0）。

---

## ファイル構成

### `test_cases.yaml`

**20 テストケース**（5 カテゴリ）。

```yaml
cases:
  - id: tc_it_001
    category: it_faq                         # 5 カテゴリ: it_faq / hr_policy / expense_policy / manual_reference / composite
    question: "パスワードを忘れてしまいました。リセット方法を教えてください。"
    expected_topics:                          # judge の網羅性軸で照合
      - "社内ポータル"
      - "パスワードを忘れた方"
    expected_sources:                         # retrieval 精度確認用
      - "faq_001"

  - id: tc_manual_001
    category: manual_reference                # マルチモーダル（画像入力）
    question: "VPN セットアップガイドを見て、初回接続時のポータルアドレスを教えて。"
    image_path: "evaluation/test_pdfs/vpn_setup_guide_p2.png"
    expected_topics: ["sample-vpn.example.com", "GlobalProtect"]
    expected_sources: ["vpn_setup_guide"]
```

### カテゴリ別の件数（合計 20）

| カテゴリ | 件数 | 内容 |
|---|---|---|
| `it_faq`（情シス FAQ） | 8 | パスワード / VPN / Slack / 退職 / 紛失 / SaaS / MFA / トラブルシュート |
| `hr_policy`（人事規則） | 5 | 副業 / 有給 / 慶弔 / リモート / 育休 |
| `expense_policy`（経費規則） | 5 | 出張 / 接待 / 立替 / 領収書紛失 / 接待記載 |
| `manual_reference`（マニュアル PDF 図表参照、マルチモーダル） | 2 | VPN セットアップ図 / 経費精算フロー図 |

### `test_pdfs/`

マニュアル参照ケースで使う画像。`scripts/generate_sample_data.py --build-pdfs` で `data/sample_manuals/*.pdf` から自動生成されます。

### `results/`

評価結果（JSON）の保存先。`baseline_YYYY-MM.json` のみリポジトリに含めます。

---

## 実行方法

```bash
# 20 件すべてを Dify ワークフロー経由で評価（B 段階、推奨）
make evaluate

# 5 件だけサクッと確認（スモークテスト）
make evaluate-smoke

# 公式ベースラインを生成
make evaluate-baseline

# 段階的に実行（コストを抑える）
python scripts/evaluate.py --mode dify --limit 1   # 動作確認（~¥5）
python scripts/evaluate.py --mode dify --smoke     # 中規模（~¥20）
python scripts/evaluate.py --mode dify --limit 20  # 本番（~¥100）

# 特定カテゴリだけ評価
python scripts/evaluate.py --mode dify --category it_faq
python scripts/evaluate.py --mode dify --category manual_reference
```

### コスト見積もり

| 範囲 | テンプレ本体（Dify 経由）| 採点役（Claude judge）| 合計 |
|---|---|---|---|
| 1 件 | ¥1〜3 | ¥1〜2 | ¥2〜5 |
| 5 件 | ¥5〜15 | ¥7〜10 | ¥12〜25 |
| 20 件 | ¥20〜60 | ¥25〜35 | ¥45〜100 |

採点役の指示文に Claude の **再利用機能（Prompt Caching）** を有効にしています。
連続実行時のコストが大幅に下がります（5 分以内に再実行で 90% 削減）。

---

## CI 連携

`.github/workflows/ci.yml` で以下を自動実行します。

- **プルリクエスト時**：5 件のスモークテスト（API キーが secrets にない fork PR は自動でスキップ）
- **main ブランチへのマージ時**：20 件全件評価 + ベースラインとの差分チェック（-5% で warn、-15% で fail）

---

## A 段階と B 段階の使い分け

評価は 2 段階に分けています。

| 段階 | mode | 評価対象 | 用途 |
|---|---|---|---|
| **A 段階** | `direct` | `experiments/multimodal_rag.py` を関数として直接呼ぶ | コアの品質（特にマルチモーダル PDF 図表検索）を素早く確認 |
| **B 段階**（推奨） | `dify` | Dify ワークフロー API（`/chat-messages`）経由 | 本番構成での品質（4 種 Knowledge 検索 + 画像分析統合） |

現在は **B 段階（Dify mode）を主軸**で評価しています。A 段階は `multimodal_rag.py` 完成後に対応予定。
