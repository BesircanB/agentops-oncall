"""The only changes the on-call engineer can make, and only after approval.

Three layers: the diagnosis format allows restart, rollback and scale; TARGETS
below lists what they may touch; and the service account
(deploy/oncall/bot-rbac.yaml) can't change anything else.
"""

import ssl
import time
from datetime import datetime, timezone

import httpx2

from diagnosis import Diagnosis

ACCOUNT = "/var/run/secrets/kubernetes.io/serviceaccount"
TARGETS = {
    ("demo", "deployment", "api"): {"restart", "rollback", "scale"},
    ("demo", "deployment", "web"): {"restart", "rollback", "scale"},
    ("data", "statefulset", "postgres"): {"restart"},
}


class NotAllowed(Exception):
    pass


def check(d: Diagnosis) -> None:
    if d.action not in TARGETS.get((d.target_namespace, d.target_kind, d.target_name), set()):
        raise NotAllowed(f"{d.action} of {d.target_kind} {d.target_name} in {d.target_namespace} is not allowed")


def describe(d: Diagnosis) -> str:
    return {
        "restart": f"Restart {d.target_name}",
        "rollback": f"Roll {d.target_name} back to revision {d.revision}",
        "scale": f"Run {d.replicas} copies of {d.target_name}",
        "none": "None. A person must fix this",
    }[d.action]


class Kubernetes:
    def __init__(self):
        tls = ssl.create_default_context(cafile=f"{ACCOUNT}/ca.crt")
        self.http = httpx2.Client(base_url="https://kubernetes.default.svc", verify=tls, timeout=10)

    def request(self, method: str, path: str, **kwargs) -> dict:
        with open(f"{ACCOUNT}/token") as f:  # Kubernetes replaces this file regularly
            headers = {"Authorization": f"Bearer {f.read().strip()}"} | kwargs.pop("headers", {})
        r = self.http.request(method, path, headers=headers, **kwargs)
        if r.status_code >= 400:
            raise RuntimeError(f"Kubernetes answered {r.status_code}: {r.json().get('message', '')[:200]}")
        return r.json()

    def patch(self, path: str, changes: list[dict]) -> dict:
        return self.request("PATCH", path, json=changes, headers={"Content-Type": "application/json-patch+json"})


def _path(d: Diagnosis) -> str:
    return f"/apis/apps/v1/namespaces/{d.target_namespace}/{d.target_kind}s/{d.target_name}"


def execute(d: Diagnosis, k8s) -> None:
    check(d)
    if d.action == "scale":
        k8s.patch(_path(d), [{"op": "replace", "path": "/spec/replicas", "value": d.replicas}])
        return
    # Fails if someone else changed the workload since we read it.
    current = k8s.request("GET", _path(d))
    version = {"op": "test", "path": "/metadata/resourceVersion", "value": current["metadata"]["resourceVersion"]}
    template = current["spec"]["template"]
    if d.action == "rollback":
        template = _template_of_revision(d, current, k8s)
    else:  # the same way "kubectl rollout restart" does it
        annotations = template["metadata"].setdefault("annotations", {}) or {}
        annotations["oncall/restarted-at"] = datetime.now(timezone.utc).isoformat()
        template["metadata"]["annotations"] = annotations
    k8s.patch(_path(d), [version, {"op": "replace", "path": "/spec/template", "value": template}])


def _template_of_revision(d: Diagnosis, deployment: dict, k8s) -> dict:
    """Kubernetes keeps old versions as ReplicaSets. This is what "kubectl rollout undo" uses."""
    found = k8s.request("GET", f"/apis/apps/v1/namespaces/{d.target_namespace}/replicasets")["items"]
    for rs in found:
        owners = [o["uid"] for o in rs["metadata"].get("ownerReferences", [])]
        revision = rs["metadata"].get("annotations", {}).get("deployment.kubernetes.io/revision")
        if deployment["metadata"]["uid"] in owners and revision == str(d.revision):
            template = rs["spec"]["template"]
            template["metadata"]["labels"].pop("pod-template-hash", None)
            return template
    raise RuntimeError(f"revision {d.revision} of {d.target_name} no longer exists")


def wait_until_healthy(d: Diagnosis, k8s, seconds: float = 120, pause: float = 3) -> tuple[bool, str]:
    """Did it work? True when every wanted copy runs the new version and is ready."""
    end = time.monotonic() + seconds
    while True:
        w = k8s.request("GET", _path(d))
        wanted, s = w["spec"]["replicas"], w["status"]
        ready = min(s.get("readyReplicas", 0), s.get("updatedReplicas", 0))
        seen = s.get("observedGeneration", 0) >= w["metadata"]["generation"]
        healthy = seen and wanted > 0 and ready >= wanted and s.get("replicas", 0) == wanted
        if healthy or time.monotonic() > end:
            return healthy, f"{ready} of {wanted} copies of {d.target_name} are working"
        time.sleep(pause)
