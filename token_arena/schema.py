from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

CATEGORIES = ("code", "archive", "language", "control")
Category = Literal["code", "archive", "language", "control"]
POS = Field(gt=0, allow_inf_nan=False)


def dump(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def digest(value):
    return sha256(dump(value).encode()).hexdigest()


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Model(Strict):
    name: str = Field(min_length=1, max_length=60)
    id: str = Field(pattern=r"^[a-zA-Z0-9._/-]+$")
    input: Decimal = POS
    output: Decimal = POS
    cache_read: Decimal = Field(ge=0)
    context_floor: int = Field(ge=4096)
    tools: bool
    stream: bool
    max_parameter: Literal["max_tokens", "max_completion_tokens"]


class Config(Strict):
    protocol_version: Literal[1, 9, 11] = 1
    seed: int = Field(ge=0, le=9999999)
    models: list[Model] = Field(min_length=3, max_length=3)
    rates_checked: str
    max_output: int = Field(ge=128, le=8192)
    tool_limit: int = Field(ge=2, le=8)
    archive_records: int = Field(ge=30, le=1600)
    final_per_category: int = Field(ge=1, le=3)
    training_blocks: int = Field(ge=1, le=1)
    pilot_limit: Decimal = Field(gt=0, le=200)
    act1_limit: Decimal = Field(gt=0, le=1000)
    act3_limit: Decimal = Field(gt=0, le=1400)
    reserve: Decimal = Field(ge=0, le=500)

    @model_validator(mode="after")
    def identities(self):
        if self.protocol_version != 11 and self.act1_limit > 900:
            raise ValueError("Лимит Акта I прежней версии равен 900 ₽")
        if self.protocol_version == 11 and (
            (self.act1_limit, self.act3_limit, self.pilot_limit, self.reserve)
            != (1000, 1300, 200, 500)
            or self.final_per_category != 2
            or self.max_output != 4096
            or self.tool_limit != 7
            or [m.id for m in self.models]
            != ["moonshotai/kimi-k3", "z-ai/glm-5.3", "qwen/qwen3.8-max-0902"]
        ):
            raise ValueError("Условия Phase 11 расходятся с протоколом")
        if (
            len({m.id for m in self.models}) != 3
            or len({m.name for m in self.models}) != 3
        ):
            raise ValueError("Требуются три разных участника")
        return self

    @property
    def names(self):
        return [m.name for m in self.models]


def config(path="configs/phase9.json"):
    file = Path(path)
    if (
        str(path) in ("configs/experiment.json", "configs/phase9.json")
        and not file.exists()
    ):
        file = Path(__file__).with_name(
            "phase9.json" if str(path).endswith("phase9.json") else "default.json"
        )
    return Config.model_validate_json(file.read_bytes())


class Challenge(Strict):
    challenge_id: str
    experiment_id: str
    round_id: int
    author_model: str
    target_model: str | None
    category: Category
    title: str
    hypothesis: str
    difficulty: str
    public_prompt: str
    input_artifacts: dict
    reference_answer: str
    hidden_tests: list
    evaluation_rules: list[str]
    success_threshold: float = 1.0
    validation_status: str = "draft"
    validation_report: dict = {}
    content_hash: str = ""
    version: int = 1
    seed: int
    source_error: dict | None = None

    research: dict | None = None

    def public(self):
        return {"условие": self.public_prompt, "материалы": self.input_artifacts}

    def checksum(self):
        return digest(
            self.model_dump(
                exclude={"validation_status", "validation_report", "content_hash"}
                | ({"research"} if self.research is None else set())
            )
        )
