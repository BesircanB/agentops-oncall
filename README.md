# AI On-Call Engineer

When an app on Kubernetes breaks, an AI agent looks for the cause with read-only tools and sends its diagnosis to Telegram, with evidence and a suggested fix. Nothing changes until a person approves it there.

Final-year project by Beşir Can Barutçu, Software Engineering, Fırat University.

> **Status (December 2026):** the MVP works end to end on a real server: alert, diagnosis, approval, fix. See [What is next](#what-is-next) for the parts that are not built yet.

## Demo video

A bad release breaks the shop, the agent finds the cause, and a person approves the fix. The waiting time is cut.

![Demo: the shop breaks, the diagnosis arrives in Telegram, a person approves it, and the shop works again](media/demo.gif)

[Watch it with sound (Turkish, 44 seconds)](media/demo.mp4)

## How it works

```
Demo shop breaks
      │
Prometheus + Alertmanager ──► intake ──► RabbitMQ ──► AI agent ──► RabbitMQ ──► Telegram bot
      notice the problem                               │     │                      │
                                       read-only tools ┘     └ LLM gateway          │ a person approves
                                  (Pods, events, deploys,       └ OpenRouter        ▼
                                       logs, metrics)                        restart / rollback / scale
```

1. **Alert.** Prometheus notices the problem. Related alerts become one incident.
2. **Queue.** The incident waits in RabbitMQ. A failed job is tried 3 times, then kept in a separate queue.
3. **Diagnosis.** The agent investigates with five read-only tools and hands in a cause, evidence, a confidence level and an action.
4. **Approval.** The Telegram bot shows the diagnosis with Approve and Reject buttons.
5. **Fix.** The bot runs the approved action and checks that the app is healthy again.

## Results so far

One real run on 26 December 2026, with a bad release of the demo shop:

| Measure | Result |
|---|---|
| Release breaks the shop → diagnosis in Telegram | 68 s |
| Time the AI needed for the diagnosis | 5.9 s |
| Approval → shop healthy again | 9 s |
| Cost of the model calls | about $0.001 |

Both models (DeepSeek V4.1 Flash and the backup, GLM 5.3 Flash) were right in 10 of 10 test runs. That covers only two easy failures, so it is not a benchmark yet.

## Safety

- The agent can only read. Its tools use a Kubernetes account with no write access and no access to Secrets, and the agent itself cannot reach the internet.
- Only the bot can change something, and it has no AI in it. It runs only restart, rollback and scale, on a fixed list of targets.
- Only one Telegram chat can approve, once per incident, within 30 minutes.
- Every model call goes through our own gateway. It masks known secret formats, uses only providers that do not store data, and stops at $2 per month.
- Logs are treated as data, never as instructions.

## Folders

| Path | What is in it |
|---|---|
| `oncall/` | Alert intake, agent, read-only tools, Telegram bot, fixes |
| `gateway/` | LLM gateway: budget, rate limit, secret masking, backup model |
| `demo/api/` | The demo shop API that we break on purpose |
| `deploy/` | Kubernetes manifests, deployed by Argo CD |
| `infra/` | Terraform for the Azure server, setup and demo scripts |
| `agentops/`, `redteam/` | Planned, still empty |

## Tests

```
cd oncall        # or gateway, or demo/api
pip install -r requirements-dev.txt
python -m pytest -q
```

Two queue tests in `oncall` need a real RabbitMQ (`TEST_AMQP_URL`). They are skipped without it and run in GitHub Actions.

## Demo

Needs `kubectl` access to the server, plus Azure CLI (signed in) and Terraform for `start.ps1`.

```
.\infra\start.ps1        # start the server
.\infra\demo-reset.ps1   # healthy shop; then wait two minutes
.\infra\demo-break.ps1   # roll out a broken version
```

The diagnosis arrives in Telegram about a minute later.

## What is next

- Image and cluster scanning (Trivy, kube-bench), traces of every model and tool call, spending alerts
- A real evaluation: 8 failure types, accuracy, time and cost
- Prompt-injection tests based on the OWASP Top 10 for agentic applications
- **AgentOps lite:** when a fix needs a code change, coding agents prepare a pull request for a person to review
