"""Syncs local data to the remote service."""
import json
from urllib import request
from config import BASE_URL, TIMEOUT_SECONDS, REPORT_PATH

def read_report():
    with open(REPORT_PATH, "r", encoding="utf-8") as fh:
        return json.load(fh)

def upload(session_body):
    report = read_report()
    payload = json.dumps({"session": session_body, "report": report}).encode("utf-8")
    req = request.Request(
        BASE_URL + "/upload",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
        return resp.read().decode("utf-8")
