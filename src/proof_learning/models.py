from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


Dimension = Literal["definitions", "tool_selection", "proof_construction", "transfer"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Review(StrictModel):
    verdict: Literal["pass", "gap", "uncertain"]
    summary: str = Field(max_length=600)
    first_gap: str = Field(max_length=600)
    valid_steps: list[str] = Field(max_length=4)
    dimensions: list[Dimension] = Field(max_length=4)
    methods: list[str] = Field(max_length=4)


class Choice(StrictModel):
    item_id: str
    reason: str = Field(max_length=300)


class Explanation(StrictModel):
    text: str = Field(min_length=1, max_length=2400)


class StartRequest(StrictModel):
    scope: list[str] = Field(min_length=1, max_length=4)


class Command(StrictModel):
    request_id: str = Field(min_length=8, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    version: int = Field(ge=0)
    action: Literal["submit", "hint", "solution", "explain", "next", "review", "new_session", "recheck", "resume"]
    answer: str = Field(default="", max_length=16000)
    task_id: str = Field(default="", max_length=64)


class DomainError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


class ProviderError(Exception):
    """A safe, non-secret-bearing provider failure."""
