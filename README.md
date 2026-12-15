# AI On-Call Engineer + AgentOps lite

Two connected systems on one Kubernetes cluster:

- **AI on-call engineer** — when an alert fires, an AI agent investigates the cluster with read-only tools, explains the root cause with evidence, and proposes a fix. A human approves it in Telegram; only allowlisted actions can run.
- **AgentOps lite** — runs coding agents as isolated Kubernetes Jobs (plan → build → review), with structured handoffs, automatic "where were we" state cards and failover when a provider hits its limit.

When a fix needs a code change, the on-call engineer hands it to AgentOps, which opens a **pull request** for a human to review.

> Status: planning done, build starting. Final-year project by Beşir (Fırat University).

## Why this project

- **AI engineering:** agent loop, tool calling, MCP, context engineering, evals, guardrails, multi-agent handoffs.
- **Cloud engineering:** Terraform, k3s, Argo CD, Prometheus/Loki/Grafana, OpenTelemetry, RabbitMQ, network policies.
- **Security:** least privilege, prompt-injection red teaming (OWASP agentic Top 10), supply-chain choices, CVE scanning.

## Headline results (filled in during the build)

| Metric | Result |
|---|---|
| Correct diagnoses on injected failures | _TBD_ |
| Median time to diagnosis | _TBD_ |
| Cost per incident (cheap vs. frontier model) | _TBD_ |
| Prompt-injection attacks blocked (before / after defenses) | _TBD_ |
