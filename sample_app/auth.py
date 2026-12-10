"""Authentication helpers."""
import os
import json
from urllib import request
from config import BASE_URL, TIMEOUT_SECONDS, CACHE_PATH

def load_api_key():
    key = os.getenv("APP_API_KEY")
    if not key:
        raise RuntimeError("APP_API_KEY is missing")
    return key

def login(user):
    api_key = load_api_key()
    payload = json.dumps({"user": user, "token": api_key}).encode("utf-8")
    req = request.Request(
        BASE_URL + "/login",
        data=payload,
        headers={"Content-Type": "application/json", "X-App-Token": api_key},
        method="POST",
    )
    with request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
        body = resp.read().decode("utf-8")
    with open(CACHE_PATH, "w", encoding="utf-8") as fh:
        fh.write(body)
    return body
