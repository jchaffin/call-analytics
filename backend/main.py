"""
FastAPI backend for QA Voice Agent Analytics
Connects the Next.js dashboard to the Python analysis pipeline
"""

from datetime import datetime
from fastapi import FastAPI, UploadFile, File, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from typing import Literal
from typing import List, Dict, Any, Optional
import json
import os
import sys
import re
from pathlib import Path

# Load environment variables from .env files for local/dev runs
try:
    from dotenv import load_dotenv  # type: ignore
except Exception:
    load_dotenv = None  # type: ignore

# Add the project root to Python path to import qa_agent
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

# If available, load env vars from common locations without overriding existing
if load_dotenv is not None:
    for env_path in [
        project_root / ".env.local",
        project_root / ".env",
        project_root / "dashboard/.env.local",
        project_root / "dashboard/.env",
    ]:
        try:
            if env_path.exists():
                load_dotenv(dotenv_path=str(env_path), override=False)
        except Exception:
            pass

from qa_agent.analysis import analyze_call
from qa_agent.schemas import CallInput, Turn, CustomerSentiment

app = FastAPI(
    title="QA Voice Agent Analytics API",
    description="Backend API for analyzing call transcripts",
    version="1.0.0"
)

# --- Optional PostgreSQL integration (Prisma DB) ---
# Tries psycopg (v3) first, then psycopg2. Falls back gracefully if unavailable.
DB_URL = os.getenv("PY_DATABASE_URL") or os.getenv("DIRECT_URL") or os.getenv("DATABASE_URL")
_psycopg = None
_psycopg2 = None

try:
    import psycopg  # type: ignore
    from psycopg.rows import dict_row  # type: ignore
    _psycopg = psycopg
except Exception:
    try:
        import psycopg2  # type: ignore
        from psycopg2.extras import RealDictCursor  # type: ignore
        _psycopg2 = psycopg2
    except Exception:
        pass

def _jsonify(v):
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except Exception:
        return v

def fetch_analytics_from_db() -> List[Dict[str, Any]]:
    """Fetch analytics rows from Prisma-managed Postgres and map to schema."""
    if not DB_URL:
        raise RuntimeError("DATABASE_URL not configured")

    rows: List[Dict[str, Any]] = []

    if _psycopg is not None:
        with _psycopg.connect(DB_URL, row_factory=dict_row) as conn:  # type: ignore
            with conn.cursor() as cur:
                cur.execute(
                    (
                        'SELECT "callId", "automationType", "resolutionStatus", "intent", "escalateReason", '
                        '       "categories", "understanding", "resolution", "policyAdherence", "escalationQuality", '
                        '       "empathy", "guidanceProvided", "metrics", "summaryShort", "summaryDetailed", '
                        '       "nextActions", "citations", "redFlags", "sanitizedTurns", "provider", "model", '
                        '       "runtimeMs", "inputTokens", "outputTokens", "costUsd" '
                        'FROM "analytics"'
                    )
                )
                for r in cur.fetchall():
                    rows.append(dict(r))
    elif _psycopg2 is not None:
        conn = _psycopg2.connect(DB_URL)  # type: ignore
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:  # type: ignore
                cur.execute(
                    (
                        'SELECT "callId", "automationType", "resolutionStatus", "intent", "escalateReason", '
                        '       "categories", "understanding", "resolution", "policyAdherence", "escalationQuality", '
                        '       "empathy", "guidanceProvided", "metrics", "summaryShort", "summaryDetailed", '
                        '       "nextActions", "citations", "redFlags", "sanitizedTurns", "provider", "model", '
                        '       "runtimeMs", "inputTokens", "outputTokens", "costUsd" '
                        'FROM "analytics"'
                    )
                )
                rows = cur.fetchall()
        finally:
            conn.close()
    else:
        raise RuntimeError("No PostgreSQL driver available (install psycopg or psycopg2)")

    # Map to PostCallAnalytics schema shape
    results: List[Dict[str, Any]] = []
    for r in rows:
        results.append({
            "call_id": r.get("callId"),
            "classification": {
                "automation_type": r.get("automationType"),
                "resolution_status": r.get("resolutionStatus"),
                "intent": r.get("intent"),
                "escalate_reason": r.get("escalateReason"),
            },
            "categories": _jsonify(r.get("categories")) or [],
            "qa_scores": {
                "understanding": r.get("understanding"),
                "resolution": r.get("resolution"),
                "policy_adherence": r.get("policyAdherence"),
                "escalation_quality": r.get("escalationQuality"),
                "empathy": r.get("empathy"),
                "guidance_provided": r.get("guidanceProvided"),
            },
            "metrics": _jsonify(r.get("metrics")) or {},
            "summary_short": r.get("summaryShort"),
            "summary_detailed": r.get("summaryDetailed"),
            "next_actions": _jsonify(r.get("nextActions")) or [],
            "citations": _jsonify(r.get("citations")) or [],
            "red_flags": _jsonify(r.get("redFlags")) or [],
            "sanitized_turns": _jsonify(r.get("sanitizedTurns")) or [],
            "provider_info": {
                "provider": r.get("provider"),
                "model": r.get("model"),
                "runtime_ms": r.get("runtimeMs"),
                "input_tokens": r.get("inputTokens"),
                "output_tokens": r.get("outputTokens"),
                "cost_usd": r.get("costUsd"),
            },
        })
    return results

def _has_provider_key(provider: str) -> bool:
    p = (provider or "").lower()
    if p == "openai":
        return bool(os.getenv("OPENAI_API_KEY"))
    if p == "anthropic":
        return bool(os.getenv("ANTHROPIC_API_KEY"))
    if p == "mistral":
        return bool(os.getenv("MISTRAL_API_KEY"))
    if p == "gemini":
        return bool(os.getenv("GOOGLE_API_KEY"))
    if p == "qwen":
        return bool(os.getenv("OPENROUTER_API_KEY"))
    if p == "baseline":
        return True
    return False

# Configure CORS for Next.js dashboard
# CORS: prefer exact FRONTEND_URL, otherwise allow Vercel subdomains via regex
_frontend_url = os.getenv("FRONTEND_URL", "").strip()
_allow_origins = ["http://localhost:3000", "http://localhost:3001"]
if _frontend_url:
    _allow_origins.append(_frontend_url)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allow_origins,
    allow_origin_regex=None if _frontend_url else r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Pydantic models for API requests/responses
class TranscriptTurn(BaseModel):
    idx: int
    speaker: str  # Allow any speaker value, normalize later
    text: str
    timestamp_ms: Optional[int] = None

class AnalyzeRequest(BaseModel):
    call_id: str
    transcript_text: str
    turns: Optional[List[TranscriptTurn]] = None
    metadata: Optional[Dict[str, Any]] = None
    model: Optional[str] = None
    provider_model: Optional[str] = None

class ProviderInfo(BaseModel):
    provider: str
    model: str
    runtime_ms: Optional[int] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    cost_usd: Optional[float] = None

class Classification(BaseModel):
    automation_type: Literal["Automated", "Escalated"]
    resolution_status: Literal["Successful", "Partially Successful", "Unsuccessful"]
    intent: str
    escalate_reason: Optional[str] = None

class QAScores(BaseModel):
    understanding: float
    resolution: float
    policy_adherence: float
    escalation_quality: float
    empathy: float
    guidance_provided: float

class Category(BaseModel):
    label: str
    confidence: float = 1.0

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

class CustomerSentiment(BaseModel):
    start: Literal["Negative", "Neutral", "Positive"]
    end: Literal["Negative", "Neutral", "Positive"]
    trend: Literal["up", "down", "flat"]
    delta: float

class AnalyzeResponse(BaseModel):
    call_id: str
    brand: Optional[str] = Field(default=None, description="Brand label, e.g., 'Nike'")
    classification: Classification
    categories: List[Category]
    qa_scores: QAScores
    metrics: ConversationMetrics
    summary_short: str
    summary_better: Optional[str] = None
    reason: Optional[str] = None
    summary_detailed: str
    customer_sentiment: Optional[CustomerSentiment] = None
    next_actions: List[str]
    citations: List[Citation]
    red_flags: List[RedFlag]
    sanitized_turns: List[Dict[str, Any]]
    provider_info: ProviderInfo

def _normalize_intent_label(intent: str) -> str:
    """Normalize intent labels from snake_case or other formats to proper display format"""
    if not intent or not isinstance(intent, str):
        return "Unknown"
    
    # Handle snake_case conversion
    if "_" in intent:
        words = intent.split("_")
        return " ".join(word.capitalize() for word in words)
    
    # Handle common intent mappings
    intent_lower = intent.lower().strip()
    intent_mappings = {
        "order status": "Order Status",
        "order_status": "Order Status", 
        "order_status_inquiry": "Order Status",
        "product question": "Product Information",
        "product_question": "Product Information",
        "product_inquiry": "Product Information",
        "return": "Return/Refund Request",
        "refund": "Return/Refund Request",
        "return_request": "Return/Refund Request",
        "billing": "Billing/Payment",
        "payment": "Billing/Payment",
        "technical": "Technical Support",
        "support": "Technical Support",
        "account": "Account/Login Issues",
        "login": "Account/Login Issues",
        "shipping": "Shipping/Delivery",
        "delivery": "Shipping/Delivery"
    }
    
    return intent_mappings.get(intent_lower, intent.title())

def _normalize_speaker_name(val: str) -> str:
    if not isinstance(val, str):
        return "SYSTEM"
    v = val.strip().lower()
    # Map many variants to schema literals
    agent_aliases = {
        "agent", "ai", "bot", "assistant", "ai agent", "ai-assistant", "virtual agent", "ivr",
    }
    customer_aliases = {
        "customer", "user", "caller", "client", "shopper", "buyer",
    }
    system_aliases = {"system", "automated system", "narrator", "background"}
    if v in agent_aliases:
        return "AGENT"
    if v in customer_aliases:
        return "CUSTOMER"
    if v in system_aliases:
        return "SYSTEM"
    # Heuristics
    if "agent" in v or "assistant" in v or "bot" in v:
        return "AGENT"
    if "customer" in v or "caller" in v or "user" in v:
        return "CUSTOMER"
    if "system" in v:
        return "SYSTEM"
    return "SYSTEM"


def parse_transcript_text(content: str) -> List[TranscriptTurn]:
    """Parse plain text transcript into structured turns"""
    lines = content.split('\n')
    turns = []

    for idx, line in enumerate(lines):
        line = line.strip()
        if not line:
            continue

        # Look for patterns like "Agent: text" or "Customer: text"
        if ':' in line:
            speaker, text = line.split(':', 1)
            speaker = speaker.strip()
            text = text.strip()

            # Keep original speaker names - normalization happens in analyze

            turns.append(TranscriptTurn(
                idx=idx,
                speaker=speaker,
                text=text
            ))

    return turns

@app.get("/")
async def root():
    """Health check endpoint"""
    return {"status": "healthy", "service": "QA Voice Agent Analytics API"}

def preprocess_transcript(text: str) -> Dict[str, Any]:
    """Enhanced preprocessing to extract intent, outcome, sentiment, and key phrases from transcript"""
    result = {"intent": None, "outcome": None, "turns": None, "customer_phrases": [], "agent_phrases": [], "confidence": 0.0}

    try:
        text_lower = text.lower()
        
        # Enhanced intent detection with confidence scoring
        intent_patterns = {
            "Order Status Inquiry": [
                "order status", "where is my order", "tracking", "shipped", "delivered", 
                "fedex", "ups", "delivery", "when will i receive", "order number"
            ],
            "Return/Refund Request": [
                "return", "refund", "exchange", "rma", "send back", "not satisfied", 
                "defective", "damaged", "wrong item", "cancel order"
            ],
            "Product Information": [
                "available", "in stock", "size", "color", "price", "features", 
                "specifications", "compare", "recommend", "difference"
            ],
            "Account/Login Issues": [
                "password", "login", "account", "sign in", "forgot", "reset", 
                "username", "email", "access"
            ],
            "Billing/Payment": [
                "payment", "billing", "charge", "credit card", "invoice", 
                "subscription", "cancel subscription", "update payment"
            ],
            "Technical Support": [
                "not working", "error", "bug", "broken", "fix", "troubleshoot", 
                "install", "setup", "configuration"
            ],
            "Shipping/Delivery": [
                "shipping", "delivery", "address", "expedite", "rush", 
                "delivery date", "shipping cost"
            ]
        }
        
        best_intent = None
        best_score = 0.0
        
        for intent, keywords in intent_patterns.items():
            matches = sum(1 for keyword in keywords if keyword in text_lower)
            score = matches / len(keywords) if keywords else 0.0
            
            if score > best_score and score > 0.1:  # Minimum confidence threshold
                best_intent = intent
                best_score = score
        
        result["intent"] = best_intent
        result["confidence"] = best_score

        # Enhanced outcome detection
        escalation_indicators = [
            "transfer", "connect you", "team member", "supervisor", "manager",
            "escalate", "speak to someone", "human agent", "representative"
        ]
        
        resolution_indicators = [
            "thank you", "have a great day", "problem solved", "that helps",
            "perfect", "exactly what i needed", "all set", "resolved"
        ]
        
        if any(indicator in text_lower for indicator in escalation_indicators):
            result["outcome"] = "Escalated"
        elif any(indicator in text_lower for indicator in resolution_indicators):
            result["outcome"] = "Automated"
        else:
            # Check conversation flow - if customer asks multiple questions, likely escalated
            question_count = text_lower.count("?")
            if question_count > 3:
                result["outcome"] = "Escalated"
            else:
                result["outcome"] = "Automated"

        # Try to extract turns from raw text
        lines = text.split('\n')
        turns = []
        idx = 0

        # First, try to parse structured format for intent/outcome
        try:
            for line in lines[:5]:  # Only check first few lines for metadata
                line = line.strip()
                if not line:
                    continue
                
                # Check for structured format: #0SYSTEM:Order Status, #1SYSTEM:Automated - Successful
                structured_match = re.match(r'^#(\d+)SYSTEM:\s*(.+)$', line)
                if structured_match:
                    turn_idx = int(structured_match.group(1))
                    content = structured_match.group(2).strip()
                    
                    if turn_idx == 0 and not result["intent"]:
                        # First line is intent - normalize format
                        result["intent"] = _normalize_intent_label(content)
                    elif turn_idx == 1:
                        # Second line is outcome
                        if "automated" in content.lower():
                            result["outcome"] = "Automated"
                        elif "escalated" in content.lower():
                            result["outcome"] = "Escalated"
        except Exception:
            # Structured parsing failed, continue with regular parsing
            pass

        # Parse conversation turns (skip structured metadata lines)
        for line in lines:
            line = line.strip()
            if not line:
                continue

            # Skip structured metadata lines
            if re.match(r'^#\d+SYSTEM:', line):
                continue

            # Look for regular conversation patterns like "Agent: text" or "Customer: text"
            match = re.match(r'^([^:]+):\s*(.+)$', line)
            if match:
                speaker = match.group(1).strip().upper()
                text_content = match.group(2).strip()

                # Enhanced speaker normalization
                if speaker in ["AGENT", "AI", "BOT", "ASSISTANT", "SYSTEM"]:
                    speaker = "AGENT"
                elif speaker in ["CUSTOMER", "USER", "CALLER", "CLIENT"]:
                    speaker = "CUSTOMER"
                else:
                    # Analyze content to determine speaker role
                    if any(phrase in text_content.lower() for phrase in ["thank you for calling", "how can i help", "let me check"]):
                        speaker = "AGENT"
                    elif any(phrase in text_content.lower() for phrase in ["i need", "my order", "can you help"]):
                        speaker = "CUSTOMER"
                    else:
                        speaker = "AGENT"

                turns.append({
                    "idx": idx,
                    "speaker": speaker,
                    "text": text_content
                })
                idx += 1

        if turns:
            result["turns"] = turns

    except Exception as e:
        # If preprocessing fails, return empty results - analysis will handle it
        print(f"Preprocessing failed: {e}")
        pass

    return result

@app.post("/analyze", response_model=AnalyzeResponse)
async def analyze_transcript(request: AnalyzeRequest):
    """Analyze a call transcript and return structured analytics"""

    # Try to preprocess basic information from raw text
    preprocessed = preprocess_transcript(request.transcript_text)

    # Use preprocessed turns (from transcript parsing) as primary source
    turns_dicts = preprocessed.get("turns") or []

    # Convert request to CallInput format expected by qa_agent
    call_input = CallInput(
        call_id=request.call_id,
        turns=turns_dicts,
        transcript_text=request.transcript_text,
        metadata={
            **(request.metadata or {}),
            "preprocessed_intent": preprocessed.get("intent"),
            "preprocessed_outcome": preprocessed.get("outcome")
        },
        ground_truth=None
    )
    provider = (
        request.model
        or os.getenv("ANALYSIS_PROVIDER")
        or os.getenv("DEFAULT_LLM_PROVIDER")
        or "openai"
    )
    provider_model = (
        request.provider_model
        or os.getenv("ANALYSIS_PROVIDER_MODEL")
        or os.getenv("DEFAULT_LLM_MODEL")
        or None
    )

        # Validate provider keys
    if not _has_provider_key(provider):
        raise HTTPException(status_code=400, detail=f"Missing API key for provider '{provider}'. Set the appropriate environment variable.")

    try:
        # Run analysis using the existing qa_agent module
        result = analyze_call(call_input.model_dump(), model=provider, provider_model=provider_model)

        # Convert the result to match our response model
        # Convert Pydantic models from qa_agent into plain dicts so FastAPI can validate against
        # the local response models (they may be different classes across modules).
        response_data = {
            # Force canonical call_id from server-side request to avoid LLM overrides like "unknown"
            "call_id": call_input.call_id,
            "brand": getattr(result, "brand", None),
            "classification": result.classification.model_dump(),
            "categories": [cat.model_dump() for cat in result.categories],
            "qa_scores": result.qa_scores.model_dump(),
            "metrics": result.metrics.model_dump(),
            "summary_short": result.summary_short,
            "summary_better": getattr(result, "summary_better", None),
            "reason": getattr(result, "reason", None),
            "summary_detailed": result.summary_detailed,
            # Ensure customer_sentiment is a plain dict (or None)
            "customer_sentiment": (result.customer_sentiment.model_dump() if getattr(result, "customer_sentiment", None) is not None and hasattr(result.customer_sentiment, "model_dump") else getattr(result, "customer_sentiment", None)),
            "next_actions": result.next_actions,
            "citations": [cit.model_dump() for cit in result.citations],
            "red_flags": [rf.model_dump() for rf in result.red_flags],
            # Coerce Turn models to simple dicts to satisfy local AnalyzeResponse typing
            "sanitized_turns": [t.model_dump() if hasattr(t, "model_dump") else t for t in result.sanitized_turns],
            "provider_info": result.provider_info.model_dump()
        }

        # Ensure all nested Pydantic models are converted to plain Python types
        safe_payload = jsonable_encoder(response_data)
        return AnalyzeResponse(**safe_payload)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Analysis failed: {str(e)}")
    raise HTTPException(status_code=500, detail=f"Analysis failed: {str(e)}")

@app.post("/analyze/file")
async def analyze_transcript_file(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...)
):
    """Upload and analyze a transcript file"""
    try:
        # Validate file type
        if not file.filename:
            raise HTTPException(status_code=400, detail="No file provided")

        allowed_extensions = ['.txt', '.json']
        file_extension = Path(file.filename).suffix.lower()

        if file_extension not in allowed_extensions:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file type. Allowed: {', '.join(allowed_extensions)}"
            )

        # Read file content
        content = await file.read()
        text_content = content.decode('utf-8')

        # Parse the transcript
        if file_extension == '.json':
            # Parse JSON format
            try:
                json_data = json.loads(text_content)
                turns = [TranscriptTurn(**turn) for turn in json_data.get('turns', [])]
                call_id = json_data.get('call_id', f"upload-{file.filename}")
            except json.JSONDecodeError:
                raise HTTPException(status_code=400, detail="Invalid JSON format")
        else:
            # Parse plain text format
            turns = parse_transcript_text(text_content)
            call_id = f"upload-{Path(file.filename).stem}"

        if not turns:
            raise HTTPException(status_code=400, detail="No valid turns found in transcript")

        try:
            request_data = {
                "call_id": call_id,
                "turns": turns,
                "transcript_text": text_content,
                "metadata": {"filename": file.filename, "source": "upload"}
            }

            analysis_request = AnalyzeRequest(**request_data)
        except Exception as e:
            print(f"DEBUG: AnalyzeRequest creation failed: {e}")
            print(f"DEBUG: Exception type: {type(e)}")
            raise

        # Analyze the transcript
        result = await analyze_transcript(analysis_request)

        return result

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"File analysis failed: {str(e)}")

@app.get("/analytics")
async def get_analytics():
    """Get analytics. Prefer Prisma DB; fallback to JSONL file."""
    # Try DB first
    if DB_URL:
        try:
            records = fetch_analytics_from_db()
            return {"analytics": records}
        except Exception as db_err:
            # Log and fall back to file-based store
            print(f"DB fetch failed, falling back to file: {db_err}")

    # Fallback to file-based store
    try:
        outputs_path = os.getenv('OUTPUTS_PATH', '/app/outputs')
        analytics_path = os.path.join(outputs_path, 'analytics.jsonl')
        if os.getenv('VERCEL_ENV'):
            analytics_path = '/tmp/analytics.jsonl'

        if not os.path.exists(analytics_path):
            return {"analytics": []}

        analytics = []
        with open(analytics_path, 'r') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                    analytics.append(record)
                except json.JSONDecodeError:
                    continue

        return {"analytics": analytics}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch analytics: {str(e)}")

class KPIResponse(BaseModel):
    total_calls: int
    automated: int
    escalated: int
    successful: int
    partially_successful: int
    unsuccessful: int
    automation_rate: float
    containment_rate: float
    no_human_available: int
    avg_num_turns: float
    avg_customer_talk_ratio: float
    avg_qa_scores: Dict[str, float]
    top_intents: Dict[str, int]

@app.get("/kpis", response_model=KPIResponse)
async def get_kpis():
    """Aggregate multiple KPIs from stored analytics.jsonl"""
    try:
        outputs_path = os.getenv('OUTPUTS_PATH', '/app/outputs')
        analytics_path = os.path.join(outputs_path, 'analytics.jsonl')
        if os.getenv('VERCEL_ENV'):
            analytics_path = '/tmp/analytics.jsonl'

        records: List[Dict[str, Any]] = []
        if os.path.exists(analytics_path):
            with open(analytics_path, 'r') as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        records.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue

        total = len(records)
        automated = sum(1 for r in records if r.get('classification', {}).get('automation_type') == 'Automated')
        escalated = sum(1 for r in records if r.get('classification', {}).get('automation_type') == 'Escalated')
        successful = sum(1 for r in records if r.get('classification', {}).get('resolution_status') == 'Successful')
        partially_successful = sum(1 for r in records if r.get('classification', {}).get('resolution_status') == 'Partially Successful')
        unsuccessful = sum(1 for r in records if r.get('classification', {}).get('resolution_status') == 'Unsuccessful')
        no_human_available = sum(1 for r in records if r.get('classification', {}).get('escalate_reason') == 'No Human Available')

        avg_num_turns = (sum((r.get('metrics', {}) or {}).get('num_turns', 0) for r in records) / total) if total else 0.0
        avg_customer_talk_ratio = (sum((r.get('metrics', {}) or {}).get('customer_talk_ratio', 0.0) for r in records) / total) if total else 0.0

        # Average QA scores
        qa_keys = [
            'understanding', 'resolution', 'policy_adherence',
            'escalation_quality', 'empathy', 'guidance_provided'
        ]
        avg_qa_scores: Dict[str, float] = {}
        for k in qa_keys:
            avg_qa_scores[k] = (sum((r.get('qa_scores', {}) or {}).get(k, 0.0) for r in records) / total) if total else 0.0
            avg_qa_scores[k] = round(avg_qa_scores[k], 3)

        # Top intents
        intents: Dict[str, int] = {}
        for r in records:
            intent = (r.get('classification', {}) or {}).get('intent')
            if intent:
                intents[intent] = intents.get(intent, 0) + 1

        automation_rate = round((automated / total) if total else 0.0, 3)
        # Containment: automated calls that did not escalate; approximated by automated count over total
        containment_rate = automation_rate

        return KPIResponse(
            total_calls=total,
            automated=automated,
            escalated=escalated,
            successful=successful,
            partially_successful=partially_successful,
            unsuccessful=unsuccessful,
            automation_rate=automation_rate,
            containment_rate=containment_rate,
            no_human_available=no_human_available,
            avg_num_turns=round(avg_num_turns, 3),
            avg_customer_talk_ratio=round(avg_customer_talk_ratio, 3),
            avg_qa_scores=avg_qa_scores,
            top_intents=dict(sorted(intents.items(), key=lambda x: (-x[1], x[0]))[:10])
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to compute KPIs: {str(e)}")

@app.get("/health")
async def health_check():
    """Health check endpoint for monitoring"""
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "environment": os.getenv("VERCEL_ENV", "local"),
        "python_version": sys.version
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", 8000)))
