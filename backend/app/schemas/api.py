"""
Pydantic schemas for the Backend (Auth, Chat, Video, Summary).
- Blueprint defining data structures
- Validates and transforms data between client and server
"""

from pydantic import BaseModel, EmailStr, AnyHttpUrl, Field, JsonValue
from pydantic import field_validator, model_validator
import uuid
from datetime import datetime
from typing import List, Literal, Optional


# --- Auth Schemas ---


class RegisterRequest(BaseModel):
    email: EmailStr
    username: str
    password: str

    @field_validator("username")
    @classmethod
    def username_alphanumeric(cls, v: str) -> str:
        v = v.strip()
        if not v.replace("_", "").isalnum():
            raise ValueError("Username may only contain letters, numbers, and underscores")
        if len(v) < 3 or len(v) > 50:
            raise ValueError("Username must be between 3 and 50 characters")
        return v

    @field_validator("password")
    @classmethod
    def password_min_length(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class UserResponse(BaseModel):
    id: uuid.UUID
    email: str
    username: str
    role: str
    is_active: bool
    created_at: datetime
    updated_at: Optional[datetime] = None
    model_config = {"from_attributes": True}


# --- Video Schemas ---


class VideoItem(BaseModel):
    id: uuid.UUID
    video_id: Optional[str] = None
    title: str
    course: Optional[str] = None
    file_name: Optional[str] = None
    relative_path: Optional[str] = None
    file_size_mb: Optional[float] = None
    thumbnail_url: Optional[AnyHttpUrl] = None
    video_url: Optional[AnyHttpUrl] = None
    published_at: Optional[datetime] = None


class VideoListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    total_pages: int
    query: str
    videos: List[VideoItem]

    @model_validator(mode="after")  # check consistency across fields
    def check_pagination(self) -> "VideoListResponse":
        expected = (self.total + self.page_size - 1) // self.page_size
        if self.total_pages != expected:
            raise ValueError("total_pages does not match total and page_size")
        return self


# --- Summary Schemas ---


class VideoSummaryRequest(BaseModel):
    video_id: str

    @field_validator("video_id")
    @classmethod
    def video_id_not_empty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Video ID must not be empty.")
        return value


class VideoSummaryResponse(BaseModel):
    video_id: str
    summary: str


# --- Chat Schemas ---


class AnswerFeedbackRequest(BaseModel):
    rating: Literal["up", "down"]
    reason: Optional[str] = Field(default=None, max_length=500)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        stripped = v.strip()
        return stripped or None

    @model_validator(mode="after")
    def clear_reason_for_up(self) -> "AnswerFeedbackRequest":
        if self.rating == "up":
            self.reason = None
        return self


class AnswerFeedbackResponse(BaseModel):
    rating: Literal["up", "down"]
    reason: Optional[str] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class ChatHistoryEntry(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    session_id: str
    role: str
    content: str
    agent_type: Optional[str]
    metadata_json: JsonValue
    created_at: datetime
    feedback: Optional[AnswerFeedbackResponse] = None

    model_config = {"from_attributes": True}


class ChatRequest(BaseModel):
    user_message: str
    conversation_id: Optional[str] = Field(default=None, max_length=100)
    turn_id: Optional[str] = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def turn_requires_conversation(self) -> "ChatRequest":
        if self.turn_id is not None and not (self.conversation_id or "").strip():
            raise ValueError("conversation_id is required when turn_id is provided.")
        return self

    @field_validator("user_message")
    @classmethod
    def message_not_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Message must not be empty")
        if len(v) > 5000:
            raise ValueError("Message is too long (maximum 5000 characters)")
        return v


