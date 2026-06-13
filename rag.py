# rag.py — clean version
from search_agent import retrieve_with_agent
from scrapper_fallback import scrape_and_retrieve
import database as db

def retrieve_context(company_name: str, website_url: str, query: str) -> str:
    """
    Primary:  search agent (Tavily + Perplexity + Exa + Wikipedia)
    Fallback: Local DB & Links
    Fallback: scrapper_fallback (BS4 → mobile → Google cache → Tavily)
    """

    # ── Primary: Search Agent ──────────────────────
    try:
        result = retrieve_with_agent(company_name, website_url, query)
        if result and len(result) > 100:
            print(f"Search agent success, context length: {len(result)}")
            return result
    except Exception as e:
        print(f"Search agent error: {e}")

    # ── Fallback: Local DB & Links ─────────────────
    try:
        print("Using local DB fallback...")
        companies = db.get_companies()
        matched_co = next((c for c in companies if c.get("name", "").lower() == company_name.lower()), None)
        if matched_co:
            print(f"Found local company data for: {company_name}")
            local_context = f"Company: {company_name}. "
            if matched_co.get('description'):
                local_context += f"Description: {matched_co['description']}. "
            if matched_co.get('industry'):
                local_context += f"Industry: {matched_co['industry']}. "
            
            db_website = matched_co.get("website", "")
            if db_website:
                print("Trying to scrape registered website:", db_website)
                try:
                    scrape_result = scrape_and_retrieve(company_name, db_website, query)
                    if scrape_result and len(scrape_result) > 100:
                        local_context += f" Website information: {scrape_result}"
                except Exception as e:
                    print(f"Error scraping registered website: {e}")
            
            if len(local_context) > 20: 
                print(f"Local DB fallback success, context length: {len(local_context)}")
                return local_context
    except Exception as e:
        print(f"Local DB fallback error: {e}")

    # ── Fallback: Scrapper Fallback ────────────────
    try:
        print("Using scrapper_fallback...")
        result = scrape_and_retrieve(company_name, website_url, query)
        if result and len(result) > 100:
            print(f"Scrapper fallback success, context length: {len(result)}")
            return result
    except Exception as e:
        print(f"Scrapper fallback error: {e}")

    return "Could not retrieve company information."