# ACP Protocol Reference

Agent Communication Protocol (ACP) は Kiro CLI が提供する JSON-RPC 2.0 over stdio のエージェント間通信プロトコル。

## Transport

- kiro-cli を `acp` サブコマンドで起動し、stdin/stdout で JSON-RPC メッセージを交換
- 各メッセージは1行の JSON（改行区切り）
- stderr はログ出力用（プロトコルメッセージには使用しない）

## Protocol Flow

```
Client                          Kiro (ACP Server)
  |                                    |
  |--- initialize ------------------>  |
  |<-- initialize response ----------  |
  |                                    |
  |--- session/new ----------------->  |
  |<-- session/new response ---------  |  (returns sessionId)
  |                                    |
  |--- session/prompt -------------->  |
  |<-- session/update (notification) - |  (streaming chunks)
  |<-- session/update (notification) - |  (more chunks)
  |<-- _kiro.dev/metadata (notif.) --  |  (context usage)
  |<-- session/prompt response ------  |  (final result)
  |                                    |
```

## Messages

### initialize (Client → Kiro)

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "initialize",
  "params": {
    "protocolVersion": "2025-01-01",
    "clientInfo": { "name": "ask-kiro-aws", "version": "1.0.0" },
    "capabilities": {}
  }
}
```

Response:
```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "result": {
    "agentInfo": { "name": "kiro-cli", "version": "2.3.0" },
    "agentCapabilities": { ... }
  }
}
```

### session/new (Client → Kiro)

**必須パラメータ**: `cwd` と `mcpServers`

```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "method": "session/new",
  "params": {
    "cwd": "/path/to/project",
    "mcpServers": []
  }
}
```

Response:
```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "result": {
    "sessionId": "uuid-string"
  }
}
```

### session/load (Client → Kiro)

既存セッションの再開。セッションは `~/.kiro/sessions/cli/<session-id>.json` に永続化される。

```json
{
  "jsonrpc": "2.0",
  "id": 3,
  "method": "session/load",
  "params": {
    "sessionId": "uuid-string",
    "cwd": "/path/to/project",
    "mcpServers": []
  }
}
```

### session/prompt (Client → Kiro)

```json
{
  "jsonrpc": "2.0",
  "id": 4,
  "method": "session/prompt",
  "params": {
    "sessionId": "uuid-string",
    "prompt": [
      { "type": "text", "text": "Describe all ECS clusters in ap-northeast-1" }
    ]
  }
}
```

### session/update (Kiro → Client, Notification)

ストリーミング中のテキストチャンク:

```json
{
  "jsonrpc": "2.0",
  "method": "session/update",
  "params": {
    "sessionId": "uuid-string",
    "update": {
      "sessionUpdate": "agent_message_chunk",
      "content": { "type": "text", "text": "chunk of response text..." }
    }
  }
}
```

ツール実行通知:

```json
{
  "jsonrpc": "2.0",
  "method": "session/update",
  "params": {
    "sessionId": "uuid-string",
    "update": {
      "sessionUpdate": "tool_use",
      "toolName": "bash",
      "input": { "command": "aws ecs list-clusters --region ap-northeast-1" }
    }
  }
}
```

### _kiro.dev/metadata (Kiro → Client, Notification)

コンテキスト使用率とクレジット情報:

```json
{
  "jsonrpc": "2.0",
  "method": "_kiro.dev/metadata",
  "params": {
    "contextUsagePercentage": 42.5,
    "credits": 12
  }
}
```

### session/request_permission (Kiro → Client)

`--trust-all-tools` を使わない場合に送信される権限リクエスト:

```json
{
  "jsonrpc": "2.0",
  "id": 100,
  "method": "session/request_permission",
  "params": {
    "sessionId": "uuid-string",
    "tool": "bash",
    "input": { "command": "aws s3 rm s3://bucket/key" }
  }
}
```

## Context Management

| Threshold | Action |
|-----------|--------|
| < 50% | Normal operation |
| 50-80% | Monitor, consider wrapping up complex investigations |
| > 80% | Warning zone — start planning new session |
| > 95% | Critical — responses may be truncated |

## Error Codes

| Code | Meaning | Recovery |
|------|---------|----------|
| -32600 | Invalid Request | Check message format |
| -32601 | Method not found | Check kiro-cli version |
| -32602 | Invalid params | Check required fields (cwd, mcpServers) |
| -32603 | Internal error | Often: session not found, retry with session/new |
| -32700 | Parse error | Check JSON format |

## Session Persistence

セッションは `~/.kiro/sessions/cli/` ディレクトリに JSON として保存される。session/prompt 完了後に自動永続化される。session/load で復元すると、以前の会話コンテキストとファイル変更履歴が維持される。

## CLI Options

```
kiro-cli acp [OPTIONS]

--agent <AGENT>           使用するエージェント名
--model <MODEL>           モデルID
--trust-all-tools         全ツール自動承認
--trust-tools <NAMES>     指定ツールのみ自動承認
--agent-engine <ENGINE>   rust (default) | kas
```
