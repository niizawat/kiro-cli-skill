---
name: ask-kiro-aws
description: >
  This skill should be used when the user asks to "deploy to AWS", "CDK synth",
  "CDK deploy", "CDK diff", "check CloudFormation", "investigate AWS infrastructure",
  "AWS architecture", "ask kiro", "kiro に聞いて", "kiro に委譲",
  "AWS CLI command", "infrastructure troubleshooting", "check AWS costs",
  or any request involving AWS cloud infrastructure operations and investigations.
allowed-tools: Bash(python3 *acp_client.py*), Bash(bash *check_kiro.sh*), Bash(python3 *aws_auth.py*)
---

# Ask Kiro AWS

Delegate AWS infrastructure operations and investigations to Kiro CLI via the Agent Communication Protocol (ACP). Kiro runs as an independent agent with its own context window, AWS tool access, and CDK/CloudFormation awareness.

## Prerequisites

Before first delegation, verify the environment:

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/check_kiro.sh"
```

If the check fails, follow the printed remediation steps. Common issues:
- Kiro CLI not installed → `curl -fsSL https://kiro.dev/install.sh | sh`
- Authentication expired → `kiro-cli login`
- Python3 not available → install via system package manager

## AWS Authentication

Before delegating AWS operations, ensure valid credentials exist for the target profile.

### Authenticate

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/aws_auth.py" --profile <PROFILE_NAME> [--region <REGION>]
```

The script automatically detects the auth method from `~/.aws/config`:

| Auth Type | Detection | Action |
|-----------|-----------|--------|
| SSO / credential_process | `sso_start_url` or `credential_process` in profile | Runs `aws sso login` if session expired |
| Assume Role + MFA | `role_arn` + `mfa_serial` | Gets OTP from 1Password (`op`), calls `sts assume-role` |
| MFA only | `mfa_serial` without `role_arn` | Gets OTP from 1Password, calls `sts get-session-token` |
| Static credentials | No special fields | Verifies with `sts get-caller-identity` |

### List Available Profiles

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/aws_auth.py" --list-profiles
```

### Check Existing Credentials

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/aws_auth.py" --profile <PROFILE_NAME> --check
```

### Authentication Flow

1. If the user specifies a profile, authenticate with that profile first
2. If authentication succeeds, include `AWS_PROFILE=<profile>` in the delegated prompt context
3. If authentication fails with `mfa_token_required`, ask the user to approve MFA token retrieval
4. If no profile is specified, ask the user which profile to use (show `--list-profiles` output)

## Safety Rules for AWS Operations

**Critical**: Classify every delegation request before execution.

### Operation Classification

| Category | Approval | Keywords |
|----------|----------|----------|
| Read-only (investigation) | Not required | describe, list, get, diff, synth, show, check, investigate, analyze, explain |
| Mutative (changes) | **User approval required** | deploy, create, update, delete, destroy, put, modify, remove, bootstrap, migrate, rollback |
| Destructive | **User approval + warning** | destroy, drop, delete (production), force-delete, purge |

### Approval Flow

For mutative or destructive operations:

1. Present the user with: what will change, affected resources, blast radius
2. Wait for explicit user approval
3. Only after approval, execute with `--mode mutative`

For read-only operations, delegate immediately with `--mode readonly` (default).

## Session Strategy

| Scenario | Action |
|----------|--------|
| New investigation or task | Create new session (omit `--session-id`) |
| Follow-up question on same topic | Reuse session (pass `--session-id` from previous response) |
| Context usage > 80% warning | Start fresh session, summarize prior findings in prompt |
| Different project directory | Always create new session |

Store the `SESSION_ID` from each response for potential session reuse within the same conversation.

## Delegation

### Full Workflow: Authenticate then Delegate

The delegating agent handles authentication and passes credentials to Kiro:

1. Run `aws_auth.py` to obtain temporary credentials
2. Parse the output to extract `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`
3. Pass credentials to `acp_client.py` via `--aws-*` flags

```bash
# Step 1: Authenticate
python3 "${CLAUDE_SKILL_DIR}/scripts/aws_auth.py" --profile <PROFILE> --region <REGION>

# Step 2: Delegate with credentials (read-only)
python3 "${CLAUDE_SKILL_DIR}/scripts/acp_client.py" \
  --prompt "TASK_DESCRIPTION" \
  --cwd "$(pwd)" \
  --mode readonly \
  --aws-access-key-id "<KEY>" \
  --aws-secret-access-key "<SECRET>" \
  --aws-session-token "<TOKEN>" \
  --aws-region "<REGION>"
```

For approved mutative operations:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/acp_client.py" \
  --prompt "TASK_DESCRIPTION" \
  --cwd "$(pwd)" \
  --mode mutative \
  --aws-access-key-id "<KEY>" \
  --aws-secret-access-key "<SECRET>" \
  --aws-session-token "<TOKEN>" \
  --aws-region "<REGION>"
```

For profiles using SSO or credential_process (where export-credentials provides temporary creds), alternatively pass just the profile name:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/acp_client.py" \
  --prompt "TASK_DESCRIPTION" \
  --cwd "$(pwd)" \
  --mode readonly \
  --aws-profile "<PROFILE>" \
  --aws-region "<REGION>"
```

To resume a session:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/acp_client.py" \
  --prompt "FOLLOW_UP_QUESTION" \
  --cwd "$(pwd)" \
  --session-id "PREVIOUS_SESSION_ID" \
  --aws-access-key-id "<KEY>" \
  --aws-secret-access-key "<SECRET>" \
  --aws-session-token "<TOKEN>" \
  --aws-region "<REGION>"
```

### Arguments

| Flag | Required | Default | Description |
|------|----------|---------|-------------|
| `--prompt` | Yes | — | Task or question to delegate |
| `--cwd` | No | Current directory | Working directory for Kiro |
| `--mode` | No | `readonly` | `readonly` or `mutative` |
| `--session-id` | No | — | Resume existing session |
| `--agent` | No | — | Named agent to use |
| `--aws-access-key-id` | No | — | Temporary AWS access key ID |
| `--aws-secret-access-key` | No | — | Temporary AWS secret access key |
| `--aws-session-token` | No | — | Temporary AWS session token |
| `--aws-region` | No | — | AWS region for Kiro operations |
| `--aws-profile` | No | — | AWS profile name (for SSO/credential_process) |
| `--list-sessions` | No | — | Show recent sessions |

## Constructing the Prompt

Build effective prompts for Kiro by including relevant context:

### Required Context

- AWS credentials (passed via `--aws-*` flags, injected into Kiro's process environment)
- AWS region
- Account context if relevant (dev/staging/prod)
- Specific resource identifiers (stack names, bucket names, ARNs)

### Prompt Template

```
[Context]
- Region: <region>
- Project: <project directory description>
- Stack: <stack name if applicable>

[Task]
<clear description of what to investigate or execute>

[Constraints]
- AWS credentials are pre-configured in your environment
- <any specific constraints or preferences>
```

### Examples

- Investigation: "List all ECS services in ap-northeast-1 that have desired count != running count. Show task failure reasons."
- CDK: "Run cdk diff for the ApiStack and summarize what resources will change."
- Architecture: "Analyze the CDK code in ./lib/ and suggest improvements for high availability."

## Response Handling

The ACP client outputs three sections:

```
SESSION_ID:<uuid>
CONTEXT_PCT:<percentage>
---RESPONSE---
<Kiro's full response text>
```

### Processing Rules

1. Extract `SESSION_ID` for potential session reuse
2. Check `CONTEXT_PCT` — if > 80%, note that the next call should start a fresh session
3. Relay Kiro's response to the user, summarizing if verbose
4. If Kiro executed commands, include the key outputs
5. If Kiro made file changes, list the modified files

## Error Handling

| Error | Detection | Recovery |
|-------|-----------|----------|
| kiro-cli not found | check_kiro.sh exit code 1 | Print install instructions |
| Auth expired | check_kiro.sh exit code 2 | Instruct: `kiro-cli login` |
| Session not found | acp_client.py exits with "session_not_found" | Retry without `--session-id` |
| Context overflow | CONTEXT_PCT > 95% | Start new session, include summary |
| Timeout (180s) | acp_client.py exits with "timeout" | Retry once with simplified prompt |
| Connection error | acp_client.py exits with "connection_error" | Check `kiro-cli doctor` |

## Additional Resources

### Reference Files

For detailed protocol documentation and delegation patterns:
- **`references/acp-protocol.md`** — ACP JSON-RPC 2.0 protocol details, message formats, session lifecycle
- **`references/delegation-patterns.md`** — AWS-specific prompt patterns for CDK, CloudFormation, CLI operations
