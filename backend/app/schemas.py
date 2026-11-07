from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.route_input import route_name
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class TelegramLogin(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    telegram_id: str = Field(pattern=r"^[1-9][0-9]{0,19}$")


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    timezone: str | None = Field(default=None, min_length=1, max_length=100)

    @field_validator("name", "timezone")
    @classmethod
    def non_null(cls, value):
        if value is None:
            raise ValueError("Use an omitted field rather than null")
        return value

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Unknown IANA timezone")
        return value


class UserResolveRequest(BaseModel):
    system: str = Field(min_length=1, max_length=50)
    external_id: str = Field(min_length=1, max_length=300)
    name: str = Field(min_length=1, max_length=200)
    timezone: str = "Europe/Moscow"


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    timezone: str
    status: str
    role: str


class TrainingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date: date
    environment: Literal["indoor", "outdoor", "unknown"] = "unknown"
    discipline: Literal["rope", "bouldering", "mixed"] = "mixed"
    notes: str | None = None
    location_id: str | None = None
    gym_name: str | None = Field(default=None, max_length=200)
    section_id: str | None = None
    gear_ids: list[str] = Field(default_factory=list, max_length=50)


def known_attempt_fact(value):
    if value is None or value == "unknown":
        raise ValueError("Specify a known value")
    return value


class AttemptCreate(BaseModel):
    _known_facts = field_validator("reached_top", "clean_ascent", "belay", mode="before")(known_attempt_fact)
    _route_name = field_validator("name", mode="before")(route_name)
    model_config = ConfigDict(extra="forbid")
    route_id: str | None = None
    continue_attempt_id: str | None = None
    zone: str | None = Field(default=None, max_length=200)
    color: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=300)
    name: str | None = None
    grade: str | None = None
    section_id: str | None = None
    attempts: int = Field(default=1, ge=1)
    result: Literal["send", "project", "attempted", "unknown"] = Field(
        default="unknown", deprecated=True, description="Legacy input. Use reached_top and clean_ascent.")
    reached_top: bool | None = None
    clean_ascent: bool | None = None
    falls: int | None = Field(default=None, ge=0)
    hangs: int | None = Field(default=None, ge=0)
    style: Literal["onsight", "flash", "redpoint", "with_falls", "with_hangs", "not_reached", "unknown"] = "unknown"
    belay: Literal["lead", "top_rope", "auto_belay", "bouldering"] | None = None
    feel: Literal["easy", "comfortable", "limit", "unknown"] = "unknown"
    notes: str | None = None
    is_test: bool = False

    @field_validator("grade", mode="before")
    @classmethod
    def canonical_grade(cls, value):
        from app.grades import normalize_grade
        return normalize_grade(value) if isinstance(value, str) else value


class FinishTraining(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cancel_pending: bool = False
    duration_minutes: int | None = Field(default=None, ge=1)
    physical_state: str | None = None
    notes: str | None = None


class ResumeTraining(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)


class AttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    sequence: int
    attempts: int
    reached_top: bool | None
    clean_ascent: bool | None
    style: str
    hangs: int | None
    falls: int | None
    belay: str
    feel: str
    notes: str | None
    is_test: bool
    route_snapshot: dict


class TrainingLocation(BaseModel):
    id: str
    name: str
    region: str | None = None


class TrainingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    user_id: str
    status: str
    local_date: date
    environment: str
    discipline: str = "mixed"
    duration_minutes: int | None
    physical_state: str | None
    notes: str | None
    weather: dict | None
    version: int
    created_at: datetime
    completed_at: datetime | None
    attempts: list[AttemptResponse] = Field(default_factory=list)
    locations: list[TrainingLocation] = Field(default_factory=list)
    sectors: list[str] = Field(default_factory=list)
    grades: list[str] = Field(default_factory=list)


class ToolCommand(BaseModel):
    payload: dict[str, Any]


class TrainingPage(BaseModel):
    items: list[TrainingResponse]
    next_cursor: str | None = None
