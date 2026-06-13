import google.generativeai as genai
from config import nvidia_client, gemini_model

def get_ai_reply(prompt: str) -> str:

    # ── 1. NVIDIA 
    try:
        print("Trying NVIDIA 8B...")
        completion = nvidia_client.chat.completions.create(
            model="meta/llama-3.1-8b-instruct",  # ← 8B not 70B, 3x faster
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=60,     # ← was 150, now 60
            timeout=5          # ← was 8, now 5
        )
        reply = completion.choices[0].message.content.strip()
        if reply:
            print("NVIDIA 8B success")
            return reply
    except Exception as e:
        print(f"NVIDIA failed: {type(e).__name__}: {e}")

    # ── 2. Gemini Flash 
    try:
        print("Trying Gemini...")
        response = gemini_model.generate_content(
            prompt,
            generation_config={
                "max_output_tokens": 60,   # ← was 150, now 60
                "temperature": 0.3
            },
            request_options={"timeout": 5.0}  # ← was 8, now 5
        )
        reply = response.text.strip()
        if reply:
            print("Gemini success")
            return reply
    except Exception as e:
        print(f"Gemini failed: {type(e).__name__}: {e}")

    print("Both AI providers failed")
    return "Sorry, I could not find that information."
