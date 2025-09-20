from __future__ import annotations

from typing import List, Optional, Literal, Dict, Any
from pydantic import BaseModel, Field


class Turn(BaseModel):
    idx: int
    speaker: str
    text: str
    timestamp_ms: Optional[int] = None


class CallInput(BaseModel):
    call_id: str
    turns: List[Dict[str, Any]]
    transcript_text: str
    metadata: Dict[str, Any] = Field(default_factory=dict)
    brand: Optional[str] = Field(default=None, description="Brand label, e.g., 'Nike'")
    ground_truth: Optional[Dict[str, Any]] = None


AutomationType = Literal["Automated", "Escalated"]
ResolutionStatus = Literal["Successful", "Partially Successful", "Unsuccessful"]


class Category(BaseModel):
    label: str
    confidence: float = 1.0


class Classification(BaseModel):
    automation_type: AutomationType
    resolution_status: ResolutionStatus
    intent: str
    escalate_reason: Optional[str] = None


class QAScores(BaseModel):
    understanding: float
    resolution: float
    policy_adherence: float
    escalation_quality: float
    empathy: float
    guidance_provided: float


class ConversationMetrics(BaseModel):
    num_turns: int
    customer_talk_ratio: float
    interruptions: int
    silence_duration_sec: float
    time_to_first_resolution_attempt_turn_idx: Optional[int] = None


class Citation(BaseModel):
    type: str
    turn_indices: List[int]
    rationale: str


class RedFlag(BaseModel):
    category: str
    message: str
    severity: Literal["low", "medium", "high"]


class ProviderInfo(BaseModel):
    provider: str
    model: str
    runtime_ms: Optional[int] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    cost_usd: Optional[float] = None


class CustomerSentiment(BaseModel):
    start: Literal["Negative", "Neutral", "Positive"]
    end: Literal["Negative", "Neutral", "Positive"]
    trend: Literal["up", "down", "flat"]
    delta: float


class PostCallAnalytics(BaseModel):
    call_id: str
    brand: Optional[str] = Field(default=None, description="Brand label, e.g., 'Nike'")
    classification: Classification
    categories: List[Category]
    qa_scores: QAScores
    metrics: ConversationMetrics
    summary_short: str
    # A concise human-friendly summary that improves upon summary_short (optional)
    summary_better: Optional[str] = None
    # A short reason explaining the outcome/classification (optional)
    reason: Optional[str] = None
    summary_detailed: str
    # Optional customer sentiment snapshot across the call
    customer_sentiment: Optional[CustomerSentiment] = None
    next_actions: List[str]
    citations: List[Citation]
    red_flags: List[RedFlag]
    sanitized_turns: List[Turn]
    provider_info: ProviderInfo


def default_empty_qa_scores() -> QAScores:
    return QAScores(
        understanding=0.5,
        resolution=0.5,
        policy_adherence=0.5,
        escalation_quality=0.5,
        empathy=0.5,
        guidance_provided=0.5,
    )


