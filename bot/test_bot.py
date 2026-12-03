"""Offline tests for the bot. Run: python3 -m bot.test_bot"""
import hashlib
import hmac
import json
import os

os.environ.update(WHATSAPP_VERIFY_TOKEN="vt", WHATSAPP_APP_SECRET="sec", ANTHROPIC_API_KEY="")

from fastapi.testclient import TestClient  # noqa: E402

from . import whatsapp  # noqa: E402
from .data import Dataset, answer  # noqa: E402
from .engine import Engine, guard_details  # noqa: E402

ds = Dataset.load()
sent: list[tuple[str, str]] = []
whatsapp.send_text = lambda to, body: sent.append((to, body))
client = TestClient(whatsapp.app)


def post(payload: dict, secret: str = "sec"):
    raw = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return client.post("/webhook", content=raw, headers={"x-hub-signature-256": sig, "content-type": "application/json"})


def wa_msg(mid: str, frm: str, text: str) -> dict:
    return {"entry": [{"changes": [{"value": {"messages": [{"id": mid, "from": frm, "type": "text", "text": {"body": text}}]}}]}]}


def test_verify():
    assert client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "vt", "hub.challenge": "42"}).text == "42"
    assert client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "no", "hub.challenge": "42"}).status_code == 403


def test_signature_rejected():
    assert post(wa_msg("x0", "911", "hi"), secret="wrong").status_code == 401


def test_full_flow_and_dedupe():
    sent.clear()
    assert post(wa_msg("m1", "919999", "indore me nali jam hai")).status_code == 200
    assert any("इंदौर" in b and "ड्रेनेज" in b for _, b in sent)
    n = len(sent)
    post(wa_msg("m1", "919999", "indore me nali jam hai"))  # WhatsApp retry
    assert len(sent) == n


def test_followup_questions():
    e = Engine(ds)
    r = e.handle("u", "kutte bahut ho gaye hain")
    assert "शहर" in r[0]
    r = e.handle("u", "Nagpur")
    assert "नागपुर" in r[0]  # stays in Hindi after a one-word reply
    r = e.handle("u", "hello")
    r = e.handle("u", "Jaipur")  # city only, no problem -> menu
    assert "1." in r[0]
    r = e.handle("u", "5")
    assert "Streetlight" in r[0] or "स्ट्रीटलाइट" in r[0]


def test_emergency_first():
    r = Engine(ds).handle("u", "aag lag gayi hai lucknow mein")
    assert "112" in r[0]


def test_every_city_problem_renders():
    for cid in ds.cities:
        for p in ds.problems:
            for lang in ("hi", "en"):
                msgs = answer(ds, cid, p["id"], lang)
                assert all(len(m) < 4096 for m in msgs), (cid, p["id"])


def test_no_invented_numbers_in_answers():
    import re
    for cid in ds.cities:
        for p in ds.problems:
            guide = answer(ds, cid, p["id"], "en")[0]
            for num in re.findall(r"\*([\d ]{3,})\*", guide):
                assert num.replace(" ", "") in ds.allowed_values, (cid, num)


def test_guard_strips_model_numbers():
    out = guard_details({"location": "Near temple, call 9876543210", "details": "see pgportal.gov.in"}, "nali jam hai temple ke paas")
    assert "9876543210" not in out["location"] and "pgportal" not in out.get("details", "")


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print("ok  ", name)
            except AssertionError as e:
                fails += 1
                print("FAIL", name, e)
    raise SystemExit(fails)
