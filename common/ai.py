import json
import os
import re
import sys
import time
import requests

def extract_json(text: str) -> dict | list:
    """Strips markdown json fences, takes substring from first { or [ to matching last } or ], json.loads it; raises ValueError."""
    if not isinstance(text, str):
        raise ValueError("Input must be a string")
    
    # Strip markdown fences if present
    cleaned = re.sub(r"^```(?:json)?\s*", "", text.strip(), flags=re.MULTILINE)
    cleaned = re.sub(r"\s*```$", "", cleaned.strip(), flags=re.MULTILINE)
    
    first_brace = cleaned.find("{")
    first_bracket = cleaned.find("[")
    
    starts = [p for p in (first_brace, first_bracket) if p != -1]
    if not starts:
        raise ValueError("No JSON object or array found in text")
    start_idx = min(starts)
    
    open_char = cleaned[start_idx]
    close_char = "}" if open_char == "{" else "]"
    end_idx = cleaned.rfind(close_char)
    
    if end_idx == -1 or end_idx <= start_idx:
        raise ValueError("Unmatched JSON brackets")
        
    json_str = cleaned[start_idx:end_idx+1]
    try:
        return json.loads(json_str)
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON: {e}") from e

def generate(prompt: str, want_json: bool = True, max_tokens: int = 8000, temperature: float = 0.7, gemini_key_env: str = "GEMINI_API_KEY") -> tuple[str, str]:
    """Generates text using a fallback chain of AI providers. Returns (text, provider_label)."""
    providers = [
        (
            "gemini",
            gemini_key_env,
            ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
        ),
        (
            "groq",
            "GROQ_API_KEY",
            ["openai/gpt-oss-120b", "llama-3.3-70b-versatile"]
        ),
        (
            "github",
            "GITHUB_MODELS_TOKEN", # checked dynamically with fallback to GITHUB_TOKEN
            ["openai/gpt-4.1-mini", "meta/Llama-3.3-70B-Instruct"]
        ),
        (
            "openrouter",
            "OPENROUTER_API_KEY",
            ["deepseek/deepseek-chat-v3-0324:free", "qwen/qwen3-235b-a22b:free", "meta-llama/llama-3.3-70b-instruct:free"]
        )
    ]

    for provider_name, key_env_name, models in providers:
        # Determine API key
        if provider_name == "github":
            api_key = os.environ.get("GITHUB_MODELS_TOKEN") or os.environ.get("GITHUB_TOKEN")
        else:
            api_key = os.environ.get(key_env_name)

        if not api_key:
            continue

        for model in models:
            for attempt in range(1, 3):
                status_or_error = "unknown"
                try:
                    if provider_name == "gemini":
                        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                        body = {
                            "contents": [{"parts": [{"text": prompt}]}],
                            "generationConfig": {
                                "temperature": temperature,
                                "maxOutputTokens": max_tokens,
                            }
                        }
                        if want_json:
                            body["generationConfig"]["responseMimeType"] = "application/json"
                        
                        resp = requests.post(url, json=body, headers={"x-goog-api-key": api_key}, timeout=180)
                        status_or_error = resp.status_code
                        if resp.status_code == 200:
                            data = resp.json()
                            candidates = data.get("candidates", [])
                            if candidates:
                                parts = candidates[0].get("content", {}).get("parts", [])
                                text = "".join(p.get("text", "") for p in parts)
                                if text:
                                    if want_json:
                                        extract_json(text) # validate
                                    sys.stderr.write(f"provider={provider_name}, model={model}, status=200\n")
                                    return text, f"{provider_name}:{model}"
                        elif resp.status_code == 429 or resp.status_code >= 500:
                            if attempt == 1:
                                time.sleep(10)
                                continue
                    else:
                        # OpenAI compatible endpoints
                        if provider_name == "groq":
                            url = "https://api.groq.com/openai/v1/chat/completions"
                        elif provider_name == "github":
                            url = "https://models.github.ai/inference/chat/completions"
                        elif provider_name == "openrouter":
                            url = "https://openrouter.ai/api/v1/chat/completions"
                        else:
                            raise ValueError(f"Unknown provider {provider_name}")

                        headers = {
                            "Authorization": f"Bearer {api_key}",
                            "Content-Type": "application/json"
                        }
                        body = {
                            "model": model,
                            "messages": [{"role": "user", "content": prompt}],
                            "max_tokens": max_tokens,
                            "temperature": temperature
                        }

                        resp = requests.post(url, json=body, headers=headers, timeout=180)
                        status_or_error = resp.status_code
                        if resp.status_code == 200:
                            data = resp.json()
                            choices = data.get("choices", [])
                            if choices:
                                text = choices[0].get("message", {}).get("content", "")
                                if text:
                                    if want_json:
                                        extract_json(text) # validate
                                    sys.stderr.write(f"provider={provider_name}, model={model}, status=200\n")
                                    return text, f"{provider_name}:{model}"
                        elif resp.status_code == 429 or resp.status_code >= 500:
                            if attempt == 1:
                                time.sleep(10)
                                continue
                except Exception as e:
                    status_or_error = str(e)

                sys.stderr.write(f"provider={provider_name}, model={model}, status={status_or_error}\n")
                if status_or_error in (429, 500) or isinstance(status_or_error, int) and status_or_error >= 500:
                    if attempt == 1:
                        time.sleep(10)
                        continue
                break # If attempt failed with non-retryable or both attempts failed, move to next model

    raise RuntimeError("all providers failed")

def generate_json(prompt: str, **kw) -> tuple[object, str]:
    """Calls generate(want_json=True) and returns (parsed, provider)."""
    text, provider = generate(prompt, want_json=True, **kw)
    parsed = extract_json(text)
    return parsed, provider

def run_selftest():
    print("Running extract_json selftest...")
    # Test 1: clean json object
    assert extract_json('{"a": 1}') == {"a": 1}
    # Test 2: json in markdown fences
    assert extract_json('Here is json:\n```json\n[{"b": 2}]\n```') == [{"b": 2}]
    # Test 3: json with surrounding text
    assert extract_json('Some prefix {"x": [10, 20]} some suffix') == {"x": [10, 20]}
    # Test 4: invalid json raises ValueError
    try:
        extract_json('not json { unclosed')
        assert False, "Should have raised ValueError"
    except ValueError:
        pass
    print("Selftest passed successfully.")

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        run_selftest()
    elif len(sys.argv) > 1:
        prompt = sys.argv[1]
        text, prov = generate(prompt)
        print(f"Provider: {prov}")
        print(text)
    else:
        print("Usage: python common/ai.py \"prompt\" | python common/ai.py --selftest", file=sys.stderr)
        sys.exit(1)
