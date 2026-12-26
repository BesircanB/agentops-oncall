import asyncio
import json

import pytest
from mcp.server.mcpserver import MCPServer

import agent

JOB = {"id": "abc", "alertname": "DeploymentUnavailable", "namespace": "demo", "alerts": []}
GOOD = {
    "root_cause": "Revision 2 uses an image that does not exist.",
    "evidence": ["get_pods api: ImagePullBackOff"],
    "confidence": "high",
    "action": "rollback",
    "explanation": "Revision 1 worked.",
    "target_namespace": "demo",
    "target_kind": "deployment",
    "target_name": "api",
    "revision": 1,
}


class FakeModel:
    """Plays back prepared tool calls and remembers what it was shown."""

    def __init__(self, *turns):
        self.turns, self.cost, self.used, self.choices = list(turns), 0.0, {"fake"}, []

    async def ask(self, messages, tools, tool_choice):
        self.seen = messages
        self.choices.append(tool_choice)
        self.cost += 0.001
        turn = self.turns.pop(0) if len(self.turns) > 1 else self.turns[0]
        calls = [{"id": f"c{i}", "function": {"name": n, "arguments": a if isinstance(a, str) else json.dumps(a)}} for i, (n, a) in enumerate(turn)]
        return {"role": "assistant", "content": None, "tool_calls": calls}


def investigate(model, firing=("DeploymentUnavailable",)):
    firing = list(firing)
    server = MCPServer("fake")

    @server.tool()
    def get_pods(namespace: str) -> str:
        return "api-1 ImagePullBackOff"

    @server.tool()
    def query_metrics(promql: str) -> list[str]:
        return firing

    return asyncio.run(agent.run(JOB, server, model))


LOOK = [("get_pods", {"namespace": "demo"})]


def test_looks_then_hands_in_a_diagnosis():
    model = FakeModel(LOOK, [("submit_diagnosis", GOOD)])
    result = investigate(model)
    assert result["diagnosis"]["action"] == "rollback"
    assert result["tools_used"] == ["get_pods(namespace=demo)"]
    assert (result["steps"], result["cost_usd"]) == (2, 0.002)
    assert "ImagePullBackOff" in str(model.seen)


def test_a_guess_without_looking_is_refused():
    model = FakeModel([("submit_diagnosis", GOOD)], LOOK, [("submit_diagnosis", GOOD)])
    assert investigate(model)["steps"] == 3


@pytest.mark.parametrize(
    "bad",
    [
        GOOD | {"action": "delete_everything"},
        GOOD | {"revision": None},
        GOOD | {"target_namespace": "kube-system"},
        GOOD | {"action": "scale", "replicas": 500},
        GOOD | {"command": "rm -rf /"},
        "{not json",
    ],
)
def test_bad_answers_go_back_to_the_model(bad):
    model = FakeModel(LOOK, [("submit_diagnosis", bad)], [("submit_diagnosis", GOOD)])
    assert investigate(model)["steps"] == 3
    assert "please correct it" in str(model.seen)


def test_unknown_tools_do_not_crash_it():
    model = FakeModel([("delete_pod", {})], LOOK, [("submit_diagnosis", GOOD)])
    assert investigate(model)["steps"] == 3


def test_endless_looking_stops():
    model = FakeModel(LOOK)
    with pytest.raises(RuntimeError, match="no diagnosis"):
        investigate(model)
    assert len(model.choices) == agent.MAX_STEPS
    assert model.choices[-1]["function"]["name"] == "submit_diagnosis"  # forced at the end


def test_an_incident_that_is_over_is_skipped():
    model = FakeModel(LOOK)
    assert investigate(model, firing=[]) is None
    assert model.choices == []  # no money spent
