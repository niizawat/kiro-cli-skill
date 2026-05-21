# kiro-cli-skill

Claude Code から ACP (Agent Communication Protocol) 経由で Kiro CLI に AWS 関連の操作・調査を委譲するプラグイン。

## 概要

このプラグインは、AWS インフラストラクチャに関する操作や調査を Kiro CLI エージェントに委譲します。Kiro は独立したコンテキストウィンドウで動作し、AWS CLI、CDK、CloudFormation などのツールを自律的に使用してタスクを完遂します。

### 対応するユースケース

- **CDK 操作**: synth, diff, deploy, destroy, bootstrap
- **CloudFormation**: テンプレート解析、スタック状態調査、ドリフト検出
- **AWS CLI**: リソース調査、コスト分析、セキュリティ監査
- **アーキテクチャ**: 設計レビュー、改善提案、トラブルシューティング

### 安全性

- **読み取り専用操作**（調査・分析）は自動的に委譲されます
- **変更操作**（deploy, create, delete 等）は実行前にユーザーの承認を求めます
- Kiro へのプロンプトにモード制約が注入され、readonly モードでは変更コマンドの実行が禁止されます

## 前提条件

- [Kiro CLI](https://kiro.dev) v2.3.0 以上
- Python 3.8 以上
- AWS 認証情報（Kiro CLI 経由で AWS Builder ID 認証）

## インストール

### Claude Code Marketplace 経由

```
/plugin marketplace add https://github.com/niizawat/kiro-cli-skill.git
/plugin install kiro-cli-skill@kiro-cli-skill
```

### ローカル開発用

```
claude --plugin-dir /path/to/kiro-cli-skill
```

## 使用例

プラグインをインストール後、Claude Code に以下のように話しかけるとスキルが自動的に発火します:

### 調査系（承認不要）

```
「ECS クラスターの状態を調べて」
「CDK の diff を確認して」
「S3 バケットの一覧を見せて」
「このインフラのセキュリティ監査をして」
「AWS のコストを分析して」
```

### 変更系（承認フローあり）

```
「CDK をデプロイして」
「新しい S3 バケットを作成して」
「このスタックを削除して」
```

変更操作の場合、Claude Code が影響範囲を提示し、承認を求めてから Kiro に委譲します。

## 設定

### Kiro CLI の認証

```bash
kiro-cli login
```

ブラウザが開き、AWS Builder ID で認証します。

### 動作確認

```bash
# 事前チェック
bash skills/ask-kiro-aws/scripts/check_kiro.sh

# ACP 接続テスト
python3 skills/ask-kiro-aws/scripts/acp_client.py \
  --prompt "List AWS regions" \
  --cwd /tmp \
  --mode readonly
```

## アーキテクチャ

```
Claude Code
    │
    ├── SKILL.md (判断ロジック: いつ・どう委譲するか)
    │
    ├── check_kiro.sh (事前条件チェック)
    │
    └── acp_client.py (ACP通信)
            │
            └── kiro-cli acp (JSON-RPC 2.0 over stdio)
                    │
                    └── Kiro Agent (独立コンテキスト, AWS ツール)
```

### ACP (Agent Communication Protocol)

- JSON-RPC 2.0 over stdio
- セッション永続化（マルチターン調査対応）
- ストリーミングレスポンス
- コンテキスト使用率モニタリング

## ライセンス

MIT License
# kiro-cli-skill
