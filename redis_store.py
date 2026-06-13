import os
import json
import logging
from typing import Optional, Any
import redis
# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("redis_store")

# Redis configuration from environment variables
REDIS_HOST = os.getenv("REDIS_HOST", "localhost").strip()
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379").strip())
REDIS_DB = int(os.getenv("REDIS_DB", "0").strip())
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "").strip() or None
REDIS_ENABLED = os.getenv("REDIS_ENABLED", "true").lower() in ("true", "1", "yes")

# Local in-memory fallback stores (used if Redis is disabled or unavailable)
_fallback_conversation_memory = {}
_fallback_conversation_turns = {}
_fallback_call_company_map = {}
_fallback_website_cache = {}
_fallback_context_cache = {}
_fallback_sessions = {}

# Initialize Redis client connection
redis_client = None
is_redis_active = False

if REDIS_ENABLED:
    try:
        logger.info(f"Connecting to Redis at {REDIS_HOST}:{REDIS_PORT}, DB: {REDIS_DB}...")
        redis_client = redis.Redis(
            host=REDIS_HOST,
            port=REDIS_PORT,
            db=REDIS_DB,
            password=REDIS_PASSWORD,
            socket_timeout=2.0,
            socket_connect_timeout=2.0,
            decode_responses=True # Automatically decodes Redis bytes to python strings
        )
        # Perform health check ping
        redis_client.ping()
        is_redis_active = True
        logger.info("Successfully connected to Redis. Redis-backed state store is ACTIVE.")
    except Exception as e:
        logger.warning(
            f"Failed to connect to Redis: {e}. Falling back to local in-memory storage. "
            "Note: Horizontal scaling (load balancing) state sharing will be limited to this instance."
        )
        is_redis_active = False
else:
    logger.info("Redis is explicitly disabled via REDIS_ENABLED=false. Using local in-memory storage.")
    is_redis_active = False


# ── TTL Constants ────────────────────────────────────────────────────────────
CONVERSATION_TTL = 86400      # 24 hours in seconds
CALL_MAP_TTL     = 86400      # 24 hours in seconds
SESSION_TTL      = 604800     # 7 days in seconds
CACHE_TTL        = 2592000    # 30 days in seconds


# ── Helper for fallback logging ──────────────────────────────────────────────
def _log_fallback_warning(operation: str):
    # Log fallback warnings silently or at debug level so we don't spam logs
    pass


# ── Conversation Memory (raw string of dialogue context) ─────────────────────
def get_conversation_memory(call_sid: str) -> str:
    if is_redis_active:
        try:
            val = redis_client.get(f"nexa:conv_memory:{call_sid}")
            return val if val is not None else ""
        except Exception as e:
            logger.error(f"Redis get_conversation_memory error: {e}")
            
    return _fallback_conversation_memory.get(call_sid, "")

def set_conversation_memory(call_sid: str, text: str):
    if is_redis_active:
        try:
            redis_client.set(f"nexa:conv_memory:{call_sid}", text, ex=CONVERSATION_TTL)
            return
        except Exception as e:
            logger.error(f"Redis set_conversation_memory error: {e}")
            
    _fallback_conversation_memory[call_sid] = text

def delete_conversation_memory(call_sid: str):
    if is_redis_active:
        try:
            redis_client.delete(f"nexa:conv_memory:{call_sid}")
            return
        except Exception as e:
            logger.error(f"Redis delete_conversation_memory error: {e}")
            
    _fallback_conversation_memory.pop(call_sid, None)


# ── Conversation Turns (list of turn dictionaries) ───────────────────────────
def get_conversation_turns(call_sid: str) -> list:
    if is_redis_active:
        try:
            val = redis_client.get(f"nexa:conv_turns:{call_sid}")
            if val:
                return json.loads(val)
        except Exception as e:
            logger.error(f"Redis get_conversation_turns error: {e}")
            
    return _fallback_conversation_turns.get(call_sid, [])

def set_conversation_turns(call_sid: str, turns: list):
    if is_redis_active:
        try:
            redis_client.set(f"nexa:conv_turns:{call_sid}", json.dumps(turns), ex=CONVERSATION_TTL)
            return
        except Exception as e:
            logger.error(f"Redis set_conversation_turns error: {e}")
            
    _fallback_conversation_turns[call_sid] = turns

def delete_conversation_turns(call_sid: str):
    if is_redis_active:
        try:
            redis_client.delete(f"nexa:conv_turns:{call_sid}")
            return
        except Exception as e:
            logger.error(f"Redis delete_conversation_turns error: {e}")
            
    _fallback_conversation_turns.pop(call_sid, None)


# ── Call-Company Map (information about active call's company details) ────────
def get_call_company_map(call_sid: str) -> Optional[dict]:
    if is_redis_active:
        try:
            val = redis_client.get(f"nexa:call_company:{call_sid}")
            if val:
                return json.loads(val)
        except Exception as e:
            logger.error(f"Redis get_call_company_map error: {e}")
            
    return _fallback_call_company_map.get(call_sid)

def set_call_company_map(call_sid: str, data: dict):
    if is_redis_active:
        try:
            redis_client.set(f"nexa:call_company:{call_sid}", json.dumps(data), ex=CALL_MAP_TTL)
            return
        except Exception as e:
            logger.error(f"Redis set_call_company_map error: {e}")
            
    _fallback_call_company_map[call_sid] = data

def delete_call_company_map(call_sid: str):
    if is_redis_active:
        try:
            redis_client.delete(f"nexa:call_company:{call_sid}")
            return
        except Exception as e:
            logger.error(f"Redis delete_call_company_map error: {e}")
            
    _fallback_call_company_map.pop(call_sid, None)


# ── Website Cache (mapping of company lower-case names to website URLs) ──────
def get_website_cache(company_key: str) -> Optional[str]:
    if is_redis_active:
        try:
            return redis_client.hget("nexa:website_cache", company_key)
        except Exception as e:
            logger.error(f"Redis get_website_cache error: {e}")
            
    return _fallback_website_cache.get(company_key)

def set_website_cache(company_key: str, url: str):
    if is_redis_active:
        try:
            redis_client.hset("nexa:website_cache", company_key, url)
            # Optionally expire cache key if it was newly created
            redis_client.expire("nexa:website_cache", CACHE_TTL)
            return
        except Exception as e:
            logger.error(f"Redis set_website_cache error: {e}")
            
    _fallback_website_cache[company_key] = url


# ── Context Cache (retrieved context matching company + query) ───────────────
def get_context_cache(context_key: str) -> Optional[str]:
    if is_redis_active:
        try:
            return redis_client.hget("nexa:context_cache", context_key)
        except Exception as e:
            logger.error(f"Redis get_context_cache error: {e}")
            
    return _fallback_context_cache.get(context_key)

def set_context_cache(context_key: str, val: str):
    if is_redis_active:
        try:
            redis_client.hset("nexa:context_cache", context_key, val)
            redis_client.expire("nexa:context_cache", CACHE_TTL)
            return
        except Exception as e:
            logger.error(f"Redis set_context_cache error: {e}")
            
    _fallback_context_cache[context_key] = val

def get_all_context_cache_keys() -> list:
    if is_redis_active:
        try:
            return redis_client.hkeys("nexa:context_cache")
        except Exception as e:
            logger.error(f"Redis get_all_context_cache_keys error: {e}")
            
    return list(_fallback_context_cache.keys())


# ── Sessions (login tokens and session info) ─────────────────────────────────
def get_session(token: str) -> Optional[dict]:
    if is_redis_active:
        try:
            val = redis_client.get(f"nexa:session:{token}")
            if val:
                return json.loads(val)
        except Exception as e:
            logger.error(f"Redis get_session error: {e}")
            
    return _fallback_sessions.get(token)

def set_session(token: str, data: dict):
    if is_redis_active:
        try:
            redis_client.set(f"nexa:session:{token}", json.dumps(data), ex=SESSION_TTL)
            return
        except Exception as e:
            logger.error(f"Redis set_session error: {e}")
            
    _fallback_sessions[token] = data

def delete_session(token: str):
    if is_redis_active:
        try:
            redis_client.delete(f"nexa:session:{token}")
            return
        except Exception as e:
            logger.error(f"Redis delete_session error: {e}")
            
    _fallback_sessions.pop(token, None)

def set_pending_question(call_sid: str, question: str):
    """Store question while Twilio waits for response"""
    if is_redis_active:
        try:
            redis_client.setex(f"nexa:pending:{call_sid}", 60, question)
            return
        except Exception as e:
            logger.error(f"Redis set_pending_question error: {e}")
    _fallback_conversation_memory[f"pending:{call_sid}"] = question

def get_pending_question(call_sid: str) -> str:
    """Retrieve stored question"""
    if is_redis_active:
        try:
            val = redis_client.get(f"nexa:pending:{call_sid}")
            return val if val else ""
        except Exception as e:
            logger.error(f"Redis get_pending_question error: {e}")
    return _fallback_conversation_memory.get(f"pending:{call_sid}", "")