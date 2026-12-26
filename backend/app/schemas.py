from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class RegisterIn(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=6, max_length=128)
    name: str = Field(min_length=1, max_length=80)


class LoginIn(BaseModel):
    email: str
    password: str


class ProfileIn(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    headline: str | None = Field(default=None, max_length=160)
    avatar_color: str | None = Field(default=None, max_length=20)


class TemplateIn(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    category: str = "一般讨论"
    summary: str = ""
    cover: str = "forest"
    stage: int = 1
    content: dict[str, Any] = {}


class RevisionIn(BaseModel):
    content: dict[str, Any] | None = None
    patch: dict[str, Any] | None = None
    change_note: str = "更新内容"
    title: str | None = None
    category: str | None = None
    summary: str | None = None
    cover: str | None = None


class PublishIn(BaseModel):
    revision_id: str | None = None


class CopyCreateIn(BaseModel):
    title: str | None = None
    base_revision_id: str | None = None


class CopyUpdateIn(BaseModel):
    title: str | None = None
    content: dict[str, Any] | None = None
    patch: dict[str, Any] | None = None


class MeetCreateIn(BaseModel):
    role_id: str | None = None
    variant_key: str = "A"
    title: str | None = None
    allow_recording: bool = False
    source_type: str = "template"
    template_id: str | None = None
    personal_copy_id: str | None = None
    max_turns: int = Field(default=12, ge=4, le=40)
    difficulty: str = "standard"
    pressure: str = "realistic"
    understanding_frequency: str = "standard"


class EventIn(BaseModel):
    type: str = "utterance"
    actor: str | None = None
    content: str = ""
    payload: dict[str, Any] = {}
    client_event_id: str | None = None
    turn_id: str | None = None


class AudioEndIn(BaseModel):
    turn_id: str | None = None
    client_event_id: str | None = None
    transcript: str = ""
    duration_ms: int = 0
    reason: str = "manual"
    named: bool = False


class AIPlaybackIn(BaseModel):
    event_id: str | None = None
    turn_id: str | None = None
    turn_no: int | None = None
    actor: str
    text: str
    played_text: str = ""
    played_ranges: list[dict[str, Any]] = []
    duration_ms: int = 0
    client_event_id: str | None = None


class QuestionAnswerIn(BaseModel):
    status: str
    answer: str | None = None


class SummaryIn(BaseModel):
    goal: str = ""
    consensus: list[str] = []
    disagreements: list[str] = []
    unconfirmed: list[str] = []
    next_steps: list[str] = []
    raw_text: str = ""


class CorrectionIn(BaseModel):
    new_text: str


class BranchIn(BaseModel):
    kind: str = "replay"
    event_id: str | None = None
    role_id: str | None = None
    variant_key: str | None = None
    title: str | None = None


class ExerciseIn(BaseModel):
    exercise_type: str
    source_type: str = "hall"
    source_meeting_id: str | None = None
    source_event_id: str | None = None
    answer: str = ""
    retry_of_id: str | None = None
    context: dict[str, Any] = {}


class CoachingIn(BaseModel):
    text: str
    style: str = "executive"
    context: str = ""


class ConsentIn(BaseModel):
    allow_recording: bool = False
    save_player_voice: bool = False


class RulesIn(BaseModel):
    difficulty: str = "standard"
    pressure: str = "realistic"
    understanding_frequency: str = "standard"
    coaching_guidance: str = "autonomous"
    auto_questions: bool = True
    retention_audio_days: int = 30


class InviteIn(BaseModel):
    email: str = Field(min_length=3, max_length=255)


class CaptureStartIn(BaseModel):
    client_capture_id: str | None = Field(default=None, max_length=100)


class CaptureCancelIn(BaseModel):
    client_capture_id: str | None = None
    reason: str = "cancelled"


class VoiceProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    consent: bool = False


class VoiceBindingIn(BaseModel):
    scope: str = "copy"
    target_id: str | None = None
    role_id: str | None = Field(default=None, max_length=80)
    profile_id: str | None = None


class VoicePlaybackIn(BaseModel):
    event_id: str | None = None
    turn_id: str | None = None
    turn_no: int | None = None
    text: str | None = None


class VoicePlaybackReportIn(BaseModel):
    played_text: str = ""
    played_ranges: list[dict[str, Any]] = []
    duration_ms: int = 0
    interrupted: bool = False
