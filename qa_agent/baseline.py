from __future__ import annotations

import re
from typing import List, Tuple

from .schemas import (
    PostCallAnalytics,
    Classification,
    Category,
    QAScores,
    ConversationMetrics,
    Citation,
    RedFlag,
    ProviderInfo,
)


def _text(turns: List[Dict[str, Any]]) -> str:
    return "\n".join([t.get("text", "") for t in turns])


def _detect_intent(turns: List[Dict[str, Any]]) -> str:
    text = _text(turns).lower()
    if any(k in text for k in ["order status", "delivered", "fedex", "status of my order"]):
        return "Order Status"
    if "membership" in text or "cancel my" in text:
        return "Membership Question"
    if any(k in text for k in ["size", "sizing", "air force 1"]):
        return "Product Question"
    if "refund" in text or "return" in text:
        if "haven't received" in text or "have not received" in text or "14 days" in text:
            return "Return/Refund Issue"
        return "Return Status"
    return "General Support"


def _has_escalation_phrases(turns: List[Dict[str, Any]]) -> bool:
    text = _text(turns).lower()
    return any(
        p in text
        for p in [
            "connect you with a team member",
            "transfer you",
            "let me transfer you",
            "connect you with our",
            "speak with somebody",
        ]
    )


def _no_human_available(turns: List[Dict[str, Any]]) -> bool:
    text = _text(turns).lower()
    return "higher than normal volume" in text or "available to answer all inquiries by email" in text


def _customer_requested_human(turns: List[Dict[str, Any]]) -> bool:
    for t in turns:
        if t.get('speaker', 'SYSTEM') == "CUSTOMER":
            lt = t.get('text', '').lower()
            if any(k in lt for k in ["speak with somebody", "customer service", "have somebody call me", "human"]):
                return True
    return False


def _helpful_info_provided(turns: List[Dict[str, Any]]) -> bool:
    text = _text(turns).lower()
    return any(
        k in text
        for k in [
            "i've pulled up your order",
            "delivered by",
            "i can send you a text with a link",
            "i've just sent that to you",
            "returns portal",
            "typically run about half a size",
        ]
    )


def _overdue_refund_issue(turns: List[Dict[str, Any]]) -> bool:
    text = _text(turns).lower()
    return ("refund" in text and "14 days" in text) or "haven't received a refund" in text


def _compute_metrics(turns: List[Dict[str, Any]]) -> ConversationMetrics:
    total_chars_customer = sum(len(t.get('text', '')) for t in turns if t.get('speaker', 'SYSTEM') == "CUSTOMER")
    total_chars_all = sum(len(t.get('text', '')) for t in turns)
    customer_talk_ratio = (total_chars_customer / total_chars_all) if total_chars_all else 0.0

    interruptions = 0  # transcript lacks timestamps; keep 0 for baseline
    silence_duration_sec = 0.0
    first_resolution_idx = None
    for t in turns:
        if t.get('speaker', 'SYSTEM') == "AGENT" and any(
            k in t.get('text', '').lower()
            for k in ["i've pulled up your order", "delivered by", "returns portal", "typically run"]
        ):
            first_resolution_idx = t.get('idx', 0)
            break

    return ConversationMetrics(
        num_turns=len(turns),
        customer_talk_ratio=round(customer_talk_ratio, 3),
        interruptions=interruptions,
        silence_duration_sec=silence_duration_sec,
        time_to_first_resolution_attempt_turn_idx=first_resolution_idx,
    )


def _categories(turns: List[Dict[str, Any]], intent: str, automation_type: str, resolution_status: str) -> List[Category]:
    cats: List[Category] = []
    add = cats.append
    add(Category(label="Greeting", confidence=0.99))
    if intent:
        add(Category(label=intent, confidence=0.95))
    if _has_escalation_phrases(turns):
        add(Category(label="Escalation", confidence=0.9))
    if _no_human_available(turns):
        add(Category(label="No Human Available", confidence=0.9))
    if any("link" in t.get('text', '').lower() for t in turns):
        add(Category(label="Proactive Guidance", confidence=0.85))
    if resolution_status == "Successful":
        add(Category(label="Resolved", confidence=0.9))
    elif resolution_status == "Partially Successful":
        add(Category(label="Partially Resolved", confidence=0.9))
    else:
        add(Category(label="Unresolved", confidence=0.9))
    return cats


def _qa_scores(automation_type: str, resolution_status: str) -> QAScores:
    base = {
        "understanding": 0.75,
        "policy_adherence": 0.9,
        "empathy": 0.8,
        "guidance_provided": 0.75,
        "escalation_quality": 0.7,
        "resolution": 0.7,
    }
    if resolution_status == "Successful":
        base["resolution"] = 0.95
        base["guidance_provided"] = 0.9
    elif resolution_status == "Unsuccessful":
        base["resolution"] = 0.2
        base["guidance_provided"] = 0.4
        base["escalation_quality"] = 0.4
    if automation_type == "Escalated":
        base["escalation_quality"] = max(base["escalation_quality"], 0.6)
    return QAScores(**{k: round(v, 3) for k, v in base.items()})


def _summaries(intent: str, automation_type: str, resolution_status: str, turns: List[Dict[str, Any]]) -> Tuple[str, str, List[str]]:
    short = f"{intent}: {automation_type}, {resolution_status}."
    detailed = (
        f"Customer contacted about {intent.lower()}. Agent provided guidance. "
        f"Outcome: {automation_type.lower()} and {resolution_status.lower()}."
    )
    next_actions = []
    if automation_type == "Escalated":
        next_actions.append("Ensure human follow-up if not connected")
    if resolution_status != "Successful":
        next_actions.append("Send follow-up email with next steps/links")
    return short, detailed, next_actions


def analyze_baseline(call_id: str, transcript_text: str) -> PostCallAnalytics:
    intent = _detect_intent(transcript_text)

    escalate_present = _has_escalation_phrases(transcript_text)
    human_unavailable = _no_human_available(transcript_text)
    customer_asked_human = _customer_requested_human(transcript_text)
    helpful = _helpful_info_provided(transcript_text)
    overdue_refund = _overdue_refund_issue(transcript_text)

    requires_human = intent in {"Product Question", "Membership Question"} or overdue_refund

    # Treat any explicit escalation attempt or "no human available" system message as escalated
    if human_unavailable or escalate_present:
        automation_type = "Escalated"
    else:
        automation_type = "Automated"

    # Resolution determination
    if automation_type == "Automated":
        if helpful and not customer_asked_human:
            resolution_status = "Successful"
        elif helpful:
            resolution_status = "Partially Successful"
        else:
            resolution_status = "Unsuccessful"
    else:  # Escalated
        if human_unavailable:
            resolution_status = "Partially Successful" if helpful else "Unsuccessful"
        else:
            resolution_status = "Partially Successful" if helpful else "Unsuccessful"

    # Escalation reason prioritizes "No Human Available" when present
    escalate_reason = None
    if automation_type == "Escalated":
        if human_unavailable:
            escalate_reason = "No Human Available"
        elif customer_asked_human:
            escalate_reason = "Customer requested human"
        elif requires_human:
            escalate_reason = "Policy requires specialist"
        else:
            escalate_reason = "Agent-offered escalation"

    metrics = _compute_metrics(turns)
    categories = _categories(turns, intent, automation_type, resolution_status)
    qa_scores = _qa_scores(automation_type, resolution_status)
    summary_short, summary_detailed, next_actions = _summaries(
        intent, automation_type, resolution_status, turns
    )

    # Derive concise reason and a better human-friendly summary
    if automation_type == "Escalated":
        if escalate_reason:
            reason = f"Escalated: {escalate_reason}"
        else:
            reason = "Escalated for human assistance"
    else:
        if resolution_status == "Successful":
            reason = "Issue resolved by virtual agent"
        elif resolution_status == "Partially Successful":
            reason = "Guidance provided but not fully resolved"
        else:
            reason = "No helpful resolution provided"

    summary_better = (
        f"{intent} — {automation_type}/{resolution_status}. "
        + (f"Reason: {escalate_reason}. " if escalate_reason else "")
        + ("Shared helpful steps. " if helpful else "")
    ).strip()

    citations = []
    for t in turns:
        lt = t.get('text', '').lower()
        if any(k in lt for k in ["transfer you", "connect you", "team member"]):
            citations.append(Citation(type="escalation", turn_indices=[t.get('idx', 0)], rationale=t.get('text', '')))
        if any(k in lt for k in ["i've pulled up your order", "returns portal", "delivered by"]):
            citations.append(Citation(type="guidance", turn_indices=[t.get('idx', 0)], rationale=t.get('text', '')))

    red_flags: List[RedFlag] = []

    provider_info = ProviderInfo(provider="baseline", model="heuristic-v1")

    return PostCallAnalytics(
        call_id=call_id,
        classification=Classification(
            automation_type=automation_type,
            resolution_status=resolution_status,
            intent=intent,
            escalate_reason=escalate_reason,
        ),
        categories=categories,
        qa_scores=qa_scores,
        metrics=metrics,
        summary_short=summary_short,
        summary_better=summary_better,
        reason=reason,
        summary_detailed=summary_detailed,
        next_actions=next_actions,
        citations=citations,
        red_flags=red_flags,
        sanitized_turns=turns,
        provider_info=provider_info,
    )


