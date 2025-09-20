from __future__ import annotations

import json
import orjson
import os
import logging
import time
from datetime import datetime
from typing import Dict, Any, List, Optional
from pathlib import Path

from .schemas import PostCallAnalytics, CallInput, Turn, ProviderInfo, default_empty_qa_scores
from .baseline import analyze_baseline
from .prompts import build_single_step_prompt
from .llm_client import LLMClient
import re

# Setup persistent logging for LLM responses
LOG_DIR = Path(__file__).parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

llm_logger = logging.getLogger('llm_responses')
llm_logger.setLevel(logging.INFO)

# Create file handler
log_file = LOG_DIR / "llm_responses.log"
file_handler = logging.FileHandler(log_file)
file_handler.setLevel(logging.INFO)

# Create formatter
formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
file_handler.setFormatter(formatter)

# Add handler to logger (only if not already added)
if not llm_logger.handlers:
    llm_logger.addHandler(file_handler)


def parse_turns(raw_turns: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    # Ensure each turn has an idx field
    turns = []
    for idx, t in enumerate(raw_turns):
        turn = dict(t)  # copy
        if "idx" not in turn:
            turn["idx"] = idx
        turns.append(turn)
    return turns


def extract_useful_info_from_text(text: str, call_id: str) -> Dict[str, Any]:
    """Extract useful information like summaries from malformed LLM responses."""
    obj = {"call_id": call_id, "parsing_errors": []}

    # Try to extract summary_short
    summary_short_patterns = [
        r'"summary_short"\s*:\s*"([^"]+)"',
        r'summary_short\s*:\s*"([^"]+)"',
        r'Summary\s*:\s*([^\n]+)',
        r'summary\s*:\s*([^\n]+)',
    ]

    for pattern in summary_short_patterns:
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        if match:
            summary = match.group(1).strip()
            if summary:
                obj["summary_short"] = summary
                break

    # Try to extract summary_detailed
    summary_detailed_patterns = [
        r'"summary_detailed"\s*:\s*"([^"]+)"',
        r'summary_detailed\s*:\s*"([^"]+)"',
        r'Detailed Summary\s*:\s*([^\n]+)',
        r'detailed_summary\s*:\s*([^\n]+)',
    ]

    for pattern in summary_detailed_patterns:
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE | re.DOTALL)
        if match:
            summary = match.group(1).strip()
            if summary:
                obj["summary_detailed"] = summary
                break

    # Try to extract intent
    intent_patterns = [
        r'"intent"\s*:\s*"([^"]+)"',
        r'intent\s*:\s*"([^"]+)"',
        r'Intent\s*:\s*([^\n]+)',
    ]

    for pattern in intent_patterns:
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        if match:
            intent = match.group(1).strip()
            if intent:
                obj.setdefault("classification", {})["intent"] = intent
                break

    # Try to extract automation_type
    automation_patterns = [
        r'"automation_type"\s*:\s*"([^"]+)"',
        r'automation_type\s*:\s*"([^"]+)"',
        r'Automation\s*:\s*(Automated|Escalated)',
    ]

    for pattern in automation_patterns:
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        if match:
            automation = match.group(1).strip()
            if automation:
                obj.setdefault("classification", {})["automation_type"] = automation
                break

    # Try to extract resolution_status
    resolution_patterns = [
        r'"resolution_status"\s*:\s*"([^"]+)"',
        r'resolution_status\s*:\s*"([^"]+)"',
        r'Resolution\s*:\s*(Successful|Partially Successful|Unsuccessful)',
    ]

    for pattern in resolution_patterns:
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        if match:
            resolution = match.group(1).strip()
            if resolution:
                obj.setdefault("classification", {})["resolution_status"] = resolution
                break

    # If we found any useful information, mark it as partially parsed
    if len(obj) > 2:  # More than just call_id and parsing_errors
        obj["parsing_status"] = "partial_success"
    else:
        obj["parsing_status"] = "failed"
        obj["parsing_errors"].append("No useful information could be extracted from response")

    return obj


def log_llm_response(call_id: str, provider: str, model: str, raw_response: str,
                     parsed_obj: Optional[Dict[str, Any]] = None, validation_errors: Optional[List[str]] = None):
    """Log LLM response to persistent storage with validation info."""
    log_entry = {
        "timestamp": datetime.now().isoformat(),
        "call_id": call_id,
        "provider": provider,
        "model": model,
        "raw_response_length": len(raw_response),
        "raw_response_preview": raw_response[:500] + "..." if len(raw_response) > 500 else raw_response,
        "parsed_successfully": parsed_obj is not None,
        "validation_errors": validation_errors or [],
        "parsed_keys": list(parsed_obj.keys()) if parsed_obj else [],
    }

    # Log to file
    llm_logger.info(json.dumps(log_entry))

    # Also log raw response to separate file for debugging
    raw_log_file = LOG_DIR / f"raw_responses_{call_id}.json"
    with open(raw_log_file, 'w') as f:
        json.dump({
            "call_id": call_id,
            "provider": provider,
            "model": model,
            "timestamp": datetime.now().isoformat(),
            "raw_response": raw_response,
            "parsed_object": parsed_obj,
            "validation_errors": validation_errors
        }, f, indent=2)


def validate_and_force_schema(obj: Dict[str, Any], call_id: str, brand: str,
                             provider: str, model: str, runtime_ms: Optional[int],
                             call_input: CallInput) -> PostCallAnalytics:
    """Strict schema validation with fallback to force correct responses."""

    validation_errors = []
    print(f"[SCHEMA_VALIDATION] Starting validation for {call_id}, obj keys: {list(obj.keys())}")

    # First attempt: Direct Pydantic validation
    try:
        result = PostCallAnalytics(**obj)
        print(f"[SCHEMA_VALIDATION] Direct validation SUCCESS for {call_id}")
        log_llm_response(call_id, provider, model, json.dumps(obj), obj, [])
        return result
    except Exception as e:
        validation_errors.append(f"Direct validation failed: {str(e)}")
        print(f"[SCHEMA_VALIDATION] Direct validation failed for {call_id}: {str(e)}")
        print(f"[SCHEMA_VALIDATION] Object keys: {list(obj.keys())}")
        if 'red_flags' in obj:
            print(f"[SCHEMA_VALIDATION] Raw red flags: {obj['red_flags']}")
        import traceback
        print("[SCHEMA_VALIDATION] Full traceback:")
        traceback.print_exc()

    # Second attempt: Apply all the existing normalization logic
    print(f"[SCHEMA_VALIDATION] Applying normalization for {call_id}")
    normalized_obj = apply_normalization_fallbacks(obj, call_input, brand, provider, model, runtime_ms)
    print(f"[SCHEMA_VALIDATION] Normalization complete, normalized keys: {list(normalized_obj.keys())}")

    # Third attempt: Pydantic validation on normalized object
    try:
        result = PostCallAnalytics(**normalized_obj)
        print(f"[SCHEMA_VALIDATION] Normalized validation SUCCESS for {call_id}")
        log_llm_response(call_id, provider, model, json.dumps(obj), normalized_obj, validation_errors)
        return result
    except Exception as e:
        validation_errors.append(f"Normalized validation failed: {str(e)}")
        print(f"[SCHEMA_VALIDATION] Normalized validation failed for {call_id}: {str(e)}")

    # If we extracted some useful information (like summaries), try to build a valid object
    if obj.get("parsing_status") == "partial_success":
        print(f"[SCHEMA_VALIDATION] Partial parsing success for {call_id} - extracted useful info")
        try:
            # Fill in missing required fields with defaults
            complete_obj = build_complete_object_from_partial(obj, call_input, brand, provider, model, runtime_ms)
            result = PostCallAnalytics(**complete_obj)
            log_llm_response(call_id, provider, model, json.dumps(obj), complete_obj, validation_errors)
            return result
        except Exception as e:
            validation_errors.append(f"Failed to build complete object from partial data: {str(e)}")

    # If all validation attempts fail, raise an exception
    error_msg = f"Failed to parse LLM response into valid schema after all attempts. Validation errors: {'; '.join(validation_errors)}"
    print(f"[SCHEMA_VALIDATION] {error_msg}")

    # Log the failed attempt
    log_llm_response(call_id, provider, model, json.dumps(obj), None, validation_errors)

    raise ValueError(error_msg)


def apply_normalization_fallbacks(obj: Dict[str, Any], call_input: CallInput, brand: str,
                                 provider: str, model: str, runtime_ms: Optional[int]) -> Dict[str, Any]:
    """Apply all existing normalization logic as fallback."""
    normalized = obj.copy()

    # Apply all the existing normalization logic here...

    # Top-level renames (camelCase -> snake_case)
    def _pop_rename(d: Dict[str, Any], old: str, new: str):
        if isinstance(d, dict) and old in d and new not in d:
            d[new] = d.pop(old)

    _pop_rename(normalized, "summaryShort", "summary_short")
    _pop_rename(normalized, "summaryDetailed", "summary_detailed")
    _pop_rename(normalized, "summaryBetter", "summary_better")
    _pop_rename(normalized, "nextActions", "next_actions")
    _pop_rename(normalized, "redFlags", "red_flags")
    _pop_rename(normalized, "sanitizedTurns", "sanitized_turns")
    _pop_rename(normalized, "providerInfo", "provider_info")
    _pop_rename(normalized, "qaScores", "qa_scores")
    _pop_rename(normalized, "callId", "call_id")
    _pop_rename(normalized, "customerSentiment", "customer_sentiment")

    # Nested renames
    if isinstance(normalized.get("classification"), dict):
        _pop_rename(normalized["classification"], "automationType", "automation_type")
        _pop_rename(normalized["classification"], "resolutionStatus", "resolution_status")
        _pop_rename(normalized["classification"], "escalateReason", "escalate_reason")

    if isinstance(normalized.get("metrics"), dict):
        _pop_rename(normalized["metrics"], "customerTalkRatio", "customer_talk_ratio")
        _pop_rename(normalized["metrics"], "silenceDurationSec", "silence_duration_sec")
        _pop_rename(normalized["metrics"], "timeToFirstResolutionAttemptTurnIdx", "time_to_first_resolution_attempt_turn_idx")

    if isinstance(normalized.get("provider_info"), dict):
        _pop_rename(normalized["provider_info"], "inputTokens", "input_tokens")
        _pop_rename(normalized["provider_info"], "outputTokens", "output_tokens")
        _pop_rename(normalized["provider_info"], "costUsd", "cost_usd")

    if isinstance(normalized.get("qa_scores"), dict):
        _pop_rename(normalized["qa_scores"], "policy", "policy_adherence")
        _pop_rename(normalized["qa_scores"], "escalation", "escalation_quality")
        _pop_rename(normalized["qa_scores"], "guidance", "guidance_provided")

    # Normalize classification enum values to schema literals
    def _norm_automation_type(x: Any) -> str:
        if isinstance(x, str):
            lx = x.strip().lower()
            if lx in {"automated", "auto"}:
                return "Automated"
            if lx in {"escalated", "manual"}:
                return "Escalated"
        return "Escalated"

    def _norm_resolution_status(x: Any) -> str:
        if isinstance(x, str):
            lx = x.strip().lower()
            if lx in {"successful", "success", "resolved", "complete", "completed"}:
                return "Successful"
            if lx in {"partially successful", "partial", "partial success", "partially", "partial_success"}:
                return "Partially Successful"
            if lx in {"unsuccessful", "failed", "fail", "unresolved"}:
                return "Unsuccessful"
        return "Unsuccessful"

    if isinstance(normalized.get("classification"), dict):
        ct = normalized["classification"].get("automation_type")
        rs = normalized["classification"].get("resolution_status")
        normalized["classification"]["automation_type"] = _norm_automation_type(ct)
        normalized["classification"]["resolution_status"] = _norm_resolution_status(rs)
    elif normalized.get("classification") is not None:
        # If classification is not a dict, replace with defaults; will be set again below via setdefault
        normalized["classification"] = {
            "automation_type": "Escalated",
            "resolution_status": "Unsuccessful",
            "intent": "Unknown",
            "escalate_reason": None,
        }

    # Normalize categories to list[{label, confidence}]
    cats = normalized.get("categories")
    if isinstance(cats, dict):
        new_list: List[Dict[str, Any]] = []
        for k, v in cats.items():
            try:
                conf = float(v)
            except Exception:
                conf = 1.0
            new_list.append({"label": str(k), "confidence": max(0.0, min(1.0, conf))})
        normalized["categories"] = new_list
    elif isinstance(cats, list):
        new_list = []
        for item in cats:
            if isinstance(item, str):
                new_list.append({"label": item, "confidence": 1.0})
            elif isinstance(item, dict):
                label = item.get("label") or item.get("name") or item.get("category") or item.get("type")
                conf = item.get("confidence") or item.get("score") or item.get("probability") or item.get("prob")
                try:
                    conf_f = float(conf) if conf is not None else 1.0
                except Exception:
                    conf_f = 1.0
                new_list.append({"label": str(label) if label is not None else "unknown", "confidence": max(0.0, min(1.0, conf_f))})
            else:
                new_list.append({"label": str(item), "confidence": 1.0})
        normalized["categories"] = new_list

    # Ensure qa_scores are numeric floats within [0,1]
    if isinstance(normalized.get("qa_scores"), dict):
        for key in ["understanding", "resolution", "policy_adherence", "escalation_quality", "empathy", "guidance_provided"]:
            try:
                val = float(normalized["qa_scores"].get(key, 0.5))
            except Exception:
                val = 0.5
            normalized["qa_scores"][key] = max(0.0, min(1.0, val))
    elif normalized.get("qa_scores") is not None:
        normalized["qa_scores"] = {
            "understanding": 0.5,
            "resolution": 0.5,
            "policy_adherence": 0.5,
            "escalation_quality": 0.5,
            "empathy": 0.5,
            "guidance_provided": 0.5,
        }

    # Ensure metrics fields types
    if isinstance(normalized.get("metrics"), dict):
        for key in ["num_turns", "interruptions", "time_to_first_resolution_attempt_turn_idx"]:
            if key in normalized["metrics"] and normalized["metrics"][key] is not None:
                try:
                    normalized["metrics"][key] = int(normalized["metrics"][key])
                except Exception:
                    normalized["metrics"][key] = 0
        for key in ["customer_talk_ratio", "silence_duration_sec"]:
            if key in normalized["metrics"] and normalized["metrics"][key] is not None:
                try:
                    normalized["metrics"][key] = float(normalized["metrics"][key])
                except Exception:
                    normalized["metrics"][key] = 0.0
    elif normalized.get("metrics") is not None:
        normalized["metrics"] = {
            "num_turns": len(call_input.turns),
            "customer_talk_ratio": 0.5,
            "interruptions": 0,
            "silence_duration_sec": 0.0,
            "time_to_first_resolution_attempt_turn_idx": None,
        }

    # Harden other fields' types
    if not isinstance(normalized.get("summary_short"), str) or not normalized.get("summary_short"):
        normalized["summary_short"] = "Analysis completed"
    if not isinstance(normalized.get("summary_detailed"), str) or not normalized.get("summary_detailed"):
        normalized["summary_detailed"] = "Analysis completed via LLM"
    # next_actions as list[str]
    na = normalized.get("next_actions")
    if isinstance(na, str):
        normalized["next_actions"] = [na]
    elif not isinstance(na, list):
        normalized["next_actions"] = []
    else:
        normalized["next_actions"] = [str(x) for x in na]
    # citations and red_flags must be lists; if not, reset to [] (they'll be normalized later if list)
    if not isinstance(normalized.get("citations"), list):
        normalized["citations"] = []
    if not isinstance(normalized.get("red_flags"), list):
        normalized["red_flags"] = []
    # provider_info must be dict
    if not isinstance(normalized.get("provider_info"), dict):
        normalized["provider_info"] = {}
    # sanitized_turns must be list to attempt coercion later
    if normalized.get("sanitized_turns") is None:
        normalized["sanitized_turns"] = call_input.turns
    # brand must be string if present
    if not isinstance(normalized.get("brand"), str):
        normalized["brand"] = brand

    # Add default values for any missing required fields (fallback safety)
    normalized.setdefault("classification", {
        "automation_type": "Escalated",
        "resolution_status": "Unsuccessful",
        "intent": "Unknown",
        "escalate_reason": None
    })
    normalized.setdefault("categories", [])
    normalized.setdefault("qa_scores", {
        "understanding": 0.5,
        "resolution": 0.5,
        "policy_adherence": 0.5,
        "escalation_quality": 0.5,
        "empathy": 0.5,
        "guidance_provided": 0.5
    })
    normalized.setdefault("metrics", {
        "num_turns": len(call_input.turns),
        "customer_talk_ratio": 0.5,
        "interruptions": 0,
        "silence_duration_sec": 0.0,
        "time_to_first_resolution_attempt_turn_idx": None
    })
    normalized.setdefault("summary_short", "Analysis completed")
    normalized.setdefault("summary_detailed", "Analysis completed via LLM")
    normalized.setdefault("next_actions", [])
    normalized.setdefault("citations", [])
    normalized.setdefault("red_flags", [])
    normalized.setdefault("sanitized_turns", call_input.turns)

    # Attach provider info if not present
    normalized.setdefault("provider_info", {})
    normalized["provider_info"].update(
        {
            "provider": provider,
            "model": model,
            "runtime_ms": runtime_ms,
        }
    )
    normalized.setdefault("call_id", call_input.call_id)
    # Attach brand to result for downstream storage
    normalized.setdefault("brand", brand)

    # Coerce sanitized_turns to Turn[] if provider returns strings or partial objects
    raw_st = normalized.get("sanitized_turns")
    if isinstance(raw_st, list):
        coerced: List[Dict[str, Any]] = []
        for i, it in enumerate(raw_st):
            if isinstance(it, dict) and "text" in it:
                coerced.append({
                    "idx": it.get("idx", i),
                    "speaker": it.get("speaker", it.get("role", "SYSTEM")),
                    "text": it.get("text", str(it)),
                    "timestamp_ms": it.get("timestamp_ms")
                })
            elif isinstance(it, str):
                # attempt to split "Speaker: text"
                if ":" in it:
                    sp, tx = it.split(":", 1)
                    coerced.append({"idx": i, "speaker": sp.strip().upper(), "text": tx.strip()})
                else:
                    coerced.append({"idx": i, "speaker": "SYSTEM", "text": it})
            else:
                coerced.append({"idx": i, "speaker": "SYSTEM", "text": str(it)})
        normalized["sanitized_turns"] = coerced

    # Normalize sanitized_turns.speaker to schema literals
    def _normalize_speaker(val: Any) -> str:
        if not isinstance(val, str):
            return "SYSTEM"
        v = val.strip().upper()
        if v in {"AGENT", "CUSTOMER", "SYSTEM"}:
            return v
        # Common variants
        if v in {"ASSISTANT", "AI", "BOT"}:
            return "AGENT"
        if v in {"USER", "CALLER"}:
            return "CUSTOMER"
        return "SYSTEM"

    if isinstance(normalized.get("sanitized_turns"), list):
        for it in normalized["sanitized_turns"]:
            if isinstance(it, dict):
                it["speaker"] = _normalize_speaker(it.get("speaker"))

    # Normalize customer_sentiment to required schema shape if present
    def _normalize_customer_sentiment(cs: Any) -> Optional[Dict[str, Any]]:
        if cs is None:
            return None
        # Accept dict-like shapes, or simple strings like 'up'/'down' and numeric delta
        if isinstance(cs, dict):
            start = cs.get("start")
            end = cs.get("end")
            trend = cs.get("trend")
            delta = cs.get("delta")
            # Normalize casing for start/end
            def _norm_sentiment_label(x: Any) -> Optional[str]:
                if not isinstance(x, str):
                    return None
                lx = x.strip().lower()
                if lx in {"negative", "neg"}:
                    return "Negative"
                if lx in {"neutral"}:
                    return "Neutral"
                if lx in {"positive", "pos"}:
                    return "Positive"
                return None

            start_n = _norm_sentiment_label(start)
            end_n = _norm_sentiment_label(end)

            # trend normalization
            t_n = None
            if isinstance(trend, str):
                tt = trend.strip().lower()
                if tt in {"up", "increase", "positive"}:
                    t_n = "up"
                elif tt in {"down", "decrease", "negative"}:
                    t_n = "down"
                elif tt in {"flat", "no change", "neutral"}:
                    t_n = "flat"

            # delta to float
            try:
                d_n = float(delta) if delta is not None else 0.0
            except Exception:
                d_n = 0.0

            # If start/end missing, try to infer from trend and delta
            if start_n is None and end_n is None and t_n is not None:
                if t_n == "up":
                    start_n = "Neutral"
                    end_n = "Positive"
                elif t_n == "down":
                    start_n = "Neutral"
                    end_n = "Negative"
                else:
                    start_n = "Neutral"
                    end_n = "Neutral"

            # Ensure defaults
            start_n = start_n or "Neutral"
            end_n = end_n or "Neutral"
            t_n = t_n or "flat"

            return {"start": start_n, "end": end_n, "trend": t_n, "delta": d_n}

        # If customer_sentiment is a string like 'up' or 'Positive', map to minimal shape
        if isinstance(cs, str):
            tt = cs.strip().lower()
            if tt in {"up", "positive", "increase"}:
                return {"start": "Neutral", "end": "Positive", "trend": "up", "delta": 0.2}
            if tt in {"down", "negative", "decrease"}:
                return {"start": "Neutral", "end": "Negative", "trend": "down", "delta": -0.2}
            if tt in {"flat", "neutral", "no change"}:
                return {"start": "Neutral", "end": "Neutral", "trend": "flat", "delta": 0.0}

        # Unknown shape -> ignore
        return None

    if "customer_sentiment" in normalized:
        try:
            cs_norm = _normalize_customer_sentiment(normalized.get("customer_sentiment"))
            if cs_norm is None:
                # remove invalid sentiment to let schema defaults handle absence
                normalized.pop("customer_sentiment", None)
            else:
                normalized["customer_sentiment"] = cs_norm
        except Exception:
            normalized.pop("customer_sentiment", None)

    return normalized


def build_complete_object_from_partial(obj: Dict[str, Any], call_input: CallInput, brand: str,
                                      provider: str, model: str, runtime_ms: Optional[int]) -> Dict[str, Any]:
    """Build a complete PostCallAnalytics object from partial data by applying normalization fallbacks."""
    return apply_normalization_fallbacks(obj, call_input, brand, provider, model, runtime_ms)


def analyze_call(call: Dict[str, Any], model: str = "openai", provider_model: Optional[str] = None) -> PostCallAnalytics:
    call_input = CallInput(**call)
    if model == "baseline":
        return analyze_baseline(call_input.call_id, call_input.transcript_text)

    # LLM path
    # Prefer explicit brand field, fallback to metadata.brand, default 'Unknown'
    brand = getattr(call_input, "brand", None) or call_input.metadata.get("brand", "Unknown")
    messages = build_single_step_prompt(brand=brand, turns=call_input.turns)
    client = LLMClient(provider=model, model=provider_model)
    resp = client.chat(messages, temperature=0.2)
    text = (resp["text"] or "").strip()

    # Save raw LLM response to JSON file
    try:
        llm_response_data = {
            "timestamp": int(time.time() * 1000),
            "call_id": call_input.call_id,
            "provider": resp.get("provider", model),
            "model": resp.get("model", provider_model or model),
            "brand": brand,
            "raw_response": text,
            "response_length": len(text)
        }

        filename = f"llm_response_{call_input.call_id}.json"
        with open(filename, "w") as f:
            json.dump(llm_response_data, f, indent=2)
        print(f"[LLM_SAVE] Raw LLM response saved to {filename}")
    except Exception as save_error:
        print(f"[LLM_SAVE] Failed to save LLM response: {save_error}")

    # Log raw LLM response
    try:
        print("[LLM_DEBUG] " + orjson.dumps({
            "event": "llm_raw",
            "provider": resp.get("provider", model),
            "model": resp.get("model", provider_model or model),
            "call_id": call_input.call_id,
            "brand": brand,
            "text_length": len(text),
            "text_preview": text[:200] + "..." if len(text) > 200 else text,
        }).decode())
    except Exception:
        pass

    # Strip common markdown fences if present
    if text.startswith("```"):
        # Remove leading ```[json]? and trailing ```
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```\s*$", "", text)

    # Attempt to parse JSON
    try:
        obj = json.loads(text)
        print(f"[LLM_DEBUG] JSON parsing successful, keys: {list(obj.keys())}")
        if 'summary_short' in obj:
            print(f"[LLM_DEBUG] Found summary_short: {obj['summary_short'][:100]}...")
    except Exception as e:
        print(f"[LLM_DEBUG] JSON parsing failed: {str(e)}")
        print(f"[LLM_DEBUG] Raw LLM text preview: {text[:500]}...")
        # Try to extract JSON substring
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            candidate = text[start : end + 1]
            print(f"[LLM_DEBUG] Trying JSON substring: {candidate[:200]}...")
            try:
                obj = json.loads(candidate)
                print(f"[LLM_DEBUG] JSON substring parsing successful, keys: {list(obj.keys())}")
            except Exception as e2:
                print(f"[LLM_DEBUG] JSON substring parsing failed: {str(e2)}")
                # Attempt to remove trailing commas before } or ]
                candidate = re.sub(r",\s*(?=[}\]])", "", candidate)
                try:
                    obj = json.loads(candidate)
                    print(f"[LLM_DEBUG] JSON with comma fixes successful, keys: {list(obj.keys())}")
                except Exception as e3:
                    print(f"[LLM_DEBUG] All JSON parsing failed, extracting from text: {str(e3)}")
                    # Try to extract useful information from malformed response
                    obj = extract_useful_info_from_text(text, call_input.call_id)
        else:
            print("[LLM_DEBUG] No JSON braces found, extracting from text")
            # If no JSON found, try to extract useful information from raw text
            obj = extract_useful_info_from_text(text, call_input.call_id)

    # Normalize common key variants and shapes (provider-specific quirks)
    def _pop_rename(d: Dict[str, Any], old: str, new: str):
        if isinstance(d, dict) and old in d and new not in d:
            d[new] = d.pop(old)

    # Top-level renames (camelCase -> snake_case)
    _pop_rename(obj, "summaryShort", "summary_short")
    _pop_rename(obj, "summaryDetailed", "summary_detailed")
    _pop_rename(obj, "summaryBetter", "summary_better")
    _pop_rename(obj, "nextActions", "next_actions")
    _pop_rename(obj, "redFlags", "red_flags")
    _pop_rename(obj, "sanitizedTurns", "sanitized_turns")
    _pop_rename(obj, "providerInfo", "provider_info")
    _pop_rename(obj, "qaScores", "qa_scores")
    _pop_rename(obj, "callId", "call_id")
    _pop_rename(obj, "customerSentiment", "customer_sentiment")

    # Nested renames
    if isinstance(obj.get("classification"), dict):
        _pop_rename(obj["classification"], "automationType", "automation_type")
        _pop_rename(obj["classification"], "resolutionStatus", "resolution_status")
        _pop_rename(obj["classification"], "escalateReason", "escalate_reason")

    if isinstance(obj.get("metrics"), dict):
        _pop_rename(obj["metrics"], "customerTalkRatio", "customer_talk_ratio")
        _pop_rename(obj["metrics"], "silenceDurationSec", "silence_duration_sec")
        _pop_rename(obj["metrics"], "timeToFirstResolutionAttemptTurnIdx", "time_to_first_resolution_attempt_turn_idx")

    if isinstance(obj.get("provider_info"), dict):
        _pop_rename(obj["provider_info"], "inputTokens", "input_tokens")
        _pop_rename(obj["provider_info"], "outputTokens", "output_tokens")
        _pop_rename(obj["provider_info"], "costUsd", "cost_usd")

    if isinstance(obj.get("qa_scores"), dict):
        _pop_rename(obj["qa_scores"], "policy", "policy_adherence")
        _pop_rename(obj["qa_scores"], "escalation", "escalation_quality")
        _pop_rename(obj["qa_scores"], "guidance", "guidance_provided")

    # Normalize classification enum values to schema literals
    def _norm_automation_type(x: Any) -> str:
        if isinstance(x, str):
            lx = x.strip().lower()
            if lx in {"automated", "auto"}:
                return "Automated"
            if lx in {"escalated", "manual"}:
                return "Escalated"
        return "Escalated"

    def _norm_resolution_status(x: Any) -> str:
        if isinstance(x, str):
            lx = x.strip().lower()
            if lx in {"successful", "success", "resolved", "complete", "completed"}:
                return "Successful"
            if lx in {"partially successful", "partial", "partial success", "partially", "partial_success"}:
                return "Partially Successful"
            if lx in {"unsuccessful", "failed", "fail", "unresolved"}:
                return "Unsuccessful"
        return "Unsuccessful"

    if isinstance(obj.get("classification"), dict):
        ct = obj["classification"].get("automation_type")
        rs = obj["classification"].get("resolution_status")
        obj["classification"]["automation_type"] = _norm_automation_type(ct)
        obj["classification"]["resolution_status"] = _norm_resolution_status(rs)
    elif obj.get("classification") is not None:
        # If classification is not a dict, replace with defaults; will be set again below via setdefault
        obj["classification"] = {
            "automation_type": "Escalated",
            "resolution_status": "Unsuccessful",
            "intent": "Unknown",
            "escalate_reason": None,
        }

    # Normalize categories to list[{label, confidence}]
    cats = obj.get("categories")
    if isinstance(cats, dict):
        new_list: List[Dict[str, Any]] = []
        for k, v in cats.items():
            try:
                conf = float(v)
            except Exception:
                conf = 1.0
            new_list.append({"label": str(k), "confidence": max(0.0, min(1.0, conf))})
        obj["categories"] = new_list
    elif isinstance(cats, list):
        new_list = []
        for item in cats:
            if isinstance(item, str):
                new_list.append({"label": item, "confidence": 1.0})
            elif isinstance(item, dict):
                label = item.get("label") or item.get("name") or item.get("category") or item.get("type")
                conf = item.get("confidence") or item.get("score") or item.get("probability") or item.get("prob")
                try:
                    conf_f = float(conf) if conf is not None else 1.0
                except Exception:
                    conf_f = 1.0
                new_list.append({"label": str(label) if label is not None else "unknown", "confidence": max(0.0, min(1.0, conf_f))})
            else:
                new_list.append({"label": str(item), "confidence": 1.0})
        obj["categories"] = new_list

    # Ensure qa_scores are numeric floats within [0,1]
    if isinstance(obj.get("qa_scores"), dict):
        for key in ["understanding", "resolution", "policy_adherence", "escalation_quality", "empathy", "guidance_provided"]:
            try:
                val = float(obj["qa_scores"].get(key, 0.5))
            except Exception:
                val = 0.5
            obj["qa_scores"][key] = max(0.0, min(1.0, val))
    elif obj.get("qa_scores") is not None:
        obj["qa_scores"] = {
            "understanding": 0.5,
            "resolution": 0.5,
            "policy_adherence": 0.5,
            "escalation_quality": 0.5,
            "empathy": 0.5,
            "guidance_provided": 0.5,
        }

    # Ensure metrics fields types
    if isinstance(obj.get("metrics"), dict):
        for key in ["num_turns", "interruptions", "time_to_first_resolution_attempt_turn_idx"]:
            if key in obj["metrics"] and obj["metrics"][key] is not None:
                try:
                    obj["metrics"][key] = int(obj["metrics"][key])
                except Exception:
                    obj["metrics"][key] = 0
        for key in ["customer_talk_ratio", "silence_duration_sec"]:
            if key in obj["metrics"] and obj["metrics"][key] is not None:
                try:
                    obj["metrics"][key] = float(obj["metrics"][key])
                except Exception:
                    obj["metrics"][key] = 0.0
    elif obj.get("metrics") is not None:
        obj["metrics"] = {
            "num_turns": len(call_input.turns),
            "customer_talk_ratio": 0.5,
            "interruptions": 0,
            "silence_duration_sec": 0.0,
            "time_to_first_resolution_attempt_turn_idx": None,
        }

    # Harden other fields' types
    if not isinstance(obj.get("summary_short"), str) or not obj.get("summary_short"):
        obj["summary_short"] = "Analysis completed"
    if not isinstance(obj.get("summary_detailed"), str) or not obj.get("summary_detailed"):
        obj["summary_detailed"] = "Analysis completed via LLM"
    # next_actions as list[str]
    na = obj.get("next_actions")
    if isinstance(na, str):
        obj["next_actions"] = [na]
    elif not isinstance(na, list):
        obj["next_actions"] = []
    else:
        obj["next_actions"] = [str(x) for x in na]
    # citations and red_flags must be lists; if not, reset to [] (they'll be normalized later if list)
    if not isinstance(obj.get("citations"), list):
        obj["citations"] = []
    if not isinstance(obj.get("red_flags"), list):
        obj["red_flags"] = []
    # provider_info must be dict
    if not isinstance(obj.get("provider_info"), dict):
        obj["provider_info"] = {}
    # sanitized_turns must be list to attempt coercion later
    if obj.get("sanitized_turns") is None:
        obj["sanitized_turns"] = call_input.turns
    # brand must be string if present
    if not isinstance(obj.get("brand"), str):
        obj["brand"] = brand

    # Add default values for any missing required fields (fallback safety)
    obj.setdefault("classification", {
        "automation_type": "Escalated",
        "resolution_status": "Unsuccessful",
        "intent": "Unknown",
        "escalate_reason": None
    })
    obj.setdefault("categories", [])
    obj.setdefault("qa_scores", {
        "understanding": 0.5,
        "resolution": 0.5,
        "policy_adherence": 0.5,
        "escalation_quality": 0.5,
        "empathy": 0.5,
        "guidance_provided": 0.5
    })
    obj.setdefault("metrics", {
        "num_turns": len(call_input.turns),
        "customer_talk_ratio": 0.5,
        "interruptions": 0,
        "silence_duration_sec": 0.0,
        "time_to_first_resolution_attempt_turn_idx": None
    })
    obj.setdefault("summary_short", "Analysis completed")
    obj.setdefault("summary_detailed", "Analysis completed via LLM")
    obj.setdefault("next_actions", [])
    obj.setdefault("citations", [])
    obj.setdefault("red_flags", [])
    obj.setdefault("sanitized_turns", call_input.turns)

    # Attach provider info if not present
    obj.setdefault("provider_info", {})
    obj["provider_info"].update(
        {
            "provider": resp.get("provider", model),
            "model": resp.get("model", provider_model or model),
            "runtime_ms": resp.get("runtime_ms"),
        }
    )
    obj.setdefault("call_id", call_input.call_id)
    # Attach brand to result for downstream storage
    obj.setdefault("brand", brand)

    # Coerce sanitized_turns to Turn[] if provider returns strings or partial objects
    raw_st = obj.get("sanitized_turns")
    if isinstance(raw_st, list):
        coerced: List[Dict[str, Any]] = []
        for i, it in enumerate(raw_st):
            if isinstance(it, dict) and "text" in it:
                coerced.append({
                    "idx": it.get("idx", i),
                    "speaker": it.get("speaker", it.get("role", "SYSTEM")),
                    "text": it.get("text", str(it)),
                    "timestamp_ms": it.get("timestamp_ms")
                })
            elif isinstance(it, str):
                # attempt to split "Speaker: text"
                if ":" in it:
                    sp, tx = it.split(":", 1)
                    coerced.append({"idx": i, "speaker": sp.strip().upper(), "text": tx.strip()})
                else:
                    coerced.append({"idx": i, "speaker": "SYSTEM", "text": it})
            else:
                coerced.append({"idx": i, "speaker": "SYSTEM", "text": str(it)})
        obj["sanitized_turns"] = coerced

    # Normalize sanitized_turns.speaker to schema literals
    def _normalize_speaker(val: Any) -> str:
        if not isinstance(val, str):
            return "SYSTEM"
        v = val.strip().upper()
        if v in {"AGENT", "CUSTOMER", "SYSTEM"}:
            return v
        # Common variants
        if v in {"ASSISTANT", "AI", "BOT"}:
            return "AGENT"
        if v in {"USER", "CALLER"}:
            return "CUSTOMER"
        return "SYSTEM"

    if isinstance(obj.get("sanitized_turns"), list):
        for it in obj["sanitized_turns"]:
            if isinstance(it, dict):
                it["speaker"] = _normalize_speaker(it.get("speaker"))

    # Normalize citations shape to schema (type, turn_indices, rationale)
    if isinstance(obj.get("citations"), list):
        norm_citations: List[Dict[str, Any]] = []
        for c in obj["citations"]:
            if isinstance(c, dict):
                c_type = c.get("type") or c.get("source") or c.get("category") or "reference"
                idxs = c.get("turn_indices") or c.get("indices") or c.get("turns") or c.get("turn_idxs") or []
                if isinstance(idxs, (int, float)):
                    idxs = [int(idxs)]
                elif isinstance(idxs, str):
                    # extract integers from string
                    try:
                        idxs = [int(x) for x in re.findall(r"-?\d+", idxs)]
                    except Exception:
                        idxs = []
                elif isinstance(idxs, list):
                    tmp: List[int] = []
                    for x in idxs:
                        try:
                            tmp.append(int(x))
                        except Exception:
                            pass
                    idxs = tmp
                else:
                    idxs = []
                rationale = c.get("rationale") or c.get("reason") or c.get("note") or ""
                norm_citations.append({"type": str(c_type), "turn_indices": idxs, "rationale": str(rationale)})
            else:
                norm_citations.append({"type": "reference", "turn_indices": [], "rationale": str(c)})
        obj["citations"] = norm_citations

    # Normalize red_flags to schema keys (category, message, severity)
    if isinstance(obj.get("red_flags"), list):
        norm_red_flags: List[Dict[str, Any]] = []
        for rf in obj["red_flags"]:
            if isinstance(rf, dict):
                category = rf.get("category") or rf.get("type") or rf.get("label") or rf.get("name") or "general"
                message = rf.get("message") or rf.get("description") or rf.get("detail") or rf.get("reason") or rf.get("rationale") or ""
                severity = rf.get("severity", "medium")
                norm_red_flags.append({
                    "category": str(category),
                    "message": str(message),
                    "severity": severity,
                })
            else:
                norm_red_flags.append({"category": "general", "message": str(rf), "severity": "medium"})
        obj["red_flags"] = norm_red_flags

    # Use strict schema validation with fallbacks
    return validate_and_force_schema(
        obj=obj,
        call_id=call_input.call_id,
        brand=brand,
        provider=resp.get("provider", model),
        model=resp.get("model", provider_model or model),
        runtime_ms=resp.get("runtime_ms"),
        call_input=call_input
    )

