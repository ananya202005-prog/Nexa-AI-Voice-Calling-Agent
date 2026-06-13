import os
from dotenv import load_dotenv
import google.generativeai as genai
from openai import OpenAI
from tavily import TavilyClient

load_dotenv()

# ── NVIDIA ─────────────────────────────────────────
nvidia_client = OpenAI(
    base_url="https://integrate.api.nvidia.com/v1",
    api_key=os.getenv("NVIDIA_API_KEY")
)

# ── Gemini ─────────────────────────────────────────
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
genai.configure(api_key=GEMINI_API_KEY)
gemini_model = genai.GenerativeModel("gemini-flash-latest")

# ── Tavily ─────────────────────────────────────────
tavily_client = TavilyClient(api_key=os.getenv("TAVILY_API_KEY"))