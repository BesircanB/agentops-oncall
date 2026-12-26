import asyncio
import json

import pytest
from mcp import Client

import tools


def call(tool, **arguments):
    async def run():
        async with Client(tools.server) as client:
            return await client.call_tool(tool, arguments)

    return asyncio.run(run())


def answer(result):
    assert not result.is_error, result.content
    if result.structured_content:
        return result.structured_content["result"]
    return json.loads(result.content[0].text)


@pytest.fixture
def kubernetes(monkeypatch):
    """Fake Kubernetes answers, by the last part of the path."""
    items = {}

    async def fake(path):
        return items.get(path.rsplit("/", 1)[1], [])

    monkeypatch.setattr(tools, "get_kubernetes", fake)
    return items


@pytest.fixture
def requests(monkeypatch):
    """Records queries to Loki and Prometheus and answers with nothing found."""
    seen = []

    async def fake(source, url, params=None):
        seen.append(params["query"])
        return {"data": {"resultType": "vector", "result": []}}

    monkeypatch.setattr(tools, "get_json", fake)
    return seen


CRASHED = {
    "metadata": {"name": "api-1", "creationTimestamp": "2026-12-26T10:00:00Z"},
    "spec": {"containers": [{"name": "api", "env": [{"name": "TOKEN", "value": "hunter2"}], "resources": {"limits": {"memory": "160Mi"}}}]},
    "status": {
        "phase": "Running",
        "containerStatuses": [
            {
                "name": "api",
                "image": "demo-api:0.1.0",
                "ready": False,
                "restartCount": 4,
                "state": {"waiting": {"reason": "CrashLoopBackOff", "message": "x" * 5000}},
                "lastState": {"terminated": {"reason": "OOMKilled", "exitCode": 137, "finishedAt": "2026-12-26T10:05:00Z"}},
            }
        ],
    },
}


def test_every_tool_is_marked_read_only():
    async def run():
        async with Client(tools.server) as client:
            return (await client.list_tools()).tools

    listed = asyncio.run(run())
    assert {t.name for t in listed} == {"get_pods", "get_events", "get_deploys", "get_logs", "query_metrics"}
    assert all(t.annotations.read_only_hint for t in listed)


def test_pods_show_why_a_container_stopped(kubernetes):
    kubernetes["pods"] = [CRASHED]
    [pod] = answer(call("get_pods", namespace="demo"))
    [container] = pod["containers"]
    assert container["now"]["reason"] == "CrashLoopBackOff"
    assert container["previous"]["reason"] == "OOMKilled"
    assert container["previous"]["exit_code"] == 137
    assert container["restarts"] == 4


def test_environment_variables_are_never_returned(kubernetes):
    kubernetes["pods"] = [CRASHED]
    assert "hunter2" not in str(call("get_pods", namespace="demo"))


def test_long_messages_are_cut(kubernetes):
    kubernetes["pods"] = [CRASHED]
    assert "x" * 1000 not in str(call("get_pods", namespace="demo"))


def test_other_namespaces_are_refused(kubernetes):
    assert call("get_pods", namespace="kube-system").is_error


def test_deploys_list_newest_revision_first(kubernetes):
    template = lambda image: {"template": {"spec": {"containers": [{"image": image}]}}}
    kubernetes["deployments"] = [
        {"metadata": {"name": "api"}, "spec": {"replicas": 2, **template("api:bad")}, "status": {"readyReplicas": 0}}
    ]
    kubernetes["replicasets"] = [
        {
            "metadata": {
                "creationTimestamp": f"2026-12-26T1{n}:00:00Z",
                "annotations": {"deployment.kubernetes.io/revision": str(n)},
                "ownerReferences": [{"kind": "Deployment", "name": "api"}],
            },
            "spec": template(image),
            "status": {},
        }
        for n, image in [(1, "api:good"), (2, "api:bad")]
    ]
    [api] = answer(call("get_deploys", namespace="demo"))
    assert [r["images"] for r in api["revisions"]] == [["api:bad"], ["api:good"]]
    assert (api["wanted"], api["ready"]) == (2, 0)


def test_search_text_cannot_change_the_log_query(requests):
    answer(call("get_logs", namespace="demo", name="api", contains='x" } or {namespace="kube-system'))
    [query] = requests
    assert query.startswith('{namespace="demo", pod=~"api.*"} |~ "(?i)')
    assert '\\"' in query and 'x" }' not in query


def test_bad_pod_names_are_refused(requests):
    assert call("get_logs", namespace="demo", name='api"}').is_error
    assert requests == []
