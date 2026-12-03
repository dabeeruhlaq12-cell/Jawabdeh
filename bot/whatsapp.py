"""WhatsApp Cloud API webhook for the Jawabdeh bot.

Run locally:   uvicorn bot.whatsapp:app --port 8000
Env vars:      WHATSAPP_TOKEN, WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_VERIFY_TOKEN,
               WHATSAPP_APP_SECRET, ANTHROPIC_API_KEY (optional), JAWABDEH_SALT
See bot/README.md for the Meta setup steps.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
from collections import OrderedDict

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse

from .engine import Engine

log = logging.getLogger("jawabdeh")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # keep URLs out of logs

GRAPH = os.environ.get("GRAPH_API_VERSION", "v23.0")
TOKEN = os.environ.get("WHATSAPP_TOKEN", "")
PHONE_ID = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
VERIFY = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
APP_SECRET = os.environ.get("WHATSAPP_APP_SECRET", "")
MAX_LEN = 4000  # WhatsApp text limit is 4096

VOICE_REPLY = {
    "hi": "🎙️ अभी आवाज़ वाले मैसेज समझ नहीं पाता। कृपया अपनी समस्या लिखकर भेजें।",
    "en": "🎙️ I can't understand voice notes yet. Please type your problem.",
}

app = FastAPI(title="Jawabdeh WhatsApp bot")
engine = Engine()
_seen: OrderedDict[str, None] = OrderedDict()  # WhatsApp retries deliveries; answer each message once


def signature_ok(raw: bytes, header: str | None) -> bool:
    if not APP_SECRET:
        return True  # local testing only; always set the secret in production
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[7:])


def chunks(text: str) -> list[str]:
    out = []
    while len(text) > MAX_LEN:
        cut = text.rfind("\n", 0, MAX_LEN)
        cut = cut if cut > 0 else MAX_LEN
        out.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return out + [text]


def send_text(to: str, body: str) -> None:
    url = f"https://graph.facebook.com/{GRAPH}/{PHONE_ID}/messages"
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with httpx.Client(timeout=15) as client:
        for part in chunks(body):
            r = client.post(url, headers=headers, json={
                "messaging_product": "whatsapp", "to": to, "type": "text",
                "text": {"body": part, "preview_url": False},
            })
            if r.status_code >= 400:
                log.warning("send failed: %s %s", r.status_code, r.text[:300])


def extract_text(msg: dict) -> str | None:
    t = msg.get("type")
    if t == "text":
        return msg["text"]["body"]
    if t == "interactive":
        i = msg["interactive"]
        return (i.get("button_reply") or i.get("list_reply") or {}).get("title")
    if t == "button":
        return msg["button"].get("text")
    return None


def process(sender: str, msg: dict) -> None:
    try:
        text = extract_text(msg)
        if text is None:
            if msg.get("type") in ("audio", "voice"):
                lang = engine._session(sender).lang
                send_text(sender, VOICE_REPLY[lang])
            return
        for reply in engine.handle(sender, text):
            send_text(sender, reply)
        log.info("answered one message (%s)", type(engine.understand).__name__)
    except Exception:
        log.exception("failed to handle a message")


@app.get("/")
def health():
    return {"ok": True, "cities": len(engine.ds.cities), "mode": type(engine.understand).__name__}


@app.get("/webhook")
def verify(request: Request):
    q = request.query_params
    if q.get("hub.mode") == "subscribe" and VERIFY and q.get("hub.verify_token") == VERIFY:
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(403, "verification failed")


@app.post("/webhook")
async def receive(request: Request, tasks: BackgroundTasks):
    raw = await request.body()
    if not signature_ok(raw, request.headers.get("x-hub-signature-256")):
        raise HTTPException(401, "bad signature")
    payload = await request.json()
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for msg in change.get("value", {}).get("messages", []):
                mid = msg.get("id")
                if mid in _seen:
                    continue
                _seen[mid] = None
                if len(_seen) > 5000:
                    _seen.popitem(last=False)
                tasks.add_task(process, msg["from"], msg)
    return {"ok": True}  # reply 200 fast; the answer is sent in the background
