import os
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse, parse_qs, unquote
from config import nvidia_client, tavily_client
from dotenv import load_dotenv
from scrapper_fallback import scrape_and_retrieve
from config import nvidia_client, tavily_client
from duckduckgo_search import DDGS

load_dotenv()

_exhausted_providers = set()

# TOOLS — functions the agent can call

def tool_search_web(query: str) -> str:
    """Tool 1: Search the web for a query, return top results"""
    try:
        result = tavily_client.search(
            query=query,
            search_depth="basic",
            max_results=5
        )
        results_text = []
        for r in result.get("results", []):
            title = r.get("title", "")
            url = r.get("url", "")
            content = r.get("content", "")[:300]
            results_text.append(f"Title: {title}\nURL: {url}\nContent: {content}")
        return "\n\n".join(results_text) if results_text else "No results found."
    except Exception as e:
        return f"Search failed: {e}"


def tool_get_website_content(url: str) -> str:
    """Tool 2: Get content from a specific URL"""
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
        }
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer"]):
            tag.decompose()
        text = " ".join(soup.get_text(separator=" ", strip=True).split())
        return text[:3000] if len(text) > 100 else "Could not extract content."
    except Exception as e:
        return f"Could not fetch URL: {e}"


def tool_search_company_info(company_name: str, question: str) -> str:
    """Tool 3: Search specifically for company info related to a question"""
    try:
        result = tavily_client.search(
            query=f"{company_name} {question}",
            search_depth="basic",
            max_results=3
        )
        parts = [
            r.get("content", "").strip()
            for r in result.get("results", [])
            if r.get("content")
        ]
        return "\n\n".join(parts)[:3000] if parts else "No information found."
    except Exception as e:
        return f"Company search failed: {e}"


def tool_find_official_website(company_name: str) -> str:
    """Tool 4: Find the official website of a company"""
    bad_sites = [
        "linkedin", "wikipedia", "facebook",
        "instagram", "twitter", "youtube",
        "glassdoor", "duckduckgo"
    ]
    try:
        result = tavily_client.search(
            query=f"{company_name} official website",
            search_depth="basic",
            max_results=5
        )
        for r in result.get("results", []):
            url = r.get("url", "")
            if url and not any(s in url.lower() for s in bad_sites):
                return url
    except Exception as e:
        return f"Website search failed: {e}"
    return "Website not found."


# Map tool names to actual functions
TOOLS = {
    "search_web": tool_search_web,
    "get_website_content": tool_get_website_content,
    "search_company_info": tool_search_company_info,
    "find_official_website": tool_find_official_website,
}

# AGENT BRAIN — LLM decides which tools to use

AGENT_SYSTEM_PROMPT = """You are a research agent that finds information about companies.

You have access to these tools:
- search_web(query) → search the web for any query
- get_website_content(url) → get content from a specific URL  
- search_company_info(company_name, question) → search for specific company info
- find_official_website(company_name) → find a company's official website

To use a tool, respond EXACTLY in this format:
TOOL: tool_name
INPUT: your input here

When you have enough information to answer, respond EXACTLY in this format:
ANSWER: your final answer here (2 sentences max, plain text, no markdown)

Rules:
- Use tools step by step to gather information
- Always find the official website first
- Then get specific information the user asked about
- Answer in plain text only, no special characters
- Keep answers short for voice calls (2 sentences max)
"""

def run_search_agent(company_name: str, user_question: str, max_steps: int = 4) -> str:
    """
    Run the search agent loop:
    1. Give agent the goal
    2. Agent picks a tool
    3. Run the tool
    4. Feed result back to agent
    5. Repeat until agent gives ANSWER
    """

    messages = [
        {
            "role": "system",
            "content": AGENT_SYSTEM_PROMPT
        },
        {
            "role": "user",
            "content": f"Find information about {company_name} to answer: {user_question}"
        }
    ]

    print(f"\n🤖 Agent starting for: {company_name} | Question: {user_question}")

    for step in range(max_steps):
        print(f"\n--- Agent Step {step + 1} ---")

        # Ask the LLM what to do next
        try:
            response = nvidia_client.chat.completions.create(
                model="meta/llama-3.1-70b-instruct",
                messages=messages,
                temperature=0.1,
                max_tokens=200,
                timeout=20
            )
            agent_output = response.choices[0].message.content.strip()
            print(f"Agent says: {agent_output[:200]}")

        except Exception as e:
            print(f"Agent LLM failed: {e}")
            # Fallback: directly search for the answer
            return tool_search_company_info(company_name, user_question)

        # Check if agent has final answer
        if "ANSWER:" in agent_output:
            answer = agent_output.split("ANSWER:")[-1].strip()
            print(f"✅ Agent answer: {answer}")
            return answer

        # Parse tool call
        if "TOOL:" in agent_output and "INPUT:" in agent_output:
            try:
                tool_name = agent_output.split("TOOL:")[1].split("\n")[0].strip()
                tool_input = agent_output.split("INPUT:")[1].strip().split("\n")[0].strip()

                print(f"🔧 Calling tool: {tool_name}({tool_input})")

                # Execute the tool
                if tool_name in TOOLS:
                    if tool_name in ["search_company_info"]:
                        tool_result = TOOLS[tool_name](company_name, user_question)
                    else:
                        tool_result = TOOLS[tool_name](tool_input)
                else:
                    tool_result = f"Unknown tool: {tool_name}"

                print(f"Tool result preview: {tool_result[:200]}")

                # Add result back to conversation
                messages.append({
                    "role": "assistant",
                    "content": agent_output
                })
                messages.append({
                    "role": "user",
                    "content": f"Tool result: {tool_result}\n\nNow continue or give your ANSWER:"
                })

            except Exception as e:
                print(f"Tool parsing error: {e}")
                break
        else:
            # Agent gave a normal response without tool format
            # Use it as the answer directly
            return agent_output[:300]

    # If max steps reached without answer, use direct search
    print("Max steps reached, using direct search fallback")
    return tool_search_company_info(company_name, user_question)

# PUBLIC FUNCTION — called from rag.py

def find_company_website(company_name: str) -> str:
    """Find official website — called from main.py"""
    return tool_find_official_website(company_name)

def tool_ddg_research(company_name: str, query: str) -> str:
    try:

        search_query = f"{company_name} {query}"

        results_text = []

        with DDGS() as ddgs:
            results = ddgs.text(search_query, max_results=5)

            for r in results:
                title = r.get("title", "")
                body = r.get("body", "")
                href = r.get("href", "")
                results_text.append(f"{title}\n{body}\n{href}")

        return "\n\n".join(results_text)

    except Exception as e:
        print("DuckDuckGo error:", e)
        return ""

def tool_serp_research(company_name: str, query: str) -> str:
    """SerpAPI — 100 free searches/month"""
    if not os.getenv("SERP_API_KEY"):
        print("SerpAPI key not configured, skipping")
        return ""
    try:
        from serpapi import GoogleSearch
        search = GoogleSearch({
            "q": f"{company_name} {query}",
            "api_key": os.getenv("SERP_API_KEY"),
            "num": 5
        })
        results = search.get_dict()
        snippets = [
            r.get("snippet", "")
            for r in results.get("organic_results", [])
            if r.get("snippet")
        ]
        return " ".join(snippets)[:2000] if snippets else ""
    except Exception as e:
        print(f"SerpAPI failed: {e}")
        return ""

def retrieve_with_agent(company_name: str, website_url: str, query: str) -> str:

    # ── 1. Tavily ──────────────────────────────────
    if "tavily" not in _exhausted_providers:
        print("Trying Tavily...")
        result = tool_search_company_info(company_name, query)
        if result and len(result) > 100:
            print("Tavily success")
            return result
        if not result:
            print("Tavily quota hit, marking exhausted")
            _exhausted_providers.add("tavily")

# ── 2. SerpAPI ─────────────────────────────────
    if "serp" not in _exhausted_providers:
        print("Trying SerpAPI...")
        result = tool_serp_research(company_name, query)
        if result and len(result) > 100:
            print("SerpAPI success")
            return result
        print("SerpAPI exhausted")
        _exhausted_providers.add("serp")

    # ── 3.. Direct BS4 scrape as last resort ─────────
    print("Trying direct scrape...")
    
    result = scrape_and_retrieve(company_name, website_url, query)
    if result and len(result) > 100:
        return result

    return "Could not retrieve information for this company."

