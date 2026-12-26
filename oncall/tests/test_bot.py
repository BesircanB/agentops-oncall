import json

import fakeredis
import pytest

import actions
from bot import Bot
from diagnosis import Diagnosis

OWNER = 42
ROLLBACK = {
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


def result(**changes):
    return {
        "id": "abc",
        "job": {"namespace": "demo", "alertname": "DeploymentUnavailable"},
        "diagnosis": ROLLBACK | changes,
        "tools_used": ["get_pods()"],
        "seconds": 6.2,
        "cost_usd": 0.001,
    }


class FakeTelegram:
    chat = OWNER

    def __init__(self):
        self.sent, self.edits = [], []

    def send(self, text, buttons=None):
        self.sent.append((text, buttons))

    def edit(self, message, text):
        self.edits.append(text)

    def call(self, method, **body):
        return {}


class FakeKubernetes:
    """One deployment "api" with a good revision 1 and a broken revision 2."""

    def __init__(self):
        self.patches = []

    def request(self, method, path, **kwargs):
        if path.endswith("/replicasets"):
            return {
                "items": [
                    {
                        "metadata": {"annotations": {"deployment.kubernetes.io/revision": n}, "ownerReferences": [{"uid": "u1"}]},
                        "spec": {"template": {"metadata": {"labels": {"app": "api", "pod-template-hash": n}}, "image": image}},
                    }
                    for n, image in (("1", "good"), ("2", "bad"))
                ]
            }
        return {
            "metadata": {"uid": "u1", "resourceVersion": "7", "generation": 3},
            "spec": {"replicas": 2, "template": {"metadata": {"labels": {"app": "api"}}, "image": "bad"}},
            "status": {"observedGeneration": 3, "replicas": 2, "readyReplicas": 2, "updatedReplicas": 2},
        }

    def patch(self, path, changes):
        self.patches.append((path, changes))


@pytest.fixture
def bot():
    return Bot(FakeTelegram(), fakeredis.FakeRedis(), FakeKubernetes())


def press(bot, data, user=OWNER):
    message = {"message_id": 1, "chat": {"id": user}, "text": "old"}
    bot.pressed({"id": "q", "from": {"id": user}, "message": message, "data": data})


def test_approve_rolls_back_to_the_good_version(bot):
    bot.announce(result())
    assert [b["callback_data"] for b in bot.telegram.sent[0][1]] == ["approve:abc", "reject:abc"]
    assert bot.k8s.patches == []  # nothing happens before the press
    press(bot, "approve:abc")
    [(path, changes)] = bot.k8s.patches
    assert path == "/apis/apps/v1/namespaces/demo/deployments/api"
    assert changes[-1]["value"] == {"metadata": {"labels": {"app": "api"}}, "image": "good"}
    assert "Fixed" in bot.telegram.edits[-1]


def test_reject_changes_nothing(bot):
    bot.announce(result())
    press(bot, "reject:abc")
    press(bot, "approve:abc")  # too late to change your mind
    assert bot.k8s.patches == []


def test_double_tap_runs_once(bot):
    bot.announce(result())
    press(bot, "approve:abc")
    press(bot, "approve:abc")
    assert len(bot.k8s.patches) == 1


def test_strangers_cannot_approve(bot):
    bot.announce(result())
    press(bot, "approve:abc", user=666)
    assert bot.k8s.patches == []


@pytest.mark.parametrize("data", ["approve:unknown", "approve:", "delete:abc", ""])
def test_unknown_presses_do_nothing(bot, data):
    bot.announce(result())
    press(bot, data)
    assert bot.k8s.patches == []


def test_no_buttons_without_a_fix(bot):
    bot.announce(result(action="none", target_namespace=None, target_kind=None, target_name=None, revision=None))
    assert bot.telegram.sent[0][1] is None


@pytest.mark.parametrize(
    "changes",
    [
        {"target_name": "secret-app"},
        {"target_namespace": "data"},
        {"action": "scale", "replicas": 4, "target_namespace": "data", "target_kind": "statefulset", "target_name": "postgres"},
    ],
)
def test_targets_outside_the_list_get_no_button_and_cannot_run(bot, changes):
    bot.announce(result(**changes))
    assert bot.telegram.sent[0][1] is None
    press(bot, "approve:abc")
    assert bot.k8s.patches == []


def test_scale_and_restart(bot):
    actions.execute(Diagnosis(**ROLLBACK | {"action": "scale", "replicas": 2}), bot.k8s)
    actions.execute(Diagnosis(**ROLLBACK | {"action": "restart"}), bot.k8s)
    assert bot.k8s.patches[0][1] == [{"op": "replace", "path": "/spec/replicas", "value": 2}]
    assert "oncall/restarted-at" in json.dumps(bot.k8s.patches[1][1])


def test_a_failed_fix_is_reported(bot, monkeypatch):
    def broken(d, k8s):
        raise RuntimeError("Kubernetes answered 403")

    monkeypatch.setattr(actions, "execute", broken)
    bot.announce(result())
    press(bot, "approve:abc")
    assert "it failed: Kubernetes answered 403" in bot.telegram.edits[-1]
