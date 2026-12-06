from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


SourceType = Literal["company", "job_board"]
Decision = Literal["strong", "possible", "not_relevant", "insufficient_evidence", "needs_review"]


class SourceInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=8, max_length=2048)
    source_type: SourceType
    enabled: bool = True
    country_scope: str | None = Field(default=None, max_length=2, pattern=r"^[A-Za-z]{2}$")

    @field_validator("country_scope")
    @classmethod
    def normalize_country_scope(cls, value: str | None) -> str | None:
        return value.strip().upper() if value and value.strip() else None


class SourceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    url: str | None = Field(default=None, min_length=8, max_length=2048)
    source_type: SourceType | None = None
    enabled: bool | None = None
    country_scope: str | None = Field(default=None, max_length=2, pattern=r"^[A-Za-z]{2}$")

    @field_validator("country_scope")
    @classmethod
    def normalize_country_scope(cls, value: str | None) -> str | None:
        return value.strip().upper() if value and value.strip() else None


class Preferences(BaseModel):
    roles: list[str] = Field(default_factory=list, max_length=20)
    desired_work: str = Field(default="", max_length=5000)
    location: list[str] = Field(default_factory=list, max_length=20)
    seniority: list[str] = Field(default_factory=list, max_length=12)
    employment_type: list[str] = Field(default_factory=list, max_length=12)
    interactive_fallback_enabled: bool = False
    daily_refresh_enabled: bool = False
    daily_refresh_time: str = "08:00"
    timezone: str = "Asia/Ho_Chi_Minh"

    @field_validator("daily_refresh_time")
    @classmethod
    def valid_time(cls, value: str) -> str:
        datetime.strptime(value, "%H:%M")
        return value


class JobStatusUpdate(BaseModel):
    saved: bool | None = None
    applied: bool | None = None


class CVTextUpdate(BaseModel):
    text: str = Field(max_length=30000)
    consented: bool = False


class PlanGroup(BaseModel):
    name: str
    keywords: list[str] = Field(max_length=12)


class SearchPlan(BaseModel):
    role_groups: list[PlanGroup] = Field(max_length=4)
    location_aliases: list[str] = Field(default_factory=list, max_length=12)
    seniority_aliases: list[str] = Field(default_factory=list, max_length=12)


class ExplanationDraftClaim(BaseModel):
    text: str = Field(min_length=3, max_length=600)
    evidence_ids: list[str] = Field(min_length=1, max_length=12)


class ExplanationDraft(BaseModel):
    summary: ExplanationDraftClaim
    strengths: list[ExplanationDraftClaim] = Field(max_length=8)
    gaps: list[ExplanationDraftClaim] = Field(max_length=4)
    recommendation: ExplanationDraftClaim


class ResolvedEvidence(BaseModel):
    id: str
    source: Literal["jd", "cv", "profile", "jev", "preferences", "job"]
    quote: str = Field(min_length=1, max_length=520)


class GroundedClaim(BaseModel):
    text: str = Field(min_length=3, max_length=600)
    evidence: list[ResolvedEvidence] = Field(min_length=1, max_length=12)


class JobExplanation(BaseModel):
    summary: GroundedClaim
    strengths: list[GroundedClaim] = Field(max_length=8)
    gaps: list[GroundedClaim] = Field(max_length=4)
    recommendation: GroundedClaim
    fallback: bool = False
    provider: Literal["deepseek", "deterministic_fallback"] = "deepseek"


class VerifiedJob(BaseModel):
    id: str
    title: str
    company: str
    location: str | None = None
    employment_type: str | None = None
    description: str
    posted_at: date | None = None
    posted_at_raw: str | None = None
    posted_at_source: str | None = None
    posted_at_confidence: Literal["high", "medium", "low"] | None = None
    job_url: str
    apply_url: str | None = None
    external_namespace: str | None = None
    external_id: str | None = None
    first_seen_at: datetime
    last_seen_at: datetime
    last_verified_at: datetime
