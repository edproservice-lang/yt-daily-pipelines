import base64
import glob
import io
import os
import sys
import time
import requests
from PIL import Image
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common.ai import extract_json

_last_call_time = 0.0

def _rate_limit_sleep():
    global _last_call_time
    elapsed = time.time() - _last_call_time
    if elapsed < 4.0:
        time.sleep(4.0 - elapsed)
    _last_call_time = time.time()

def check_image(path: str, topic: str, query: str, require: str = "a real photo of a dog", key_env: str = "GEMINI_API_KEY") -> tuple[bool, str]:
    """Checks an image using Gemini vision. Returns (ok, reason)."""
    api_key = os.environ.get(key_env)
    if not api_key:
        return (True, "unchecked: missing key")

    try:
        with Image.open(path) as img:
            if img.mode in ("RGBA", "P"):
                img = img.convert("RGB")
            img.thumbnail((768, 768))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=80)
            b64_data = base64.b64encode(buf.getvalue()).decode("utf-8")
    except Exception as e:
        return (True, f"unchecked: {e}")

    prompt = (
        f"You check stock photos for a YouTube video titled '{topic}'. Search query was '{query}'. "
        f"Answer ONLY JSON {{\"ok\": true|false, \"reason\": \"<10 words\"}}. "
        f"ok=false ONLY if: no dog is visible, the animal is not a dog (cat, prairie dog, etc.), it is not a photograph (drawing, painting, illustration, sculpture, figurine, AI art), visible watermark or large text, injured/sick/distressed animal, or disturbing/inappropriate content. "
        f"Do NOT reject because the dog is not performing a specific action or pose; any real photo of a healthy dog is fine even if it does not match the search query."
    )

    models = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
    last_error = "unknown"

    for model in models:
        for attempt in range(1, 3):
            try:
                _rate_limit_sleep()
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                body = {
                    "contents": [
                        {
                            "parts": [
                                {"text": prompt},
                                {"inline_data": {"mime_type": "image/jpeg", "data": b64_data}}
                            ]
                        }
                    ],
                    "generationConfig": {
                        "responseMimeType": "application/json",
                        "temperature": 0.1
                    }
                }
                resp = requests.post(url, json=body, headers={"x-goog-api-key": api_key}, timeout=60)
                if resp.status_code == 200:
                    data = resp.json()
                    candidates = data.get("candidates", [])
                    if candidates:
                        parts = candidates[0].get("content", {}).get("parts", [])
                        text = "".join(p.get("text", "") for p in parts)
                        if text:
                            try:
                                parsed = extract_json(text)
                                if isinstance(parsed, dict):
                                    ok_val = bool(parsed.get("ok", True))
                                    reason_val = str(parsed.get("reason", ""))
                                    return ok_val, reason_val
                            except Exception:
                                pass
                elif resp.status_code == 429:
                    last_error = "HTTP 429"
                    if attempt == 1:
                        time.sleep(15)
                        continue
                elif resp.status_code >= 500:
                    last_error = f"HTTP {resp.status_code}"
                    if attempt == 1:
                        time.sleep(3)
                        continue
                else:
                    last_error = f"HTTP {resp.status_code}"
            except Exception as e:
                last_error = str(e)
            break # Move to next model if attempt failed

    return (True, f"unchecked: {last_error}")

def check_folder(folder: str, topic: str, queries: dict[str, str], require: str = "a real photo of a dog", key_env: str = "GEMINI_API_KEY") -> dict[str, tuple[bool, str]]:
    """Checks every *.jpg in sorted order. queries maps file name -> query."""
    results = {}
    pattern = os.path.join(folder, "*.jpg")
    for filepath in sorted(glob.glob(pattern)):
        filename = os.path.basename(filepath)
        query = queries.get(filename, "dog")
        ok, reason = check_image(filepath, topic, query, require=require, key_env=key_env)
        results[filename] = (ok, reason)
    return results

if __name__ == "__main__":
    if len(sys.argv) > 2:
        folder = sys.argv[1]
        topic = sys.argv[2]
        results = check_folder(folder, topic, {})
        for name, (ok, reason) in results.items():
            status_str = "OK" if ok else "REJECT"
            print(f"{name} {status_str} {reason}")
    else:
        print("Usage: python common/vision_check.py FOLDER \"topic\"", file=sys.stderr)
        sys.exit(1)
