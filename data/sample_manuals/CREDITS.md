# マニュアル PDF クレジット

このディレクトリのマニュアルファイル（Markdown + PDF）のライセンスと出自を記録します。

## 1. Claude で生成（MIT License 下で配布）

| ファイル | 生成方法 | ライセンス |
|---|---|---|
| `vpn_setup_guide.md` | Claude Sonnet 4.5 で Sample Corp 架空シナリオを基に生成 | MIT（このリポジトリと同じ） |
| `expense_workflow.md` | Claude Sonnet 4.5 で Sample Corp 架空シナリオを基に生成 | MIT |

PDF 版（`*.pdf`）は `scripts/generate_sample_data.py --build-pdfs` で Markdown から自動変換されます。

## 2. オープンライセンス相当（CC0 として配布）

| ファイル | 出自 | ライセンス |
|---|---|---|
| `onboarding_checklist.md` | オープンライセンスの入社オンボーディングテンプレートを Sample Corp 向けにカスタマイズ。原典：架空の [Open Source Onboarding Templates](https://example.com/oss-onboarding) を参考 | CC0（自由に複製・改変・商用利用可、原典表示不要） |

**注：** `onboarding_checklist.md` は「実際にオープンライセンスのテンプレが使える」ことを示すために、CC0 ライセンスとして提供します。商用導入時は、各社の入社オンボーディングプロセスに合わせて自由に改変してください。

## マルチモーダル評価での扱い

- `vpn_setup_guide.pdf`：図 1（ダウンロード画面）、図 2（接続画面）、図 3（接続状態）を含む。マルチモーダル RAG の評価対象（`evaluation/test_cases.yaml` の `tc_manual_001`〜`tc_manual_003`）
- `expense_workflow.pdf`：図 1（フロー図）、図 2（領収書必須項目）、図 3（承認ステータス画面）を含む
- `onboarding_checklist.pdf`：図 1（受入準備タイムライン）、図 2（1 ヶ月目チェック）を含む

これらの図表に対する「何ページの何の図か」の質問が、マルチモーダル機能のベンチマークになります。

## 個人情報・実在企業情報ゼロ

すべてのマニュアルは **架空企業 Sample Corp** を想定。実在の個人・企業との一致は偶然です。
