"""The shape of a diagnosis. The model must fill it in; bad answers go back to it."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Text = Annotated[str, Field(min_length=1, max_length=800)]


class Diagnosis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root_cause: Text = Field(description="The cause in one or two simple sentences, not just the symptom")
    evidence: list[Text] = Field(
        min_length=1, max_length=5, description="Facts you saw in tool results, each with its source, e.g. 'get_logs api: ...'"
    )
    confidence: Literal["low", "medium", "high"] = Field(description="high only if the evidence shows the cause directly")
    action: Literal["restart", "rollback", "scale", "none"] = Field(
        description="rollback: a new revision broke it and an earlier one worked. restart: it is stuck and a fresh start "
        "helps. scale: too few or too many copies. none: a person must change code, configuration or something else"
    )
    explanation: Text = Field(description="Why this action fixes it. For none: what a person should do")
    target_namespace: Literal["demo", "data"] | None = Field(None, description="Required unless action is none")
    target_kind: Literal["deployment", "statefulset"] | None = Field(None, description="Required unless action is none")
    target_name: str | None = Field(None, pattern=r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$", description="Workload name, not a Pod name")
    revision: int | None = Field(None, ge=1, description="Only for rollback: the earlier revision to return to")
    replicas: int | None = Field(None, ge=1, le=4, description="Only for scale: the number of copies")

    @model_validator(mode="after")
    def action_is_complete(self):
        if self.action != "none" and not (self.target_namespace and self.target_kind and self.target_name):
            raise ValueError(f"{self.action} needs target_namespace, target_kind and target_name")
        if self.action == "rollback" and (self.target_kind != "deployment" or not self.revision):
            raise ValueError("rollback needs a deployment and a revision")
        if self.action == "scale" and not self.replicas:
            raise ValueError("scale needs replicas")
        return self
