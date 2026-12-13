"""Hit the local WhatsApp gateway with four requests and show which get through.

Run the gateway in another terminal with throwaway demo values first (see README).
"""
import os
import sys

import requests
from twilio.request_validator import RequestValidator

URL = os.environ.get("PUBLIC_WEBHOOK_URL", "http://127.0.0.1:5000/whatsapp")
TOKEN = os.environ["TWILIO_AUTH_TOKEN"]
ALLOWED = os.environ["ALLOWED_WHATSAPP_NUMBERS"].split(",")[0]
STRANGER = "whatsapp:+15550000000"

def sign(form):
    return RequestValidator(TOKEN).compute_signature(URL, form)

def send(label, form, signature):
    headers = {"X-Twilio-Signature": signature} if signature is not None else {}
    r = requests.post(URL, data=form, headers=headers, timeout=5)
    verdict = "accepted" if r.status_code == 200 else "rejected"
    print(f"  {label:<38} -> {r.status_code}  {verdict}")

ok = {"From": ALLOWED, "Body": "status"}
bad = {"From": STRANGER, "Body": "go"}

print(f"POST {URL}\n")
send("no signature", ok, None)
send("forged signature", ok, "dGhpcyBpcyBub3QgcmVhbA==")
send("valid signature, unknown sender", bad, sign(bad))
send("valid signature, allowed sender", ok, sign(ok))
