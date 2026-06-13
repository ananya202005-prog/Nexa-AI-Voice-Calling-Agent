# scraper_fallback.py
import requests
import time
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
from config import tavily_client

# ── Shared headers ──────────────────────────────────────────────
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

def scrape_and_retrieve(company_name: str, website_url: str, query: str) -> str:
    """
    Fallback chain:
    1. BeautifulSoup scrape homepage
    2. BeautifulSoup scrape /about page
    3. Tavily search (most reliable)
    """

    # ── 1. BeautifulSoup — homepage ────────────────
    text = _scrape_with_bs4(website_url)
    if text:
        print("BS4 homepage scrape success")
        return _extract_relevant(text, query)
    
    # ── 3. BeautifulSoup — /about page ────────────
    print("BS4 homepage failed, trying /about page...")
    about_url = urljoin(website_url, "/about")
    text = _scrape_with_bs4(about_url)
    if text:
        print("BS4 /about scrape success")
        return _extract_relevant(text, query)

    # ── 4. Tavily ──────────────────────────────────
    print("BS4 failed, falling back to Tavily...")
    return _tavily_search(company_name, website_url, query)


def _scrape_with_bs4(url: str) -> str:
    """Scrape a URL with BeautifulSoup, return clean text or empty string"""
    try:
        response = requests.get(url, headers=HEADERS, timeout=10)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()

        text = soup.get_text(separator=" ", strip=True)
        text = " ".join(text.split())

        if len(text) > 200:
            print(f"BS4 scraped {len(text)} chars from {url}")
            return text

        print(f"BS4 too little text ({len(text)} chars) from {url}")
        return ""

    except Exception as e:
        print(f"BS4 scrape failed for {url}: {e}")
        return ""


def _tavily_search(company_name: str, website_url: str, query: str) -> str:
    """Fetch context using Tavily as final fallback"""
    try:
        domain = urlparse(website_url).netloc if website_url else ""

        result = tavily_client.search(
            query=f"{query} {company_name}",
            search_depth="advanced",
            include_domains=[domain] if domain else [],
            max_results=5
        )

        parts = [
            r.get("content", "").strip()
            for r in result.get("results", [])
            if r.get("content")
        ]
        context = "\n\n".join(parts)

        if not context:
            # Retry without domain restriction
            result = tavily_client.search(
                query=f"{company_name} {query}",
                search_depth="basic",
                max_results=3
            )
            parts = [
                r.get("content", "").strip()
                for r in result.get("results", [])
                if r.get("content")
            ]
            context = "\n\n".join(parts)

        print(f"Tavily context length: {len(context)}")
        return context if context else "No information found."

    except Exception as e:
        print(f"Tavily failed: {e}")
        return "Could not retrieve company information."


def _extract_relevant(text: str, query: str, chunk_size: int = 500, top_k: int = 3) -> str:
    """Simple keyword-based extraction from scraped text"""
    chunks = [text[i:i+chunk_size] for i in range(0, len(text), chunk_size)]
    query_words = set(query.lower().split())

    scored = []
    for chunk in chunks:
        chunk_words = set(chunk.lower().split())
        score = len(query_words & chunk_words)
        scored.append((score, chunk))

    scored.sort(reverse=True)
    top_chunks = [chunk for _, chunk in scored[:top_k]]
    return "\n\n".join(top_chunks)