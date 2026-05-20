# AWS Delegation Patterns

Kiro CLI へのAWS操作委譲で効果的なプロンプトパターン集。

## CDK Operations

### cdk diff（読み取り専用）

```
[Context]
- Region: ap-northeast-1
- CDK App: ./bin/app.ts
- Stack: MyServiceStack

[Task]
Run `cdk diff MyServiceStack` and summarize:
1. Resources to be added
2. Resources to be modified (highlight breaking changes)
3. Resources to be removed
4. Security-related changes (IAM, SG)
```

### cdk synth（読み取り専用）

```
[Context]
- Region: ap-northeast-1
- CDK App: ./bin/app.ts

[Task]
Run `cdk synth` and analyze the generated CloudFormation template.
Focus on:
- Resource count and types
- Any potential issues or anti-patterns
- Cost implications of the resources defined
```

### cdk deploy（変更操作 — 要承認）

```
[Context]
- Region: ap-northeast-1
- CDK App: ./bin/app.ts
- Stack: MyServiceStack
- Environment: staging

[Task]
Deploy MyServiceStack to staging.
1. First run `cdk diff` to confirm changes
2. If changes look safe, proceed with `cdk deploy --require-approval never`
3. Report deployment status and any outputs
```

### cdk bootstrap（変更操作 — 要承認）

```
[Context]
- Region: ap-northeast-1
- Account: 123456789012

[Task]
Bootstrap the CDK toolkit stack for this account/region.
Run: cdk bootstrap aws://123456789012/ap-northeast-1
```

## CloudFormation Analysis

### テンプレート解析（読み取り専用）

```
[Context]
- Template: ./cloudformation/main.yaml

[Task]
Analyze this CloudFormation template:
1. List all resources with their types
2. Identify dependencies between resources
3. Check for security best practices (encryption, least privilege)
4. Estimate monthly cost using on-demand pricing
```

### スタック状態調査（読み取り専用）

```
[Context]
- Region: ap-northeast-1
- Stack: production-api-stack

[Task]
Investigate the current state of production-api-stack:
1. Stack status and last update time
2. Any resources in failed state
3. Recent events (last 20)
4. Stack outputs
```

### ドリフト検出（読み取り専用）

```
[Context]
- Region: ap-northeast-1
- Stack: production-api-stack

[Task]
Detect configuration drift:
1. Run `aws cloudformation detect-stack-drift`
2. Wait for detection to complete
3. Report drifted resources with actual vs expected values
```

## AWS CLI Investigation

### リソース調査

```
[Context]
- Region: ap-northeast-1
- Service: ECS

[Task]
List all ECS clusters and for each:
- Service count and status
- Task definition versions in use
- Any services with desired != running count
- Recent deployment failures
```

### コスト分析（読み取り専用）

```
[Context]
- Account: current account
- Period: last 30 days

[Task]
Analyze AWS costs:
1. Total spend by service (top 10)
2. Day-over-day trend
3. Any anomalies or unexpected spikes
4. Resources that could be rightsized

Use: aws ce get-cost-and-usage
```

### セキュリティ監査（読み取り専用）

```
[Context]
- Region: ap-northeast-1

[Task]
Security quick audit:
1. S3 buckets with public access
2. Security groups with 0.0.0.0/0 on non-80/443 ports
3. IAM users with console access but no MFA
4. RDS instances without encryption
```

### ネットワーク調査（読み取り専用）

```
[Context]
- Region: ap-northeast-1
- VPC: vpc-xxxxx (or "default VPC")

[Task]
Map the network topology:
1. Subnets (public/private classification)
2. Route tables and their associations
3. NAT Gateways and Internet Gateways
4. VPC endpoints configured
5. Peering connections
```

## Multi-Turn Investigation Patterns

### 段階的トラブルシューティング

Turn 1（新セッション）:
```
[Context]
- Region: ap-northeast-1
- Service: ECS service "api-service" in cluster "production"

[Task]
The API service is returning 503 errors. Start investigation:
1. Check service status and running task count
2. Check recent task failures and stop reasons
3. Check target group health
```

Turn 2（セッション再利用）:
```
Based on the findings, dig deeper:
1. Check CloudWatch logs for the failing tasks (last 30 minutes)
2. Check if there were recent deployments
3. Check container resource utilization (CPU/memory)
```

Turn 3（セッション再利用）:
```
It seems to be a memory issue. Help me:
1. What's the current task definition memory limit?
2. What's the actual memory usage pattern?
3. Suggest an appropriate memory limit based on the data
```

### アーキテクチャレビュー

Turn 1:
```
[Context]
- CDK code in: ./lib/

[Task]
Review the CDK architecture code and provide:
1. High-level architecture diagram (text-based)
2. Identified patterns (3-tier, microservices, etc.)
3. Potential single points of failure
```

Turn 2（セッション再利用）:
```
Based on your review, suggest improvements for:
1. High availability (multi-AZ, failover)
2. Cost optimization (reserved instances, spot, graviton)
3. Security hardening
```

## Prompt Best Practices

### Include Context

Always provide:
- **Region**: AWS region for the operation
- **Account context**: dev/staging/production (affects risk level)
- **Resource identifiers**: Stack names, service names, ARNs
- **Current state**: What's known, what triggered the investigation

### Be Specific

- Name the exact AWS CLI commands or CDK operations expected
- Specify output format preferences (summary, detailed, JSON)
- Set scope boundaries (e.g., "only this VPC", "only non-production")

### Limit Scope

- One topic per prompt for clarity
- Use follow-up prompts (session reuse) for drilling down
- Avoid "investigate everything" — specify what to look at

### Request Format

End prompts with output expectations:
- "Summarize findings in a table"
- "List actionable recommendations"
- "Show the exact commands you ran and their output"
- "Report only issues, skip healthy resources"
