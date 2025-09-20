from __future__ import annotations

from typing import List, Dict, Any
import json
from pathlib import Path
import os
from .schemas import Turn, PostCallAnalytics


FULL_JSON_INSTRUCTIONS = (
    "Respond ONLY with a single JSON object that matches the provided schema."
)


def _compact_json(data: Any) -> str:
    try:
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    except Exception:
        return json.dumps(data)


def build_schema_instructions() -> str:
    """Generate instructions directly from the Pydantic schema so the prompt stays in sync.

    Any change to PostCallAnalytics will automatically be reflected in the prompt.
    """
    # Allow runtime override via JSON file to extend/adjust the schema
    override_path = os.getenv("SCHEMA_OVERRIDE_PATH")
    if not override_path:
        # Default to repo-local qa_agent/schema_override.json
        override_path = str(Path(__file__).parent / "schema_override.json")

    schema: Dict[str, Any]
    try:
        p = Path(override_path)
        if p.exists():
            with p.open("r", encoding="utf-8") as f:
                schema = json.load(f)
        else:
            schema = PostCallAnalytics.model_json_schema()
    except Exception:
        schema = PostCallAnalytics.model_json_schema()
    schema_json = _compact_json(schema)
    return (
        "Your output MUST strictly validate against this JSON Schema (draft 2020-12):\n"
        f"SCHEMA: {schema_json}\n\n"
        "Rules:\n"
        "- Use snake_case keys exactly as in the schema (no camelCase).\n"
        "- Include ALL required fields from the schema. Use empty arrays for empty lists.\n"
        "- Do NOT add extra fields.\n"
        "- Enum fields must use one of the allowed values and correct casing.\n"
        "- Numeric fields (floats/ints) must be numbers, not strings.\n"
        "- categories must be a list of objects with label (string) and confidence (0..1).\n"
        "- Speakers in sanitized_turns must be one of 'AGENT'|'CUSTOMER'|'SYSTEM'.\n"
        "- sanitized_turns must be a list of objects with keys: idx (int), speaker (AGENT|CUSTOMER|SYSTEM), text (string), timestamp_ms (number|null).\n"
        "- customer_sentiment (if present) must be an object with keys: start ('Negative'|'Neutral'|'Positive'), end ('Negative'|'Neutral'|'Positive'), trend ('up'|'down'|'flat'), delta (number).\n"
        "- red_flags items MUST contain 'category' (not 'type'), 'message', 'severity' fields.\n"
        "- Use EXACT field names from the schema - no variations or synonyms.\n"
        "- next_actions should contain 2-4 specific actionable items based on the call outcome.\n"
        "- citations should reference specific turn indices where important decisions or guidance occurred.\n"
        "- Always include at least one citation for resolution attempts or key agent responses.\n"
        "Return only the JSON object, no markdown."
    )


def transcript_to_bulleted_text(turns: List[Dict[str, Any]]) -> str:
    lines = []
    for i, t in enumerate(turns):
        speaker = t.get("speaker", "SYSTEM")
        prefix = "Agent" if speaker == "AGENT" else ("Customer" if speaker == "CUSTOMER" else "System")
        lines.append(f"{i}. {prefix}: {t.get('text', '')}")
    return "\n".join(lines)


def get_example_json() -> str:
    """Get example JSON - check for custom example, fall back to default"""
    custom_example_path = Path(__file__).parent / "custom_example.json"
    
    if custom_example_path.exists():
        try:
            with custom_example_path.open("r", encoding="utf-8") as f:
                return f.read().strip()
        except Exception:
            pass
    
    # Default example JSON
    default_example = {
        "call_id": "example_call_123",
        "classification": {
            "automation_type": "Automated",
            "resolution_status": "Successful",
            "intent": "Order Status",
            "escalate_reason": None
        },
        "categories": [{"label": "Order Inquiry", "confidence": 0.9}],
        "qa_scores": {
            "understanding": 0.8,
            "resolution": 0.9,
            "policy_adherence": 0.95,
            "escalation_quality": 0.7,
            "empathy": 0.8,
            "guidance_provided": 0.85
        },
        "metrics": {
            "num_turns": 5,
            "customer_talk_ratio": 0.6,
            "interruptions": 0,
            "silence_duration_sec": 2.5,
            "time_to_first_resolution_attempt_turn_idx": 2
        },
        "summary_short": "Customer inquired about order status, agent provided tracking information successfully.",
        "summary_detailed": "Customer called to check the status of their recent order. The agent accessed the order system, provided tracking details, and confirmed delivery timeline. The customer expressed satisfaction with the service.",
        "summary_better": "Order status inquiry resolved quickly with clear tracking information provided.",
        "reason": "Agent had access to order system and provided accurate delivery information.",
        "customer_sentiment": {
            "start": "Neutral",
            "end": "Positive",
            "trend": "up",
            "delta": 0.3
        },
        "next_actions": [
            "Monitor order delivery status", 
            "Send follow-up satisfaction survey in 3 days",
            "Update customer preference for SMS notifications",
            "Review delivery carrier performance"
        ],
        "citations": [
            {"type": "guidance", "turn_indices": [2], "rationale": "Agent provided specific tracking number and delivery date"},
            {"type": "resolution", "turn_indices": [4], "rationale": "Customer confirmed satisfaction with provided information"}
        ],
        "red_flags": [
            {"category": "service_quality", "message": "Agent did not confirm address before giving delivery details", "severity": "low"}
        ],
        "sanitized_turns": [
            {"idx": 0, "speaker": "AGENT", "text": "Hello, thank you for calling. How can I help you today?", "timestamp_ms": None},
            {"idx": 1, "speaker": "CUSTOMER", "text": "I need to check my order status.", "timestamp_ms": None},
            {"idx": 2, "speaker": "AGENT", "text": "I'd be happy to help. Can you provide your order number?", "timestamp_ms": None}
        ],
        "provider_info": {"provider": "anthropic", "model": "claude-3-5-sonnet-20241022"}
    }
    
    return json.dumps(default_example, indent=2)

def build_single_step_prompt(brand: str, turns: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    # Check for custom prompt file
    custom_prompt_path = Path(__file__).parent / "custom_prompt.txt"
    base_prompt = "You are an ecommerce QA analyst. Analyze the call transcript and produce structured analytics."
    
    if custom_prompt_path.exists():
        try:
            with custom_prompt_path.open("r", encoding="utf-8") as f:
                custom_prompt = f.read().strip()
                if custom_prompt:
                    base_prompt = custom_prompt.replace('{brand}', brand)
        except Exception:
            pass  # Fall back to default if custom prompt fails to load
    
    system = base_prompt + "\n" + build_schema_instructions()

    example_json = get_example_json()

    user = (
        f"Brand: {brand}\n\n"
        f"CRITICAL REQUIREMENTS:\n"
        f"• For red_flags: ALWAYS use 'category' field (NEVER 'type')\n"
        f"• Example: {{\"category\": \"service_quality\", \"message\": \"description\", \"severity\": \"low\"}}\n"
        f"• next_actions: Provide 2-4 specific, actionable follow-up items\n"
        f"• citations: Include at least 1-2 citations referencing key turns where agent provided guidance or resolution\n"
        f"• Return ONLY valid JSON - no markdown, no explanations\n\n"
        f"TRANSCRIPT TO ANALYZE:\n{transcript_to_bulleted_text(turns)}\n\n"
        f"Generate analysis JSON now:"
    )

    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]

