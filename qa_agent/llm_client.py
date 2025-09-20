from __future__ import annotations

import os
import time
import json
from typing import List, Dict, Any, Optional

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

# Import schema for validation
try:
    from .schemas import PostCallAnalytics
    HAS_SCHEMA = True
except ImportError:
    HAS_SCHEMA = False


class LLMClient:
    def __init__(self, provider: Optional[str] = None, model: Optional[str] = None, timeout: float = 60.0):
        # Default provider to OpenAI unless explicitly set
        self.provider = (provider or os.getenv("LLM_PROVIDER") or "openai").lower()
        self.model = model or self._default_model(self.provider)
        self.timeout = timeout

    @staticmethod
    def _default_model(provider: str) -> str:
        return {
            "openai": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            "anthropic": os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-20241022"),
            "mistral": os.getenv("MISTRAL_MODEL", "mistral-large-latest"),
            "gemini": os.getenv("GEMINI_MODEL", "gemini-1.5-pro"),
            "qwen": os.getenv("QWEN_MODEL", "qwen2.5-72b-instruct"),
        }.get(provider, provider)

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=8), reraise=True)
    def chat(self, messages: List[Dict[str, str]], temperature: float = 0.2) -> Dict[str, Any]:
        start = time.time()
        if self.provider == "openai":
            resp = self._chat_openai(messages, temperature)
        elif self.provider == "anthropic":
            resp = self._chat_anthropic(messages, temperature)
        elif self.provider == "mistral":
            resp = self._chat_mistral(messages, temperature)
        elif self.provider == "gemini":
            resp = self._chat_gemini(messages, temperature)
        elif self.provider == "qwen":
            resp = self._chat_openrouter(messages, temperature, provider_slug="qwen")
        else:
            raise ValueError(f"Unsupported provider: {self.provider}")
        resp["runtime_ms"] = int((time.time() - start) * 1000)

        # Validate response before returning if schema is available
        if HAS_SCHEMA and resp.get("text"):
            try:
                parsed = json.loads(resp["text"])
                # Quick validation - check if it has required fields
                if not all(k in parsed for k in ["call_id", "classification", "qa_scores", "metrics", "summary_short", "summary_detailed"]):
                    print(f"[LLM_CLIENT] Response missing required fields: {list(parsed.keys())}")
                    # Force minimal valid response
                    resp["text"] = json.dumps(self._create_minimal_valid_response(parsed))
            except Exception as e:
                print(f"[LLM_CLIENT] Response validation failed: {e}")
                # Create minimal valid response
                resp["text"] = json.dumps(self._create_minimal_valid_response({}))

        # Save response to output.json
        try:
            output_data = {
                "timestamp": time.time(),
                "provider": resp.get("provider", self.provider),
                "model": resp.get("model", self.model),
                "runtime_ms": resp.get("runtime_ms"),
                "response_length": len(resp.get("text", "")),
                "response": resp.get("text", ""),
            }

            # Save to output.json (append if exists)
            try:
                with open("output.json", "r") as f:
                    existing_data = json.load(f)
                    if not isinstance(existing_data, list):
                        existing_data = [existing_data]
            except (FileNotFoundError, json.JSONDecodeError):
                existing_data = []

            existing_data.append(output_data)

            with open("output.json", "w") as f:
                json.dump(existing_data, f, indent=2)

            print(f"[LLM_CLIENT] Response saved to output.json")

        except Exception as e:
            print(f"[LLM_CLIENT] Failed to save response: {e}")

        # Debug: Show what we're returning
        print(f"[LLM_CLIENT] Returning response with {len(resp.get('text', ''))} chars")

        return resp

    def _create_minimal_valid_response(self, partial: Dict[str, Any]) -> Dict[str, Any]:
        """Create a minimal valid response that matches the schema."""
        return {
            "call_id": partial.get("call_id", "unknown"),
            "classification": {
                "automation_type": "Escalated",
                "resolution_status": "Unsuccessful",
                "intent": partial.get("classification", {}).get("intent", "Unknown"),
                "escalate_reason": "LLM Response Fixed"
            },
            "categories": partial.get("categories", []),
            "qa_scores": partial.get("qa_scores", {
                "understanding": 0.5,
                "resolution": 0.5,
                "policy_adherence": 0.5,
                "escalation_quality": 0.5,
                "empathy": 0.5,
                "guidance_provided": 0.5
            }),
            "metrics": partial.get("metrics", {
                "num_turns": 0,
                "customer_talk_ratio": 0.5,
                "interruptions": 0,
                "silence_duration_sec": 0.0,
                "time_to_first_resolution_attempt_turn_idx": None
            }),
            "summary_short": partial.get("summary_short", "Response fixed by validation"),
            "summary_detailed": partial.get("summary_detailed", "LLM response was corrected to match schema"),
            "next_actions": partial.get("next_actions", []),
            "citations": partial.get("citations", []),
            "red_flags": partial.get("red_flags", []),
            "sanitized_turns": partial.get("sanitized_turns", []),
            "provider_info": partial.get("provider_info", {
                "provider": "fixed",
                "model": "validation",
                "runtime_ms": None
            })
        }

    def _chat_openai(self, messages: List[Dict[str, str]], temperature: float) -> Dict[str, Any]:
        api_key = os.getenv("OPENAI_API_KEY")
        base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY not set")
        # Remove placeholder check since user has real keys
        url = f"{base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"}
        # Enforce JSON-only responses when possible
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
        }
        print(f"[LLM_CLIENT] OpenAI request to {self.model} with {len(messages)} messages")
        with httpx.Client(timeout=self.timeout) as client:
            r = client.post(url, headers=headers, json=payload)
            if r.status_code == 401:
                raise RuntimeError("Invalid OPENAI_API_KEY. Please check your API key from https://platform.openai.com/api-keys/")
            r.raise_for_status()
            data = r.json()
            text = data["choices"][0]["message"]["content"]
            print(f"[LLM_CLIENT] OpenAI response length: {len(text)} chars")
            if 'red_flags' in text.lower():
                print(f"[LLM_DEBUG] Response contains red_flags: {text[:300]}...")
            usage = data.get("usage", {})
            return {"text": text, "usage": usage, "provider": "openai", "model": self.model}

    def _chat_anthropic(self, messages: List[Dict[str, str]], temperature: float) -> Dict[str, Any]:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY not set")
        # Remove placeholder check since user has real keys
        url = "https://api.anthropic.com/v1/messages"
        system = "\n".join([m["content"] for m in messages if m["role"] == "system"]) or None
        user_msgs = [m for m in messages if m["role"] != "system"]
        # Collapse into a single user message with text content blocks to satisfy Anthropic API
        user_text = "\n\n".join(m["content"] for m in user_msgs if m.get("content"))
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload = {
            "model": self.model,
            "system": system,
            "max_tokens": 4000,
            "temperature": temperature,
            "messages": [
                {"role": "user", "content": [{"type": "text", "text": user_text}]}
            ],
        }
        with httpx.Client(timeout=self.timeout) as client:
            r = client.post(url, headers=headers, json=payload)
            try:
                r.raise_for_status()
            except httpx.HTTPStatusError:
                if r.status_code == 401:
                    raise RuntimeError("Invalid ANTHROPIC_API_KEY. Please check your API key from https://console.anthropic.com/")
                elif r.status_code == 400:
                    # Try to parse the error response for better messaging
                    try:
                        error_data = r.json()
                        error_msg = error_data.get("error", {}).get("message", "")
                        if "api key" in error_msg.lower() or "authentication" in error_msg.lower():
                            raise RuntimeError("Invalid ANTHROPIC_API_KEY. Please check your API key from https://console.anthropic.com/")
                        elif "model" in error_msg.lower():
                            raise RuntimeError(f"Anthropic API error: Model '{self.model}' not available. Please check the model name.")
                        else:
                            raise RuntimeError(f"Anthropic API error {r.status_code}: {error_msg}")
                    except Exception:
                        raise RuntimeError(f"Anthropic API error {r.status_code}: Bad request - check model and API key")
                # Surface other Anthropic error details to caller
                raise RuntimeError(f"Anthropic API error {r.status_code}: {r.text}")
            data = r.json()
            # Messages API returns content as a list of content blocks
            text = "".join([b.get("text", "") for b in data.get("content", [])])
            return {"text": text, "usage": {}, "provider": "anthropic", "model": self.model}

    def _chat_mistral(self, messages: List[Dict[str, str]], temperature: float) -> Dict[str, Any]:
        api_key = os.getenv("MISTRAL_API_KEY")
        if not api_key:
            raise RuntimeError("MISTRAL_API_KEY not set")
        # Remove placeholder check since user has real keys
        url = "https://api.mistral.ai/v1/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"}
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            # Many providers ignore unknown keys; safe hint for JSON
            "response_format": {"type": "json_object"},
        }
        with httpx.Client(timeout=self.timeout) as client:
            r = client.post(url, headers=headers, json=payload)
            if r.status_code == 401:
                raise RuntimeError("Invalid MISTRAL_API_KEY. Please check your API key from https://console.mistral.ai/")
            r.raise_for_status()
            data = r.json()
            text = data["choices"][0]["message"]["content"]
            return {"text": text, "usage": data.get("usage", {}), "provider": "mistral", "model": self.model}

    def _chat_gemini(self, messages: List[Dict[str, str]], temperature: float) -> Dict[str, Any]:
        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            raise RuntimeError("GOOGLE_API_KEY not set")
        # Remove placeholder check since user has real keys
        # Simple compat via AI Studio REST (gemini-pro). In practice, use google.generativeai.
        # Here we collapse messages to a single prompt for brevity.
        prompt = "\n\n".join([m["content"] for m in messages])
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={api_key}"
        payload = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": temperature}}
        with httpx.Client(timeout=self.timeout) as client:
            r = client.post(url, json=payload)
            if r.status_code == 400:
                # Check for API key related errors
                error_data = r.json()
                if "error" in error_data and "API_KEY_INVALID" in error_data["error"].get("code", ""):
                    raise RuntimeError("Invalid GOOGLE_API_KEY. Please check your API key from https://makersuite.google.com/app/apikey/")
            r.raise_for_status()
            data = r.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return {"text": text, "usage": {}, "provider": "gemini", "model": self.model}

    def _chat_openrouter(self, messages: List[Dict[str, str]], temperature: float, provider_slug: str) -> Dict[str, Any]:
        api_key = os.getenv("OPENROUTER_API_KEY")
        if not api_key:
            raise RuntimeError("OPENROUTER_API_KEY not set")
        # Remove placeholder check since user has real keys
        url = "https://openrouter.ai/api/v1/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"}
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
        }
        with httpx.Client(timeout=self.timeout) as client:
            r = client.post(url, headers=headers, json=payload)
            if r.status_code == 401:
                raise RuntimeError("Invalid OPENROUTER_API_KEY. Please check your API key from https://openrouter.ai/keys/")
            r.raise_for_status()
            data = r.json()
            text = data["choices"][0]["message"]["content"]
            return {"text": text, "usage": data.get("usage", {}), "provider": provider_slug, "model": self.model}
