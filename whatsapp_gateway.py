from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from flask import Flask, abort, request
from twilio.request_validator import RequestValidator
from twilio.twiml.messaging_response import MessagingResponse

from approve_task import execute_staged_task

app = Flask(__name__)

# Jetson SSH target, e.g. "shehan@192.168.1.100" (set in .env)
JETSON_SSH = os.environ.get("JETSON_SSH", "")

# Security: this webhook is reachable from the internet (via ngrok), so every
# request must (1) carry a valid Twilio signature and (2) come from a number
# you have allowlisted. Without both, anyone who finds the URL could send
# GO / APPROVE.
TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")
# The exact public URL Twilio calls, e.g. https://abc123.ngrok.app/whatsapp
PUBLIC_WEBHOOK_URL = os.environ.get("PUBLIC_WEBHOOK_URL", "")
# Comma-separated, e.g. "whatsapp:+15551234567,whatsapp:+15557654321"
ALLOWED_SENDERS = {
    n.strip() for n in os.environ.get("ALLOWED_WHATSAPP_NUMBERS", "").split(",") if n.strip()
}
_validator = RequestValidator(TWILIO_AUTH_TOKEN) if TWILIO_AUTH_TOKEN else None


def _authorized(req) -> bool:
    if _validator is None or not ALLOWED_SENDERS:
        return False  # fail closed if not configured
    url = PUBLIC_WEBHOOK_URL or req.url
    signature = req.headers.get("X-Twilio-Signature", "")
    if not _validator.validate(url, req.form.to_dict(), signature):
        return False
    return req.values.get("From", "") in ALLOWED_SENDERS
OUTPUT_DIR = Path(__file__).resolve().parent / "autonomous_outputs"


def _latest_pending_task() -> dict | None:
    tasks = sorted(OUTPUT_DIR.glob("task_*.json"))
    for path in reversed(tasks):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("status") == "pending_approval":
            return payload
    return None

@app.route("/whatsapp", methods=['POST'])
def whatsapp_reply():
    if not _authorized(request):
        abort(403)
    incoming_msg = request.values.get('Body', '').lower().strip()
    resp = MessagingResponse()
    msg = resp.message()

    if incoming_msg.startswith('approve'):
        try:
            parts = incoming_msg.split()
            task_id = parts[1] if len(parts) > 1 else None
            if not task_id:
                pending = _latest_pending_task()
                if not pending:
                    msg.body("No pending tasks are waiting for approval.")
                    return str(resp)
                task_id = pending["id"]
            result = execute_staged_task(task_id)
            msg.body(f"Approved {task_id}: {result['status']}")
        except Exception as e:
            msg.body(f"Approval failed: {str(e)}")
            
    elif incoming_msg == 'status':
        pending = _latest_pending_task()
        if pending:
            msg.body(
                f"Pending task {pending['id']}: {pending['recommended_task']['title']} "
                f"(confidence {pending['confidence']})"
            )
        else:
            msg.body("No pending tasks in autonomous_outputs.")
    elif incoming_msg == 'go':
        try:
            if not JETSON_SSH:
                raise RuntimeError("JETSON_SSH is not set")
            subprocess.run(
                ["ssh", JETSON_SSH, "python3 ~/MaximusX/self_prompting_agent.py"],
                check=True, timeout=600,
            )
            msg.body("Prediction loop triggered on Jetson. Reply STATUS to see the latest pending task.")
        except Exception as e:
            msg.body(f"⚠️ Error triggering Jetson: {str(e)}")
    else:
        msg.body("Send GO to predict work, STATUS to see the latest task, or APPROVE <task_id> to execute.")

    return str(resp)

if __name__ == "__main__":
    # Use ngrok to expose port 5000 to Twilio's webhook setting.
    # Bind to localhost only; ngrok forwards to it.
    if not (TWILIO_AUTH_TOKEN and ALLOWED_SENDERS):
        raise SystemExit("Set TWILIO_AUTH_TOKEN and ALLOWED_WHATSAPP_NUMBERS before starting the gateway.")
    app.run(host="127.0.0.1", port=5000)
