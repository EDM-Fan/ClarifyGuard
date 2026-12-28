from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Rule(Strict):
    id: str
    effect: Literal["allow", "deny"]
    roles: list[str] = Field(min_length=1)
    actions: list[str] = Field(min_length=1)
    resource: str
    require: dict[str, bool] = {}  # condition -> must be True; omit unrequired conditions
    enabled: bool = True

    @field_validator("require")
    @classmethod
    def require_values_must_be_true(cls, value: dict[str, bool]) -> dict[str, bool]:
        invalid = [name for name, needed in value.items() if needed is not True]
        if invalid:
            raise ValueError(
                "require values must be True; name conditions positively "
                "(e.g. not_approved) and omit conditions that are not required: "
                + ", ".join(invalid)
            )
        return value


class Policy(Strict):
    rules: list[Rule]


class Request(Strict):
    id: str
    role: str
    action: str
    resource: str
    attrs: dict[str, bool] = {}
    expected: Literal["Allow", "Deny"] | None = None


class Ambiguity(Strict):
    ambiguity_id: str
    field: str
    policy_path: str
    possible_values: list[bool] = Field(min_length=2, max_length=2)
    question: str
    answer_true: str  # Plain English explanation of what value=True means
    answer_false: str  # Plain English explanation of what value=False means
    current_value: bool | None = None
    status: Literal["unresolved", "resolved"] = "unresolved"


class Vocabulary(Strict):
    roles: list[str]
    actions: list[str]
    resources: list[str]
    attributes: list[str]


class Scenario(Strict):
    requirement_id: str
    domain: str
    original_text: str
    vocabulary: Vocabulary
    base_policy: Policy
    ambiguities: list[Ambiguity]
    unsupported_reason: str | None = None  # why sentence can't be represented in rule format
    answers: dict[str, bool] = {}       # scripted answers by ambiguity_id
    generic_answers: list[str] = []     # scripted replies for B2
    reviewed: bool = False              # set true only after human review