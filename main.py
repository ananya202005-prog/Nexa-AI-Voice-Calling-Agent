import os, re, uuid, json, unicodedata, asyncio
from datetime import datetime
from fastapi import FastAPI, Request, HTTPException, Header, Response
from fastapi.responses import HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from twilio.rest import Client
from twilio.twiml.voice_response import VoiceResponse
from dotenv import load_dotenv
from pydantic import BaseModel
from typing import Optional
from rag import retrieve_context
from search_agent import find_company_website
from config import nvidia_client, gemini_model
from ai_fallback import get_ai_reply
from search_agent import _exhausted_providers
import redis_store
import database as db

load_dotenv()
app = FastAPI()

from fastapi.responses import JSONResponse
import traceback

@app.exception_handler(Exception)
async def debug_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={
            "error": str(exc),
            "traceback": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        }
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Config ──────────────────────────────────────────────────────────────
TWILIO_ACCOUNT_SID  = os.getenv("TWILIO_ACCOUNT_SID","").strip()
TWILIO_AUTH_TOKEN   = os.getenv("TWILIO_AUTH_TOKEN","").strip()
TWILIO_PHONE_NUMBER = os.getenv("TWILIO_PHONE_NUMBER","").strip()
NGROK_URL           = os.getenv("NGROK_URL","").strip().rstrip("/")
ADMIN_EMAIL         = os.getenv("ADMIN_EMAIL","admin@nexa.ai")
ADMIN_PASSWORD      = os.getenv("ADMIN_PASSWORD","admin123")

client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)

# ── Sessions Store ──────────────────────────────────────────────────────
def make_token(role, email, company_id=None):
    token = str(uuid.uuid4())
    redis_store.set_session(token, {"role": role, "email": email, "company_id": company_id})
    return token

def get_session(authorization: str = ""):
    if authorization.startswith("Bearer "):
        token = authorization[7:]
        return redis_store.get_session(token)
    return None

def require_admin(authorization: str):
    s = get_session(authorization)
    if not s or s["role"] != "admin":
        raise HTTPException(401, "Admin auth required")
    return s

def require_auth(authorization: str):
    s = get_session(authorization)
    if not s:
        raise HTTPException(401, "Authentication required")
    return s

# ── Text helpers ─────────────────────────────────────────────────────────
def clean_ai_text(text):
    text = re.sub(r"\*+", "", text)
    text = text.replace("Assistant:", "").replace("\n", " ")
    return text.strip()

def sanitize_for_twiml(text):
    text = re.sub(r"\*+", "", text)
    text = re.sub(r"#+\s*", "", text)
    text = re.sub(r"\[.*?\]\(.*?\)", "", text)
    text = re.sub(r"`+", "", text)
    text = re.sub(r"-{2,}", "", text)
    text = text.replace("Assistant:", "").replace("\n", " ")
    for ch, rep in {"₹":"rupees","$":"dollars","&":"and","<":"",">":"",'"':""}.items():
        text = text.replace(ch, rep)
    text = unicodedata.normalize("NFKD", text).encode("ascii","ignore").decode("ascii")
    text = " ".join(text.split())
    if len(text) > 500:
        text = text[:500]
        last_period = max(text.rfind("."), text.rfind("!"), text.rfind("?"))
        if last_period > 100:
            text = text[:last_period + 1]
    return text.strip()

def split_context(text: str, max_sentences: int = 3) -> str:
    """Take only the most relevant sentences from context"""
    if not text:
        return ""
    sentences = re.split(r'(?<=[.!?])\s+', text.strip())
    top_sentences = sentences[:max_sentences]
    return " ".join(top_sentences)

def split_reply_for_voice(text: str, max_words: int = 30) -> str:
    """Split reply to max 30 words for voice"""
    if not text:
        return ""
    words = text.split()
    if len(words) <= max_words:
        return text
    truncated = " ".join(words[:max_words])
    last_period = max(
        truncated.rfind("."),
        truncated.rfind("!"),
        truncated.rfind("?")
    )
    if last_period > 10:
        return truncated[:last_period + 1]
    return truncated + "."

def load_prompt(file_name):
    dir_path = os.path.dirname(os.path.realpath(__file__))
    prompt_path = os.path.join(dir_path, "prompts", f"{file_name}.txt")
    with open(prompt_path, "r", encoding="utf-8") as f:
        return f.read().strip()

SYSTEM_MESSAGE = load_prompt("system_prompt")

# ── Startup cache warming ─────────────────────────────────────────────────
POPULAR_COMPANIES = [
    "Amazon", "Google", "Flipkart", "Zomato",
    "Swiggy", "Infosys", "Wipro", "TCS"
]

@app.on_event("startup")
async def warm_cache():
    """Pre-load popular companies on startup"""
    print("Warming cache for popular companies...")
    async def warm_one(company):
        try:
            company_key = company.lower()
            if redis_store.get_website_cache(company_key):
                print(f"Already cached: {company}")
                return
            url = await asyncio.to_thread(find_company_website, company)
            if url:
                redis_store.set_website_cache(company_key, url)
                print(f"Cached: {company} → {url}")
        except Exception as e:
            print(f"Warm cache failed for {company}: {e}")
    await asyncio.gather(*[warm_one(c) for c in POPULAR_COMPANIES])
    print("Cache warming done!")

# ── Company detection ─────────────────────────────────────────────────────
def detect_company_name(user_text):
    if not user_text:
        return "NONE"

    # ── 1. Local Database Match (instant) ─────────
    try:
        companies = db.get_companies()
        cleaned_text = user_text.lower()
        for co in companies:
            if co.get("name"):
                co_name = co["name"]
                if co_name.lower() in cleaned_text:
                    print(f"Company detected locally: {co_name}")
                    return co_name
    except Exception as e:
        print("Local company matching error:", e)

    # ── 2. Quick keyword check before API call ─────
    # Common words that are never company names
    skip_words = {
        "tell", "me", "about", "what", "does", "do",
        "is", "are", "how", "who", "where", "when",
        "the", "a", "an", "and", "or", "for", "of"
    }
    words = [w for w in user_text.lower().split()
             if w not in skip_words and len(w) > 2]
    if not words:
        return "NONE"

    # ── 3. Primary Gemini (fast, short prompt) ─────
    try:
        import google.generativeai as genai
        response = gemini_model.generate_content(
            f"Company name only from: '{user_text}'. Reply ONLY the name or NONE.",
            generation_config={
                "max_output_tokens": 10,  # ← was 20, now 10
                "temperature": 0.1
            },
            request_options={"timeout": 3.0}  # ← was 4, now 3
        )
        result = response.text.strip()
        if result and result.upper() != "NONE":
            return result
    except Exception as e:
        print("Primary company detection error:", e)

    # ── 4. Fallback Gemini ─────────────────────────
    try:
        import google.generativeai as genai
        fallback_model = genai.GenerativeModel("gemini-flash-lite-latest")
        response = fallback_model.generate_content(
            f"Company name only from: '{user_text}'. Reply ONLY the name or NONE.",
            generation_config={
                "max_output_tokens": 10,
                "temperature": 0.1
            },
            request_options={"timeout": 3.0}
        )
        result = response.text.strip()
        if result and result.upper() != "NONE":
            return result
    except Exception as e:
        print("Fallback company detection error:", e)

    return "NONE"

# ── AI response ───────────────────────────────────────────────────────────
async def get_ai_response(call_sid, user_text):
    conv_mem = redis_store.get_conversation_memory(call_sid)
    conv_mem += f"\nUser: {user_text}"
    redis_store.set_conversation_memory(call_sid, conv_mem)

    now_str = datetime.utcnow().strftime("%H:%M:%S")
    turns = redis_store.get_conversation_turns(call_sid)
    turns.append({"role":"customer","text":user_text,"time":now_str})
    redis_store.set_conversation_turns(call_sid, turns)

    comp_map = redis_store.get_call_company_map(call_sid)
    if comp_map:
        company_name = comp_map["name"]
        print("Using cached company:", company_name)
    else:
        company_name = detect_company_name(user_text)
        print("Detected Company:", company_name)

    if company_name.upper() == "NONE":
        reply = "Please tell me which company you want information about."
        turns.append({"role":"ai","text":reply,"time":datetime.utcnow().strftime("%H:%M:%S")})
        redis_store.set_conversation_turns(call_sid, turns)
        return reply

    company_key = company_name.lower()

    cached_url     = redis_store.get_website_cache(company_key)
    context_key    = f"{company_key}:{user_text.lower()}"
    cached_context = redis_store.get_context_cache(context_key)

    if cached_url and cached_context:
        print("Full cache hit!")
        website_url      = cached_url
        relevant_context = cached_context

    elif cached_url and not cached_context:
        print("URL cached, fetching context...")
        website_url      = cached_url
        relevant_context = await asyncio.to_thread(
            retrieve_context, company_name, website_url, user_text
        )
        redis_store.set_context_cache(context_key, relevant_context)

    else:
        print("No cache, running parallel fetch...")
        website_url, relevant_context = await asyncio.gather(
            asyncio.to_thread(find_company_website, company_name),
            asyncio.to_thread(retrieve_context, company_name, "", user_text)
        )
        if website_url:
            redis_store.set_website_cache(company_key, website_url)
        if relevant_context:
            redis_store.set_context_cache(context_key, relevant_context)

    print("Website URL:", website_url)

    if not website_url:
        reply = "Sorry, I could not find the official website for that company."
        turns.append({"role":"ai","text":reply,"time":datetime.utcnow().strftime("%H:%M:%S")})
        redis_store.set_conversation_turns(call_sid, turns)
        return reply

    relevant_context = split_context(relevant_context, max_sentences=3)
    print("Trimmed Context:", relevant_context[:200])

    if not comp_map:
        redis_store.set_call_company_map(call_sid, {"name": company_name, "url": website_url})
        db.update_call(call_sid, {"companyName": company_name})

    prompt = f"""Voice assistant for {company_name}.

INFO: {relevant_context[:200]}

Q: {user_text}

Answer in 1 sentence, max 20 words, plain text only."""

    ai_reply = await asyncio.to_thread(get_ai_reply, prompt)
    ai_reply = await asyncio.to_thread(get_ai_reply, prompt)

    if not ai_reply:
        ai_reply = "Sorry, I could not find that information."

    ai_reply = ai_reply.strip()
    sanitized = sanitize_for_twiml(ai_reply)

    conv_mem = redis_store.get_conversation_memory(call_sid)
    conv_mem += f"\nAI: {sanitized}"
    redis_store.set_conversation_memory(call_sid, conv_mem)

    turns = redis_store.get_conversation_turns(call_sid)
    turns.append({
        "role": "ai",
        "text": sanitized,
        "time": datetime.now().strftime("%H:%M:%S")
    })
    redis_store.set_conversation_turns(call_sid, turns)

    return sanitized

# ── Twilio helpers ────────────────────────────────────────────────────────
async def get_request_data(request):
    if request.method == "GET":
        return request.query_params
    return await request.form()

def add_speech_gather(response, message):
    response.say(
        clean_ai_text(message),
        voice="Polly.Amy",
        language="en-GB"
    )
    response.pause(length=2)
    response.gather(
        input="speech",
        action=f"{NGROK_URL}/process-speech",
        method="POST",
        speech_timeout="3",
        timeout=45,
        enhanced=True,
        speech_model="phone_call",
        language="en-IN"
    )
    response.say("Goodbye.", voice="Polly.Amy", language="en-GB")
    response.hangup()
    return response

#  AUTH ENDPOINTS
class LoginRequest(BaseModel):
    email: str
    password: str

@app.post("/login")
async def login(data: LoginRequest):
    admin = db.get_admin_by_email(data.email)
    if admin and db.verify_password(data.password, admin["password_hash"]):
        token = make_token("admin", data.email)
        return {"token": token, "role": "admin"}
    co = db.get_company_by_email(data.email)
    if co and db.verify_password(data.password, co["password"]):
        token = make_token("company", data.email, co["id"])
        return {"token": token, "role": "company", "company_id": co["id"], "company": co}
    raise HTTPException(401, "Invalid email or password")

@app.post("/logout")
async def logout(authorization: str = Header("")):
    s = get_session(authorization)
    if s:
        token = authorization[7:]
        redis_store.delete_session(token)
    return {"ok": True}

#  COMPANY ENDPOINTS
class CompanyCreate(BaseModel):
    name: str
    email: str
    password: str
    industry: str = ""
    website: str = ""
    phone: str = ""
    logo: str = ""
    description: str = ""
    social: dict = {}

class CompanyUpdate(BaseModel):
    name: Optional[str] = None
    industry: Optional[str] = None
    website: Optional[str] = None
    phone: Optional[str] = None
    logo: Optional[str] = None
    status: Optional[str] = None
    description: Optional[str] = None
    social: Optional[dict] = None

@app.post("/register")
async def register(company: CompanyCreate):
    if db.get_company_by_email(company.email):
        raise HTTPException(400, "Email already registered")
    new_co = {
        "id": str(uuid.uuid4())[:8],
        **company.dict(),
        "status": "active",
        "registeredAt": datetime.utcnow().isoformat() + "Z"
    }
    db.create_company(new_co)
    return new_co

@app.get("/companies")
async def get_companies(authorization: str = Header("")):
    require_admin(authorization)
    return db.get_companies()

@app.get("/companies/{company_id}")
async def get_company(company_id: str, authorization: str = Header("")):
    require_auth(authorization)
    co = db.get_company_by_id(company_id)
    if not co: raise HTTPException(404, "Company not found")
    return co

@app.put("/companies/{company_id}")
async def update_company(company_id: str, data: CompanyUpdate, authorization: str = Header("")):
    require_auth(authorization)
    update_data = {k:v for k,v in data.dict().items() if v is not None}
    success = db.update_company(company_id, update_data)
    if not success:
        raise HTTPException(404, "Company not found")
    return db.get_company_by_id(company_id)

@app.delete("/companies/{company_id}")
async def delete_company(company_id: str, authorization: str = Header("")):
    require_admin(authorization)
    db.delete_company(company_id)
    return {"ok": True}

#  CALL ENDPOINTS

@app.get("/calls")
async def get_calls(authorization: str = Header("")):
    s = require_auth(authorization)
    all_calls = db.get_calls()
    if s["role"] == "admin":
        return all_calls
    return [c for c in all_calls if c.get("companyId") == s["company_id"]]

@app.get("/calls/active")
async def get_active_calls(authorization: str = Header("")):
    s = require_auth(authorization)
    active_calls = db.get_active_calls()
    if s["role"] == "admin":
        return active_calls
    return [c for c in active_calls if c.get("companyId") == s["company_id"]]

class CallUpdate(BaseModel):
    status: Optional[str] = None
    duration: Optional[int] = None

@app.put("/calls/{call_id}")
async def update_call(call_id: str, data: CallUpdate, authorization: str = Header("")):
    require_auth(authorization)
    update_data = {k:v for k,v in data.dict().items() if v is not None}
    success = db.update_call(call_id, update_data)
    if not success:
        raise HTTPException(404, "Call not found")
    return {"ok": True}

#  CONVERSATION ENDPOINTS

@app.get("/conversations")
async def get_conversations(authorization: str = Header("")):
    s = require_auth(authorization)
    all_convs = db.get_conversations()
    if s["role"] == "admin":
        return all_convs
    return [c for c in all_convs if c.get("companyId") == s["company_id"]]

@app.get("/conversations/{call_sid}")
async def get_conversation(call_sid: str, authorization: str = Header("")):
    s = require_auth(authorization)
    conv = db.get_conversation_by_id(call_sid)
    if not conv: raise HTTPException(404, "Conversation not found")
    if s["role"] != "admin" and conv.get("companyId") != s["company_id"]:
        raise HTTPException(403, "Access to this conversation is forbidden")
    return conv

#  HEALTH / PROVIDER

@app.get("/")
async def root():
    return {"status": "server running"}

@app.get("/provider-status")
async def provider_status():
    all_providers = ["tavily","perplexity","exa","youcom"]
    return {
        "working":   [p for p in all_providers if p not in _exhausted_providers],
        "exhausted": list(_exhausted_providers),
        "wikipedia": "always available"
    }

#  TWILIO ENDPOINTS

class CallRequest(BaseModel):
    to_phone_number: str

@app.post("/make-call")
async def make_call(data: CallRequest):
    call = client.calls.create(
        to=data.to_phone_number,
        from_=TWILIO_PHONE_NUMBER,
        url=f"{NGROK_URL}/outgoing-call",
        status_callback=f"{NGROK_URL}/call-status",
        status_callback_event=["completed"]
    )
    db.create_call({
        "id": call.sid, "companyId": "", "companyName": "",
        "caller": data.to_phone_number,
        "startTime": datetime.utcnow().isoformat() + "Z",
        "duration": 0, "status": "active"
    })
    return {"call_sid": call.sid}

@app.api_route("/outgoing-call", methods=["GET","POST"])
async def handle_outgoing_call(request: Request):
    response = VoiceResponse()
    form = await get_request_data(request)
    call_sid = form.get("CallSid", "web-test-call")
    caller   = form.get("From", "Unknown")

    redis_store.set_conversation_memory(call_sid, "")
    redis_store.set_conversation_turns(call_sid, [])

    if not db.get_call_by_id(call_sid):
        db.create_call({
            "id": call_sid, "companyId": "", "companyName": "",
            "caller": caller,
            "startTime": datetime.utcnow().isoformat() + "Z",
            "duration": 0, "status": "active"
        })

    response.say(
        "Hello, this is Nexa. How can I help you today?",
        voice="Polly.Amy",
        language="en-GB"
    )
    response.pause(length=1)
    response.gather(
        input="speech",
        action=f"{NGROK_URL}/process-speech",
        method="POST",
        speech_timeout="3",
        timeout=45,
        enhanced=True,
        speech_model="phone_call",
        language="en-IN"
    )
    response.say("I did not hear anything. Goodbye.",
                 voice="Polly.Amy", language="en-GB")
    response.hangup()

    return Response(content=str(response), media_type="application/xml")

@app.api_route("/process-speech", methods=["POST"])
async def process_speech(request: Request):
    form = await get_request_data(request)
    call_sid  = form.get("CallSid", "web-test-call")
    user_text = form.get("SpeechResult")
    print("USER SAID:", user_text)

    response = VoiceResponse()

    if not user_text:
        response.say(
            "Sorry, I could not hear that. Please repeat.",
            voice="Polly.Amy", language="en-GB"
        )
        response.pause(length=1)
        response.gather(
            input="speech",
            action=f"{NGROK_URL}/process-speech",
            method="POST",
            speech_timeout="3",
            timeout=45,
            enhanced=True,
            speech_model="phone_call",
            language="en-IN"
        )
        return Response(content=str(response), media_type="application/xml")

    # ── Detect company fast ────────────────────────
    company_name = detect_company_name(user_text)

    # ── Respond immediately to keep call alive ─────
    if company_name and company_name.upper() != "NONE":
        holding_message = f"Sure, let me look up {company_name} for you. One moment please."
    else:
        holding_message = "Let me find that information for you. One moment please."

    response.say(holding_message, voice="Polly.Amy", language="en-GB")

    # ── Store question and redirect ────────────────
    redis_store.set_pending_question(call_sid, user_text)
    response.redirect(f"{NGROK_URL}/get-answer", method="POST")

    return Response(content=str(response), media_type="application/xml")


@app.api_route("/get-answer", methods=["GET", "POST"])
async def get_answer(request: Request):
    form = await get_request_data(request)
    call_sid  = form.get("CallSid", "web-test-call")
    user_text = redis_store.get_pending_question(call_sid)

    response = VoiceResponse()

    try:
        ai_reply = await get_ai_response(call_sid, user_text)
        # ── FIX: Split reply to 30 words max ──────
        ai_reply = split_reply_for_voice(ai_reply, max_words=30)
        print("FINAL REPLY:", ai_reply)
    except Exception as e:
        print("GET ANSWER ERROR:", e)
        ai_reply = "Sorry, I had trouble finding that information. Please try again."

    response.say(clean_ai_text(ai_reply), voice="Polly.Amy", language="en-GB")
    response.pause(length=2)
    response.gather(
        input="speech",
        action=f"{NGROK_URL}/process-speech",
        method="POST",
        speech_timeout="3",
        timeout=45,
        enhanced=True,
        speech_model="phone_call",
        language="en-IN"
    )
    response.say("Goodbye.", voice="Polly.Amy", language="en-GB")
    response.hangup()

    return Response(content=str(response), media_type="application/xml")

@app.api_route("/call-status", methods=["GET","POST"])
async def call_status(request: Request):
    form      = await get_request_data(request)
    call_sid  = form.get("CallSid")
    call_stat = form.get("CallStatus")
    print(f"Call {call_sid} status: {call_stat}")

    if call_stat in ["completed","busy","failed","no-answer","canceled"]:
        call_record = db.get_call_by_id(call_sid)
        if call_record:
            status = "completed" if call_stat=="completed" else "failed"
            try:
                start = datetime.fromisoformat(call_record["startTime"].replace("Z",""))
                duration = int((datetime.utcnow()-start).total_seconds())
            except:
                duration = 0
            db.update_call(call_sid, {"status": status, "duration": duration})

        turns = redis_store.get_conversation_turns(call_sid)
        if turns:
            comp    = redis_store.get_call_company_map(call_sid) or {}
            co_name = comp.get("name","")
            companies  = db.get_companies()
            matched_co = next((c for c in companies if c["name"].lower()==co_name.lower()), None)
            co_id      = matched_co["id"] if matched_co else ""
            caller_num = call_record["caller"] if call_record else "Unknown"
            rag_srcs   = [k.split(":")[0] for k in redis_store.get_all_context_cache_keys()[:5]]
            conv_data  = {
                "id": call_sid, "callId": call_sid,
                "companyId": co_id, "companyName": co_name,
                "caller": caller_num,
                "date": datetime.utcnow().isoformat() + "Z",
                "messages": turns, "ragSources": rag_srcs
            }
            db.save_conversation(conv_data)

        redis_store.delete_conversation_memory(call_sid)
        redis_store.delete_conversation_turns(call_sid)
        redis_store.delete_call_company_map(call_sid)

    return {"status": "ok"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)