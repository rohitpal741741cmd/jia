import time
from google.genai.errors import APIError

def call_with_retry(fn, retries=3, base_delay=2.0):
    for attempt in range(retries):
        try:
            return fn()
        except APIError as e:
            if getattr(e, "code", None) in (429, 503) and attempt < retries - 1:
                time.sleep(base_delay * (2 ** attempt))
                continue
            raise
