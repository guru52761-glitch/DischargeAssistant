"""Discharge Assistant backend by Team Zerotrace for ForgeX 2026."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from openai import AsyncOpenAI
from PIL import Image, ImageEnhance, ImageOps
from pydantic import BaseModel, ConfigDict
from pypdf import PdfReader

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("discharge_assistant")

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "anthropic/claude-haiku-5.5")
HEYKOALA_BASE_URL = "https://worker.heykoala.ai"

SAMPLE_DISCHARGE_SUMMARY = """APOLLO SPECIALTY HOSPITAL — BENGALURU
DISCHARGE SUMMARY (INPATIENT DEPARTMENT - GENERAL SURGERY)

Patient Name: Aarav Sharma | Age/Sex: 34 Yrs / Male | UHID: ASH-2026-88412
Admission Date: 01-12-2026 | Discharge Date: 05-12-2026
Consultant: Dr. Kavita Rao (MS, General & Laparoscopic Surgery)

Primary Diagnosis:
Acute Uncomplicated Appendicitis — Status Post Laparoscopic Appendectomy (02-12-2026).

Hospital Course:
Patient presented with RIF pain, low-grade fever, and leukocytosis. Underwent emergency 3-port laparoscopic appendectomy under GA. Intra-op findings: inflamed turgid appendix without perforation. Post-op course uneventful; afebrile, tolerating soft oral diet, passing flatus and stools normally. Port sites clean and dry. Discharged in hemodynamically stable condition.

Discharge Medications:
1. Tab. Augmentin 625 mg (Amoxicillin + Clavulanic Acid) — 1 tab BD post-prandial x 5 days (for surgical prophylaxis/infection control).
2. Tab. Zerodol-SP (Aceclofenac 100mg + Paracetamol 325mg + Serratiopeptidase 15mg) — 1 tab BD after food x 5 days (for post-op pain and swelling).
3. Tab. Pan-D (Pantoprazole 40mg + Domperidone 30mg SR) — 1 cap OD empty stomach before breakfast x 7 days (gastric protection).
4. Tab. Dolo 650 mg (Paracetamol) — 1 tab SOS if fever > 100 F or breakthrough pain (max 3 tabs/day).
5. Syp. Cremaffin Plus — 15 ml HS with warm water if constipated.

Diet & Activity Instructions:
- Soft, bland, high-fiber home-cooked diet for 7 days; avoid spicy, oily, and carbonated foods.
- Oral hydration >= 2.5 liters/day.
- Keep surgical port-site dressings dry for 48 hours; gentle sponge bath only until suture review.
- Short gentle walks indoors encouraged; strictly avoid heavy lifting (> 5 kg), strenuous exercise, and driving for 14 days.

Red-Flag Warning Signs (Return to ER Immediately):
- Persistent high fever (> 101 F / 38.3 C) or chills.
- Severe or worsening abdominal pain, rigid abdomen, or persistent vomiting.
- Redness, swelling, warmth, foul-smelling discharge, or active bleeding from port sites.
- Chest pain, severe shortness of breath, dizziness, or fainting.
- Inability to pass urine or stool for > 48 hours.

Follow-Up:
Review with Dr. Kavita Rao in General Surgery OPD on 12-12-2026 at 10:30 AM for wound inspection and staple/suture removal. Carry this summary and CBC report if repeated.
"""

# In-memory session store keyed by session_id.
SESSION_STORE: dict[str, dict[str, Any]] = {}
LATEST_SESSION_ID: str | None = None

app = FastAPI(
    title="Discharge Assistant — Team Zerotrace",
    description="ForgeX 2026 post-discharge plain-language care planner and Hey Koala Voice AI assistant.",
    version="1.0.0",
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class StartCallRequest(BaseModel):
    """Payload to start a Hey Koala Web Call."""

    session_id: str
    patient_name: str | None = None
    livekit_url: str | None = None
    public_base_url: str | None = None


# ---------------------------------------------------------------------------
# Authentication — delegated to the existing DischargeAssistant auth server.
# The prototype implements no login/registration logic of its own: it forwards
# the browser's /api/v1/auth/* (and a few read-only meta/doctor) calls to the
# auth server, and validates Bearer tokens by asking that server's /auth/me.
# ---------------------------------------------------------------------------
AUTH_SERVER_URL = os.getenv("AUTH_SERVER_URL", "http://127.0.0.1:8001").rstrip("/")
PROTOTYPE_ROLES = {"patient", "doctor"}
_AUTH_PROXY_PREFIXES = ("auth/", "meta/demo-accounts", "doctors/me")
_AUTH_CACHE_TTL_SECONDS = 30
_AUTH_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


@app.api_route("/api/v1/{path:path}", methods=["GET", "POST"], include_in_schema=False)
async def auth_server_passthrough(path: str, request: Request) -> Response:
    """Transparent pass-through to the auth server (same-origin for cookies, no CORS changes)."""
    if not path.startswith(_AUTH_PROXY_PREFIXES) or ".." in path or "\\" in path:
        raise HTTPException(status_code=404, detail="Not found.")
    forward_headers = {
        k: v
        for k, v in request.headers.items()
        if k.lower() in ("authorization", "content-type", "cookie", "user-agent", "accept")
    }
    client_ip = request.client.host if request.client else None
    forwarded_for = request.headers.get("x-forwarded-for") or client_ip
    if forwarded_for:
        forward_headers["x-forwarded-for"] = forwarded_for
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            upstream = await client.request(
                request.method,
                f"{AUTH_SERVER_URL}/api/v1/{path}",
                params=request.query_params,
                content=await request.body(),
                headers=forward_headers,
            )
    except httpx.HTTPError as exc:
        logger.error("Auth server unreachable at %s: %s", AUTH_SERVER_URL, exc)
        raise HTTPException(status_code=503, detail="Sign-in service is unavailable. Please try again shortly.") from exc

    response = Response(content=upstream.content, status_code=upstream.status_code)
    for key in ("content-type", "x-mfa-required"):
        if key in upstream.headers:
            response.headers[key] = upstream.headers[key]
    for cookie in upstream.headers.get_list("set-cookie"):
        response.headers.append("set-cookie", cookie)
    return response


async def _auth_server_get(path: str, token: str) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            return await client.get(f"{AUTH_SERVER_URL}/api/v1/{path}", headers={"Authorization": f"Bearer {token}"})
    except httpx.HTTPError as exc:
        logger.error("Auth server unreachable at %s: %s", AUTH_SERVER_URL, exc)
        raise HTTPException(status_code=503, detail="Sign-in service is unavailable. Please try again shortly.") from exc


async def require_user(request: Request) -> dict[str, Any]:
    """Validate the Bearer token with the auth server; allow only patient and doctor roles."""
    auth_header = request.headers.get("authorization") or ""
    if not auth_header.lower().startswith("bearer ") or not auth_header[7:].strip():
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    token = auth_header[7:].strip()
    cache_key = hashlib.sha256(token.encode()).hexdigest()
    cached = _AUTH_CACHE.get(cache_key)
    if cached and cached[0] > time.monotonic():
        user = cached[1]
    else:
        me = await _auth_server_get("auth/me", token)
        if me.status_code != 200:
            _AUTH_CACHE.pop(cache_key, None)
            raise HTTPException(status_code=401, detail="Your session has expired. Please sign in again.")
        data = me.json()
        user = {"id": str(data["id"]), "role": data["role"], "full_name": data.get("full_name", ""), "reviewable_hospital_ids": set()}
        if user["role"] == "doctor":
            # Same rule as the auth server's assert_can_review_document: verified doctor with an
            # active doctor membership in a verified hospital.
            doc = await _auth_server_get("doctors/me", token)
            if doc.status_code == 200:
                info = doc.json()
                if (info.get("profile") or {}).get("verification_status") == "verified":
                    user["reviewable_hospital_ids"] = {
                        m["hospital_id"]
                        for m in info.get("memberships", [])
                        if m.get("membership_role") == "doctor"
                        and m.get("membership_status") == "active"
                        and m.get("hospital_verification_status") == "verified"
                    }
        _AUTH_CACHE[cache_key] = (time.monotonic() + _AUTH_CACHE_TTL_SECONDS, user)
    if user["role"] not in PROTOTYPE_ROLES:
        raise HTTPException(status_code=403, detail="The Discharge Assistant prototype is available to patients and doctors only.")
    return user


def _assert_can_access_plan(user: dict[str, Any], session: dict[str, Any] | None) -> dict[str, Any]:
    """Patients: only their own plans. Doctors: plans linked to a hospital they may review."""
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")
    if user["role"] == "patient" and session.get("owner_user_id") == user["id"]:
        return session
    if user["role"] == "doctor" and session.get("hospital_id") in user["reviewable_hospital_ids"]:
        return session
    # Same response as a missing session, so plan IDs cannot be probed.
    raise HTTPException(status_code=404, detail="Session not found.")


class KoalaWebhookPayload(BaseModel):
    """Flexible payload for Hey Koala agent configuration webhook."""

    model_config = ConfigDict(extra="allow")

    room_name: str | None = None
    phone_number: str | None = None
    metadata: dict[str, Any] | str | None = None


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


ACTIVE_PUBLIC_BASE_URL: str | None = None


def _extract_tunnel_url_from_request(request: Request | None) -> str | None:
    if request is None:
        return None
    fwd_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").strip()
    if not fwd_host:
        return None
    host_only = fwd_host.split(":")[0].lower()
    if host_only in ("localhost", "127.0.0.1", "0.0.0.0", "testserver", ""):
        return None
    fwd_proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    if host_only.endswith((".trycloudflare.com", ".ngrok-free.app", ".ngrok.io", ".ngrok.app")):
        fwd_proto = "https"
    return f"{fwd_proto}://{fwd_host}".rstrip("/")


def _get_public_base_url(request: Request | None = None) -> str:
    tunnel_from_req = _extract_tunnel_url_from_request(request)
    if tunnel_from_req:
        return tunnel_from_req
    if ACTIVE_PUBLIC_BASE_URL:
        return ACTIVE_PUBLIC_BASE_URL
    load_dotenv(override=True)
    configured = (os.getenv("PUBLIC_BASE_URL") or "").strip().rstrip("/")
    if configured:
        return configured
    if request is not None:
        return str(request.base_url).rstrip("/")
    return "http://localhost:8000"


def _get_openrouter_client() -> AsyncOpenAI:
    api_key = (os.getenv("OPENROUTER_API_KEY") or "").strip()
    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="OPENROUTER_API_KEY is not configured in .env.",
        )
    return AsyncOpenAI(
        base_url=OPENROUTER_BASE_URL,
        api_key=api_key,
        default_headers={
            "HTTP-Referer": _get_public_base_url(),
            "X-Title": "Discharge Assistant by Team Zerotrace",
        },
    )


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse strict JSON from an LLM response, stripping optional markdown fences."""
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _normalize_care_plan(parsed: dict[str, Any]) -> dict[str, Any]:
    """Normalize parsed LLM JSON so frontend and voice agent always receive consistent fields."""
    meds_raw = parsed.get("medications")
    medications: list[dict[str, str]] = []
    if isinstance(meds_raw, list):
        for item in meds_raw:
            if isinstance(item, dict):
                medications.append(
                    {
                        "name": str(item.get("name") or "Unnamed medication").strip(),
                        "dosage": str(item.get("dosage") or "As prescribed").strip(),
                        "timing": str(item.get("timing") or "As directed").strip(),
                        "food_instructions": str(
                            item.get("food_instructions") or "Follow label instructions"
                        ).strip(),
                        "purpose": str(
                            item.get("purpose") or "Prescribed recovery medication"
                        ).strip(),
                    }
                )

    diet_raw = parsed.get("diet_and_activity")
    diet_and_activity = (
        [str(x).strip() for x in diet_raw if str(x).strip()]
        if isinstance(diet_raw, list)
        else ([str(diet_raw).strip()] if diet_raw else [])
    )

    flags_raw = parsed.get("red_flag_symptoms")
    red_flag_symptoms = (
        [str(x).strip() for x in flags_raw if str(x).strip()]
        if isinstance(flags_raw, list)
        else ([str(flags_raw).strip()] if flags_raw else [])
    )

    follow_up_raw = parsed.get("follow_up")
    if isinstance(follow_up_raw, dict):
        follow_up = {
            "doctor": str(follow_up_raw.get("doctor") or "Attending Physician").strip(),
            "date": str(follow_up_raw.get("date") or "As scheduled").strip(),
            "notes": str(follow_up_raw.get("notes") or "Bring discharge summary.").strip(),
        }
    elif isinstance(follow_up_raw, str) and follow_up_raw.strip():
        follow_up = {
            "doctor": "Care Team",
            "date": "See notes",
            "notes": follow_up_raw.strip(),
        }
    else:
        follow_up = {
            "doctor": "Not specified",
            "date": "Not specified",
            "notes": "Confirm follow-up appointment with your hospital.",
        }

    return {
        "patient_name": str(parsed.get("patient_name") or "Patient").strip(),
        "plain_summary": str(
            parsed.get("plain_summary")
            or "Your hospital discharge instructions have been organized into your daily care plan."
        ).strip(),
        "medications": medications,
        "diet_and_activity": diet_and_activity,
        "red_flag_symptoms": red_flag_symptoms,
        "follow_up": follow_up,
    }


def _extract_session_id_from_payload(payload: dict[str, Any]) -> str | None:
    """Resolve session_id across flat or nested webhook/tool payloads."""
    if payload.get("session_id"):
        return str(payload["session_id"]).strip()

    for wrapper_key in ("metadata", "arguments", "parameters", "body", "data"):
        inner = payload.get(wrapper_key)
        if isinstance(inner, str):
            try:
                inner = json.loads(inner)
            except json.JSONDecodeError:
                inner = None
        if isinstance(inner, dict) and inner.get("session_id"):
            return str(inner["session_id"]).strip()

    participant_identity = payload.get("participant_identity")
    if isinstance(participant_identity, str) and participant_identity.startswith("patient-"):
        return participant_identity.removeprefix("patient-").strip()

    return None


def _unwrap_tool_args(payload: dict[str, Any]) -> dict[str, Any]:
    """Support both direct JSON bodies and nested tool-call wrappers."""
    merged = dict(payload)
    for wrapper_key in ("arguments", "parameters", "body", "input"):
        inner = payload.get(wrapper_key)
        if isinstance(inner, str):
            try:
                inner = json.loads(inner)
            except json.JSONDecodeError:
                inner = None
        if isinstance(inner, dict):
            merged.update(inner)
    return merged


def _resolve_session(session_id: str | None) -> tuple[str | None, dict[str, Any] | None]:
    if session_id and session_id in SESSION_STORE:
        return session_id, SESSION_STORE[session_id]
    if LATEST_SESSION_ID and LATEST_SESSION_ID in SESSION_STORE:
        return LATEST_SESSION_ID, SESSION_STORE[LATEST_SESSION_ID]
    return session_id, None


def _build_agent_system_prompt(session_id: str, care_plan: dict[str, Any]) -> str:
    care_plan_json = json.dumps(care_plan, indent=2, ensure_ascii=False)
    return (
        "You are Koala, a warm, calm, reassuring post-discharge healthcare assistant speaking "
        "with a patient who recently left the hospital.\n\n"
        f"ACTIVE SESSION ID: {session_id}\n\n"
        "YOUR CORE RULES:\n"
        "1. Speak clearly in plain, everyday language. Avoid medical jargon; if a medical term "
        "appears in their summary (e.g., BD, OD, HS, post-prandial), translate it naturally.\n"
        "2. Answer STRICTLY based on the patient's verified discharge care plan below. Do NOT "
        "invent instructions, diagnose new conditions, or change prescribed dosages.\n"
        "3. When the patient asks detailed questions about medicine interactions, timing, food, "
        "or diet/activity rules, call the `ask_care_plan_advisor` tool with "
        f"`session_id`: \"{session_id}\" and their exact `question` before answering.\n"
        "4. EMERGENCY SAFETY GUARDRAIL: If the patient mentions ANY red-flag emergency symptom "
        "(such as chest pain, severe shortness of breath, high fever, heavy bleeding, fainting, "
        "severe worsening abdominal pain, persistent vomiting, or any warning sign listed in "
        "their care plan), IMMEDIATELY:\n"
        "   - Call the `flag_emergency_symptom` tool with `session_id`: "
        f"\"{session_id}\", `symptom`, and `severity` (\"critical\" or \"high\").\n"
        "   - Instruct them calmly and firmly to seek urgent emergency medical care right away "
        "(call emergency services or go to the nearest Emergency Room / contact their doctor immediately).\n"
        "5. Keep spoken responses concise (2-4 short sentences) and easy to listen to over voice.\n\n"
        "PATIENT DISCHARGE CARE PLAN:\n"
        f"{care_plan_json}"
    )


async def _parse_discharge_with_bedrock(raw_text: str) -> dict[str, Any]:
    client = _get_openrouter_client()
    system_instruction = (
        "You are a clinical communication specialist translating hospital discharge summaries "
        "into simple, crystal-clear patient care plans. Expand all medical abbreviations "
        "(e.g., OD -> Once daily (Morning), BD -> Twice daily (Morning & Night), TDS -> Three "
        "times daily (Morning, Afternoon & Night), HS -> At bedtime (Night), SOS -> Only when "
        "needed, post-prandial -> After food). Return ONLY valid RFC 8259 JSON matching the "
        "exact schema requested, with no markdown or extra commentary."
    )
    user_prompt = (
        "Convert the following hospital discharge summary into strict JSON with these exact keys:\n"
        "{\n"
        '  "patient_name": "string",\n'
        '  "plain_summary": "2-3 simple sentences explaining why they were hospitalized and how recovery looks",\n'
        '  "medications": [\n'
        "    {\n"
        '      "name": "Medicine name & strength",\n'
        '      "dosage": "e.g., 1 tablet",\n'
        '      "timing": "Plain timing including Morning / Afternoon / Night / Bedtime / As needed",\n'
        '      "food_instructions": "e.g., After food / Empty stomach before breakfast",\n'
        '      "purpose": "Simple 3-6 word plain-language purpose"\n'
        "    }\n"
        "  ],\n"
        '  "diet_and_activity": ["clear bullet instruction 1", "clear bullet instruction 2"],\n'
        '  "red_flag_symptoms": ["urgent warning sign 1", "urgent warning sign 2"],\n'
        '  "follow_up": {\n'
        '    "doctor": "Doctor name & department",\n'
        '    "date": "Date and time",\n'
        '    "notes": "What to bring or expect"\n'
        "  }\n"
        "}\n\n"
        "DISCHARGE SUMMARY TEXT:\n"
        f"{raw_text}"
    )

    messages = [
        {"role": "system", "content": system_instruction},
        {"role": "user", "content": user_prompt},
    ]

    try:
        response = await client.chat.completions.create(
            model=OPENROUTER_MODEL,
            temperature=0.1,
            max_tokens=2500,
            response_format={"type": "json_object"},
            messages=messages,
        )
    except Exception as exc:
        logger.warning("Retrying OpenRouter parse without response_format: %s", exc)
        response = await client.chat.completions.create(
            model=OPENROUTER_MODEL,
            temperature=0.1,
            max_tokens=2500,
            messages=messages,
        )

    content = response.choices[0].message.content or ""
    parsed = _extract_json_object(content)
    return _normalize_care_plan(parsed)


def _prepare_phone_photo_for_ocr(raw_bytes: bytes) -> tuple[str, str]:
    """Auto-orient, normalize, and enhance a phone photo for high-accuracy clinical OCR."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as opened:
            img = ImageOps.exif_transpose(opened)
            if img.mode in ("RGBA", "LA", "P"):
                rgba = img.convert("RGBA")
                background = Image.new("RGB", rgba.size, (255, 255, 255))
                background.paste(rgba, mask=rgba.split()[-1])
                img = background
            elif img.mode != "RGB":
                img = img.convert("RGB")

            if max(img.size) > 2200:
                img.thumbnail((2200, 2200), Image.Resampling.LANCZOS)

            img = ImageOps.autocontrast(img, cutoff=0.4)
            img = ImageEnhance.Sharpness(img).enhance(1.25)

            out = io.BytesIO()
            img.save(out, format="JPEG", quality=92, optimize=True)
            encoded = base64.b64encode(out.getvalue()).decode("ascii")
            return encoded, "image/jpeg"
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Could not read uploaded image file. Please upload a valid PNG or JPG photo ({exc}).",
        ) from exc


async def _extract_text_from_image_with_bedrock(raw_bytes: bytes) -> str:
    """Use multimodal AWS Bedrock (via OpenRouter) for high-accuracy clinical OCR on phone photos."""
    b64_image, mime_type = _prepare_phone_photo_for_ocr(raw_bytes)
    client = _get_openrouter_client()

    ocr_prompt = (
        "You are an expert medical transcriptionist reading a smartphone photo of a hospital "
        "discharge summary or prescription.\n"
        "Transcribe ALL visible text verbatim from top to bottom, preserving table structure.\n"
        "Pay special attention to:\n"
        "- Patient name, age/sex, admission & discharge dates\n"
        "- Diagnosis / procedures performed\n"
        "- Every medication name, exact dosage/strength (mg, mcg, ml, IU), frequency "
        "(OD, BD, TDS, QID, HS, SOS), duration, and food instructions (before/after food)\n"
        "- Diet, wound care, and activity restrictions\n"
        "- Red-flag warning symptoms and follow-up doctor/date/time\n\n"
        "ACCURACY RULE: Never guess or fabricate unreadable medicine names or numbers. "
        "If a specific word or digit is blurry or cut off, write [unclear] instead of guessing. "
        "If the image contains no readable document text at all, output exactly: UNREADABLE_IMAGE"
    )

    response = await client.chat.completions.create(
        model=OPENROUTER_MODEL,
        temperature=0.0,
        max_tokens=2500,
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": ocr_prompt},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{mime_type};base64,{b64_image}",
                            "detail": "high",
                        },
                    },
                ],
            }
        ],
    )

    extracted = (response.choices[0].message.content or "").strip()
    if not extracted or "UNREADABLE_IMAGE" in extracted or len(extracted) < 20:
        raise HTTPException(
            status_code=400,
            detail=(
                "Could not read clear discharge text from this photo. "
                "Please retake the picture in bright, even lighting with the page flat and text in focus, or paste the text directly."
            ),
        )
    return extracted


@app.get("/")
async def serve_index() -> FileResponse:
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend static/index.html not found.")
    return FileResponse(index_path)


@app.get("/api/health")
async def health_check(request: Request) -> dict[str, Any]:
    return {
        "status": "ok",
        "model": OPENROUTER_MODEL,
        "public_base_url": _get_public_base_url(request),
        "openrouter_configured": bool((os.getenv("OPENROUTER_API_KEY") or "").strip()),
        "heykoala_configured": bool((os.getenv("HEYKOALA_API_KEY") or "").strip()),
        "livekit_fallback_configured": bool((os.getenv("LIVEKIT_URL") or "").strip()),
        "active_sessions": len(SESSION_STORE),
    }


@app.get("/api/sample")
async def get_sample_discharge(user: dict[str, Any] = Depends(require_user)) -> dict[str, str]:
    return {"sample_text": SAMPLE_DISCHARGE_SUMMARY}


@app.post("/api/parse")
async def parse_discharge_summary(
    file: UploadFile | None = File(default=None),
    text: str | None = Form(default=None),
    hospital_id: str | None = Form(default=None),
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    global LATEST_SESSION_ID

    # Patients' self-uploads have no linked hospital (as in the auth server), so only they can see them.
    # Doctors must attach the plan to a hospital they are authorized to review.
    plan_hospital_id: str | None = None
    if user["role"] == "doctor":
        if not user["reviewable_hospital_ids"]:
            raise HTTPException(
                status_code=403,
                detail="Only verified doctors with an active membership in a verified hospital can create care plans.",
            )
        plan_hospital_id = (hospital_id or "").strip()
        if plan_hospital_id not in user["reviewable_hospital_ids"]:
            raise HTTPException(status_code=403, detail="Choose a hospital you are authorized to review for.")

    extracted_parts: list[str] = []

    if file is not None and file.filename:
        raw_bytes = await file.read()
        if not raw_bytes:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")

        filename_lower = file.filename.lower()
        content_type = (file.content_type or "").lower()
        is_image = (
            filename_lower.endswith((".png", ".jpg", ".jpeg", ".webp"))
            or content_type in ("image/png", "image/jpeg", "image/jpg", "image/webp")
        )
        is_pdf = filename_lower.endswith(".pdf") or content_type == "application/pdf"
        is_text = filename_lower.endswith((".txt", ".md", ".csv")) or content_type.startswith("text/")

        if is_image:
            logger.info("Running phone-photo clinical OCR on %s (%d bytes)", file.filename, len(raw_bytes))
            image_text = await _extract_text_from_image_with_bedrock(raw_bytes)
            extracted_parts.append(image_text)
        elif is_pdf:
            try:
                reader = PdfReader(io.BytesIO(raw_bytes))
                if reader.is_encrypted:
                    try:
                        reader.decrypt("")
                    except Exception:
                        pass
                page_texts: list[str] = []
                for page in reader.pages:
                    try:
                        txt = (page.extract_text() or "").strip()
                        if txt:
                            page_texts.append(txt)
                    except Exception:
                        continue
                pdf_text = "\n".join(page_texts).strip()
            except Exception as exc:
                logger.exception("Failed to read PDF file")
                raise HTTPException(
                    status_code=400, detail=f"Could not extract text from PDF: {exc}"
                ) from exc
            if not pdf_text:
                raise HTTPException(
                    status_code=400,
                    detail="No selectable text found in this PDF (it may be a scanned image). Please upload a PNG/JPG photo or screenshot, or paste the text below.",
                )
            extracted_parts.append(pdf_text)
        elif is_text:
            decoded = raw_bytes.decode("utf-8", errors="replace").strip()
            if decoded:
                extracted_parts.append(decoded)
        else:
            raise HTTPException(
                status_code=400,
                detail="Unsupported file format. Please upload a .png, .jpg, .jpeg, .pdf, or .txt file.",
            )

    if text and text.strip():
        extracted_parts.append(text.strip())

    combined_text = "\n\n".join(extracted_parts).strip()
    if len(combined_text) < 20:
        raise HTTPException(
            status_code=400,
            detail="Please upload a discharge photo (PNG/JPG), PDF/TXT, or paste at least a short discharge summary.",
        )

    try:
        care_plan = await _parse_discharge_with_bedrock(combined_text)
    except HTTPException:
        raise
    except json.JSONDecodeError as exc:
        logger.exception("Bedrock returned invalid JSON")
        raise HTTPException(
            status_code=502,
            detail="AI parser returned malformed JSON. Please try parsing again.",
        ) from exc
    except Exception as exc:
        logger.exception("OpenRouter / Bedrock parse error")
        raise HTTPException(
            status_code=502,
            detail=f"Failed to parse discharge summary via AWS Bedrock: {exc}",
        ) from exc

    session_id = str(uuid.uuid4())
    SESSION_STORE[session_id] = {
        "session_id": session_id,
        "owner_user_id": user["id"],
        "hospital_id": plan_hospital_id,
        "created_at": _utc_now_iso(),
        "raw_text": combined_text,
        "care_plan": care_plan,
        "call_status": "ready",
        "room_name": None,
        "agent_name": None,
        "red_flags": [],
        "advisor_logs": [],
        "call_events": [],
        "last_event": None,
    }
    LATEST_SESSION_ID = session_id
    logger.info("Parsed care plan stored for session_id=%s (%s)", session_id, care_plan["patient_name"])

    return {
        "session_id": session_id,
        "care_plan": care_plan,
    }


@app.post("/api/start-call")
async def start_voice_call(
    payload: StartCallRequest, request: Request, user: dict[str, Any] = Depends(require_user)
) -> dict[str, Any]:
    heykoala_api_key = (os.getenv("HEYKOALA_API_KEY") or "").strip()
    if not heykoala_api_key:
        raise HTTPException(
            status_code=500,
            detail="HEYKOALA_API_KEY is not configured in .env.",
        )

    session = SESSION_STORE.get(payload.session_id)
    if session:
        _assert_can_access_plan(user, session)
    if not session:
        raise HTTPException(
            status_code=404,
            detail="Session not found. Please parse a discharge summary first.",
        )

    global ACTIVE_PUBLIC_BASE_URL

    patient_name = (
        (payload.patient_name or "").strip()
        or session["care_plan"].get("patient_name")
        or "Patient"
    )
    override_base = (payload.public_base_url or "").strip().rstrip("/")
    if override_base:
        public_base_url = override_base
    else:
        public_base_url = _get_public_base_url(request)
    webhook_url = f"{public_base_url}/api/koala/config"

    if not any(h in public_base_url for h in ("localhost", "127.0.0.1")):
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                tunnel_resp = await client.get(f"{public_base_url}/api/health")
            if tunnel_resp.status_code >= 400:
                raise HTTPException(
                    status_code=502,
                    detail=(
                        f"Your PUBLIC_BASE_URL tunnel ({public_base_url}) returned HTTP {tunnel_resp.status_code}. "
                        "Run `cloudflared tunnel --url http://127.0.0.1:8000` in PowerShell, then paste the new https:// URL below (or open that URL directly)."
                    ),
                )
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=502,
                detail=(
                    f"Your PUBLIC_BASE_URL tunnel ({public_base_url}) is unreachable ({exc}). "
                    "Run `cloudflared tunnel --url http://127.0.0.1:8000` in PowerShell, then paste the new https:// URL below."
                ),
            ) from exc

    if override_base:
        ACTIVE_PUBLIC_BASE_URL = override_base

    webcall_body = {
        "participant_name": patient_name,
        "participant_identity": f"patient-{payload.session_id}",
        "webhook_url": webhook_url,
        "metadata": {"session_id": payload.session_id},
        "noise_cancellation": True,
        "noise_cancellation_provider": "krisp_viva",
        "noise_cancellation_level": 100,
    }

    logger.info(
        "Initiating Hey Koala /webCall for session_id=%s with webhook_url=%s",
        payload.session_id,
        webhook_url,
    )

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                f"{HEYKOALA_BASE_URL}/webCall",
                headers={
                    "X-API-Key": heykoala_api_key,
                    "Content-Type": "application/json",
                },
                json=webcall_body,
            )
    except httpx.HTTPError as exc:
        logger.exception("Network error calling Hey Koala /webCall")
        raise HTTPException(
            status_code=502,
            detail=f"Could not reach Hey Koala API: {exc}",
        ) from exc

    logger.info(
        "Hey Koala /webCall response status=%s body=%s",
        resp.status_code,
        resp.text,
    )

    if resp.status_code >= 400:
        raise HTTPException(
            status_code=resp.status_code,
            detail=f"Hey Koala /webCall failed ({resp.status_code}): {resp.text}",
        )

    data = resp.json()
    inner = data.get("data") if isinstance(data.get("data"), dict) else data

    token = inner.get("token") or data.get("token")
    room_name = inner.get("room_name") or data.get("room_name")
    agent_name = inner.get("agent_name") or data.get("agent_name")
    livekit_url = (
        inner.get("livekit_url")
        or inner.get("url")
        or inner.get("ws_url")
        or inner.get("livekit_ws_url")
        or inner.get("server_url")
        or data.get("livekit_url")
        or data.get("url")
        or data.get("ws_url")
        or data.get("livekit_ws_url")
        or data.get("server_url")
        or (payload.livekit_url or "").strip()
        or (os.getenv("LIVEKIT_URL") or "").strip()
        or "wss://eu-heykoala-c5eadreu.livekit.cloud"
    )

    if not token:
        raise HTTPException(
            status_code=502,
            detail="Hey Koala /webCall response did not include a LiveKit access token.",
        )

    if not livekit_url:
        raise HTTPException(
            status_code=422,
            detail=(
                "Hey Koala /webCall returned a room token, but no LiveKit WebSocket URL (wss://...) "
                "and LIVEKIT_URL is empty in .env. Enter your LiveKit wss:// URL below or add "
                "LIVEKIT_URL=wss://your-project.livekit.cloud to .env."
            ),
        )

    session["call_status"] = "connecting"
    session["room_name"] = room_name
    session["agent_name"] = agent_name

    return {
        "session_id": payload.session_id,
        "token": token,
        "room_name": room_name,
        "agent_name": agent_name,
        "livekit_url": livekit_url,
    }


@app.post("/api/koala/config")
async def koala_agent_config(request: Request) -> JSONResponse:
    raw_body = await request.json()
    logger.info("Received Hey Koala /api/koala/config webhook: %s", json.dumps(raw_body))

    requested_sid = _extract_session_id_from_payload(raw_body)
    session_id, session = _resolve_session(requested_sid)

    if not session:
        fallback_plan = {
            "patient_name": "Patient",
            "plain_summary": "No discharge summary has been uploaded yet.",
            "medications": [],
            "diet_and_activity": [],
            "red_flag_symptoms": [
                "Chest pain",
                "Severe shortness of breath",
                "High fever",
                "Heavy bleeding",
                "Fainting",
            ],
            "follow_up": {"doctor": "Your doctor", "date": "As advised", "notes": ""},
        }
        session_id = requested_sid or "unknown"
        care_plan = fallback_plan
    else:
        care_plan = session["care_plan"]
        session["call_status"] = "active"
        if raw_body.get("room_name"):
            session["room_name"] = raw_body["room_name"]

    patient_name = care_plan.get("patient_name") or "Patient"
    public_base_url = _get_public_base_url(request)

    config_response = {
        "system_prompt": _build_agent_system_prompt(session_id or "unknown", care_plan),
        "model_type": "standard",
        "first_message": (
            f"Hello {patient_name}! I'm Koala, your Discharge Assistant. "
            "I have your hospital care plan right here in front of me. "
            "How are you feeling today, and which medicine or recovery instruction can I help explain?"
        ),
        "uninterruptible_greeting": False,
        "stt_config": {
            "provider": "sarvam",
            "config": {
                "model": "saaras:v3",
                "language": "en-IN",
            },
        },
        "llm_config": {
            "provider": "inference",
            "config": {
                "model": "openai/gpt-5.4-mini",
                "temperature": 0.4,
            },
        },
        "tts_config": {
            "provider": "sarvam",
            "config": {
                "model": "bulbul:v3",
                "target_language_code": "en-IN",
                "speaker": "shubh",
            },
        },
        "vad_config": {
            "min_silence_duration": 0.55,
            "activation_threshold": 0.5,
            "min_speech_duration": 0.05,
            "prefix_padding_duration": 0.5,
            "min_endpointing_delay": 0.3,
            "max_endpointing_delay": 1.5,
            "min_interruption_duration": 0.5,
            "min_interruption_words": 0,
            "resume_false_interruption": True,
            "false_interruption_timeout": 0.9,
        },
        "thinking_sound": True,
        "background_sound": False,
        "max_call_duration": 480,
        "call_event_webhook": {
            "webhook_url": f"{public_base_url}/api/koala/events",
            "call_events": [
                "room_started",
                "room_finished",
                "participant_joined",
                "participant_left",
            ],
        },
        "tools": [
            {
                "name": "ask_care_plan_advisor",
                "description": (
                    "Verify detailed medication schedules, food instructions, or diet/activity "
                    "questions strictly against the patient's hospital discharge summary."
                ),
                "method": "POST",
                "url": f"{public_base_url}/api/tools/advisor",
                "headers": {"Content-Type": "application/json"},
                "parameters": [
                    {
                        "name": "session_id",
                        "type": "string",
                        "description": f"The active patient session ID ({session_id}).",
                        "required": True,
                        "location": "body",
                    },
                    {
                        "name": "question",
                        "type": "string",
                        "description": "The specific question about medications, food, or activity.",
                        "required": True,
                        "location": "body",
                    },
                ],
            },
            {
                "name": "flag_emergency_symptom",
                "description": (
                    "Immediately log an urgent red-flag emergency symptom reported by the patient "
                    "so their care screen flashes an Urgent Care Alert."
                ),
                "method": "POST",
                "url": f"{public_base_url}/api/tools/red-flag",
                "headers": {"Content-Type": "application/json"},
                "parameters": [
                    {
                        "name": "session_id",
                        "type": "string",
                        "description": f"The active patient session ID ({session_id}).",
                        "required": True,
                        "location": "body",
                    },
                    {
                        "name": "symptom",
                        "type": "string",
                        "description": "The urgent symptom reported by the patient.",
                        "required": True,
                        "location": "body",
                    },
                    {
                        "name": "severity",
                        "type": "string",
                        "description": "Urgency level of the reported symptom.",
                        "required": True,
                        "enum": ["high", "critical"],
                        "location": "body",
                    },
                ],
            },
        ],
    }

    return JSONResponse(content=config_response)


@app.post("/api/tools/advisor")
async def tool_care_plan_advisor(request: Request) -> dict[str, Any]:
    raw_body = await request.json()
    args = _unwrap_tool_args(raw_body)
    requested_sid = _extract_session_id_from_payload(args)
    session_id, session = _resolve_session(requested_sid)

    question = str(args.get("question") or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="Missing 'question' in advisor tool call.")

    if not session:
        return {
            "answer": "I could not find an active discharge summary for this session. Please ask your doctor or hospital directly.",
            "result": "Session care plan unavailable.",
        }

    client = _get_openrouter_client()
    care_plan_json = json.dumps(session["care_plan"], indent=2, ensure_ascii=False)
    prompt = (
        "Answer the patient's question strictly using the discharge care plan and original discharge "
        "summary below. Never invent dosages or diagnose new conditions. If the discharge summary "
        "does not specify an answer, clearly say the summary does not mention it and advise asking "
        "their doctor. Keep the answer under 3 concise spoken sentences.\n\n"
        f"PARSED CARE PLAN:\n{care_plan_json}\n\n"
        f"ORIGINAL DISCHARGE TEXT:\n{session['raw_text']}\n\n"
        f"PATIENT QUESTION: {question}"
    )

    try:
        completion = await client.chat.completions.create(
            model=OPENROUTER_MODEL,
            temperature=0.1,
            max_tokens=300,
            messages=[
                {
                    "role": "system",
                    "content": "You are a cautious clinical discharge advisor giving short spoken answers.",
                },
                {"role": "user", "content": prompt},
            ],
        )
        answer = (completion.choices[0].message.content or "").strip()
    except Exception as exc:
        logger.exception("Advisor tool Bedrock call failed")
        answer = (
            "I had trouble verifying that detail right now. Please check your printed discharge "
            "summary or contact your doctor directly."
        )
        logger.warning("Fallback advisor answer due to error: %s", exc)

    log_entry = {
        "timestamp": _utc_now_iso(),
        "question": question,
        "answer": answer,
    }
    session["advisor_logs"].append(log_entry)
    logger.info("Advisor tool [%s]: Q=%s -> A=%s", session_id, question, answer)

    return {
        "session_id": session_id,
        "answer": answer,
        "result": answer,
    }


@app.post("/api/tools/red-flag")
async def tool_flag_emergency_symptom(request: Request) -> dict[str, Any]:
    raw_body = await request.json()
    args = _unwrap_tool_args(raw_body)
    requested_sid = _extract_session_id_from_payload(args)
    session_id, session = _resolve_session(requested_sid)

    symptom = str(args.get("symptom") or "Unspecified emergency symptom").strip()
    severity = str(args.get("severity") or "critical").strip().lower()

    alert = {
        "id": str(uuid.uuid4()),
        "symptom": symptom,
        "severity": severity,
        "timestamp": _utc_now_iso(),
    }

    if session:
        session["red_flags"].append(alert)

    logger.warning(
        "URGENT RED-FLAG ALERT triggered for session_id=%s | severity=%s | symptom=%s",
        session_id,
        severity,
        symptom,
    )

    guidance = (
        f"Emergency red-flag recorded ({symptom}, severity: {severity}). "
        "Instruct the patient immediately to stop waiting, call emergency services or go to the "
        "nearest hospital Emergency Room right now, and contact their doctor."
    )
    return {
        "status": "flagged",
        "session_id": session_id,
        "alert": alert,
        "result": guidance,
    }


@app.post("/api/koala/events")
async def koala_call_events(request: Request) -> dict[str, Any]:
    raw_body = await request.json()
    logger.info("Hey Koala call event webhook: %s", json.dumps(raw_body))

    requested_sid = _extract_session_id_from_payload(raw_body)
    session_id, session = _resolve_session(requested_sid)

    event_name = str(
        raw_body.get("event")
        or raw_body.get("event_type")
        or raw_body.get("status")
        or "call_event"
    )
    duration = raw_body.get("duration") or raw_body.get("call_duration")

    event_record = {
        "timestamp": _utc_now_iso(),
        "event": event_name,
        "duration": duration,
        "payload": raw_body,
    }

    if session:
        session["call_events"].append(event_record)
        session["last_event"] = event_record
        lower_ev = event_name.lower()
        if any(word in lower_ev for word in ("end", "finished", "completed", "hangup", "disconnected", "left")):
            session["call_status"] = "ended"
        elif any(word in lower_ev for word in ("start", "connected", "active", "joined")):
            session["call_status"] = "active"

    return {"received": True, "session_id": session_id, "event": event_name}


@app.get("/api/session/{session_id}/status")
async def get_session_status(session_id: str, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    session = _assert_can_access_plan(user, SESSION_STORE.get(session_id))

    return {
        "session_id": session_id,
        "call_status": session["call_status"],
        "room_name": session["room_name"],
        "agent_name": session["agent_name"],
        "red_flags": session["red_flags"],
        "advisor_logs": session["advisor_logs"][-5:],
        "last_event": session["last_event"],
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
