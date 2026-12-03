"""Understand a free-text message: which city, which problem, which language.

Two interchangeable understanders:
- ClaudeUnderstander: Claude reads Hindi / Hinglish / English (typos, slang, voice-to-text
  mess) and fills a fixed form. It can only pick ids that exist in the dataset.
- KeywordUnderstander: no API key needed. Used for local testing and as a fallback
  if the Claude call fails.

Neither ever produces a phone number or portal: those come only from bot/data.py.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

from .data import Dataset

DEVANAGARI = re.compile(r"[ऀ-ॿ]")


@dataclass
class Understanding:
    city: str | None = None
    problem: str | None = None
    lang: str = "hi"
    emergency: bool = False
    intent: str = "complaint"  # complaint | greeting | set_lang | other
    details: dict = field(default_factory=dict)  # location, since, details (user's own words)
    source: str = "keyword"


# ---------------------------------------------------------------- keyword fallback

CITY_EXTRA = {
    "varanasi": ["banaras", "benaras", "kashi", "बनारस", "काशी"],
    "visakhapatnam": ["vizag", "vishakhapatnam", "विशाखापट्टनम"],
    "thiruvananthapuram": ["trivandrum", "tvm"],
    "mysuru": ["mysore", "मैसूर"],
    "vadodara": ["baroda", "बड़ौदा"],
    "kochi": ["cochin", "ernakulam"],
    "ujjain": ["ujjian", "ujain", "उजैन"],
    "indore": ["indor", "इन्दौर"],
    "bhubaneswar": ["bhubneshwar", "bhubaneshwar"],
    "lucknow": ["lko", "लखनऊ"],
    "chandigarh": ["chd"],
    "jabalpur": ["jbp"],
    "madurai": ["मदुरै"],
    "nashik": ["nasik"],
    "raipur": ["रायपुर"],
    "kanpur": ["cawnpore"],
}

PROBLEM_WORDS = {
    "road": ["गड्ढ", "गड्डे", "सड़क", "सडक", "रोड", "pothole", "gaddha", "gadda", "gadhe", "gaddhe", "sadak", "road", "tuti sadak"],
    "water": ["पानी", "नल", "पाइपलाइन", "water", "paani", "pani", "nal ", "pipeline", "supply", "tanker", "टैंकर"],
    "drain": ["नाली", "सीवर", "गटर", "जलभराव", "चैंबर", "ड्रेनेज", "nali", "naali", "sewer", "gutter", "drain", "waterlogging", "overflow", "chamber", "jal bharav"],
    "garbage": ["कचरा", "कूड़ा", "कूडा", "सफ़ाई", "सफाई", "kachra", "kachara", "kooda", "kuda", "garbage", "trash", "waste", "safai", "dustbin"],
    "streetlight": ["स्ट्रीटलाइट", "स्ट्रीट लाइट", "खंभ", "बत्ती", "streetlight", "street light", "khamba", "khambe", "pole light", "batti"],
    "power": ["बिजली", "ट्रांसफ़ॉर्मर", "ट्रांसफार्मर", "मीटर", "bijli", "bijlee", "electricity", "power cut", "light gayi", "light nahi", "transformer", "meter", "current nahi", "बिल"],
    "stray": ["कुत्त", "गाय", "सांड", "मवेशी", "बंदर", "kutte", "kutta", "dog", "cow", "cattle", "saand", "sand ", "bandar", "monkey", "stray"],
    "encroachment": ["अतिक्रमण", "कब्ज़ा", "कब्जा", "अवैध", "फुटपाथ", "kabza", "kabja", "encroach", "illegal construction", "footpath", "atikraman"],
    "noise": ["शोर", "लाउडस्पीकर", "डीजे", "प्रदूषण", "धुआं", "धुआँ", "shor", "loudspeaker", "dj", "noise", "pollution", "dhuan", "dhua"],
    "safety": ["चोरी", "धमकी", "छेड़", "छेड", "मारपीट", "उत्पीड़न", "पुलिस", "chori", "dhamki", "chhed", "harass", "threat", "robbery", "maarpeet", "marpit", "police", "stalk", "fraud", "scam", "ठगी", "thagi"],
    "ration": ["राशन", "योजना", "पेंशन", "गैस सब्सिडी", "ration", "pds", "yojana", "pension", "scheme", "kotedar", "कोटेदार"],
    "central": ["रेल", "ट्रेन", "डाक", "पासपोर्ट", "बैंक", "पीएफ", "railway", "train", "post office", "passport", "bank", " pf", "epfo", "aadhaar", "आधार"],
}

EMERGENCY_WORDS = ["आग", "बचाओ", "खून", "एक्सीडेंट", "हमला", "aag lag", "fire", "bachao", "accident", "attack", "hamla", "emergency", "khoon", "behosh", "बेहोश"]

HINGLISH_HINTS = ["hai", "hain", "ho", "gaye", "gaya", "gayi", "bahut", "raha", "rahi", "rahe", "nahin", "hamari", "humari", "gali", "wala", "wali", "ghar", "aur", "bhi", "kuch", "koi", "tak", "nahi", "kya", "kaise", "kahan", "mein", "ka ", "ki ", "ko ", "se ", "bhai", "ji", "humare", "hamare", "mere", "kab", "karein", "karu", "kare"]

SINCE = re.compile(r"(\d+|एक|दो|तीन|चार|पाँच|पांच|कई|ek|do|teen|char|paanch|kai)\s*(दिन|हफ़्ते|हफ्ते|महीने|साल|din|hafte|mahine|saal|days?|weeks?|months?)(\s*(से|se))?", re.I)

LANG_SWITCH = {"en": ["english", "अंग्रेज़ी", "अंग्रेजी"], "hi": ["hindi", "हिंदी", "हिन्दी"]}

GREETINGS = ["hi", "hii", "hello", "hey", "हाय", "हेलो", "हैलो", "namaste", "namaskar", "नमस्ते", "नमस्कार", "menu", "मेनू", "start", "help", "मदद"]


class KeywordUnderstander:
    def __init__(self, ds: Dataset):
        self.ds = ds
        self.city_alias: list[tuple[str, str]] = []
        for cid, c in ds.cities.items():
            for a in [cid, c["name_en"].lower(), c["name_hi"], *CITY_EXTRA.get(cid, [])]:
                self.city_alias.append((a.lower(), cid))
        self.city_alias.sort(key=lambda x: -len(x[0]))

    def __call__(self, text: str, context: dict | None = None) -> Understanding:
        t = " " + text.lower().strip() + " "
        u = Understanding(source="keyword")
        u.lang = detect_lang(text)
        stripped = t.strip(" .!?")
        for lang, words in LANG_SWITCH.items():
            if stripped in words:
                u.intent, u.lang = "set_lang", lang
                return u
        for alias, cid in self.city_alias:
            if re.search(rf"(?<![a-z]){re.escape(alias)}(?![a-z])", t) if alias.isascii() else alias in t:
                u.city = cid
                break
        scores = {pid: sum(1 for w in words if w in t) for pid, words in PROBLEM_WORDS.items()}
        # "sadak par ..." usually says WHERE the problem is, not WHAT it is.
        if scores["road"] and any(v for k, v in scores.items() if k != "road"):
            scores["road"] = 0
        if scores["streetlight"] and scores["power"]:
            scores["power"] = 0
        if scores["drain"] and scores["water"]:
            scores["water"] = 0
        if scores["road"] and scores["drain"] and any(w in t for w in ["जलभराव", "waterlogging", "भर गया", "bhar gaya"]):
            scores["road"] = 0
        best = max(scores, key=scores.get)
        if scores[best]:
            u.problem = best
        m = SINCE.search(text)
        if m:
            u.details["since"] = f"{m.group(1)} {m.group(2)}"
        u.emergency = any(w in t for w in EMERGENCY_WORDS)
        if u.emergency and not u.problem:
            u.problem = "safety"
        if not u.city and not u.problem and stripped in GREETINGS:
            u.intent = "greeting"
        elif not u.city and not u.problem:
            u.intent = "other"
        return u


def detect_lang(text: str) -> str:
    if DEVANAGARI.search(text):
        return "hi"
    t = " " + text.lower() + " "
    hits = sum(1 for w in HINGLISH_HINTS if f" {w.strip()} " in t)
    return "hi" if hits >= 1 else "en"


# ---------------------------------------------------------------- Claude

SYSTEM = """You route civic complaints from people in Indian cities for Jawabdeh, an open civic-help service.
People write in Hindi, Hinglish (Hindi in Roman letters), or English, often with typos or voice-to-text errors.
Fill in the route_message form. Rules:
- city: one id from the list, or "unknown". Use the conversation context if the user already said their city.
- problem: one id from the list, or "unknown". Pick by who is responsible, not by keywords (e.g. "light nahi hai ghar mein" is power, "gali ki light band" is streetlight).
- emergency: true only if someone is in danger right now (fire, violence, accident, medical, threat in progress).
- lang: "hi" if the user writes Hindi or Hinglish, "en" if English.
- location, since, details: copy only facts the user actually stated (landmark/colony, how long, extra facts), short, in the user's language. Leave empty if not stated. Never add phone numbers, websites, names of officials, or anything the user did not say.
Cities: {cities}
Problems: {problems}"""


class ClaudeUnderstander:
    def __init__(self, ds: Dataset, model: str | None = None, fallback: KeywordUnderstander | None = None):
        import anthropic

        self.ds = ds
        self.client = anthropic.Anthropic(timeout=20.0, max_retries=1)
        self.model = model or os.environ.get("JAWABDEH_MODEL", "claude-haiku-5-5")
        self.fallback = fallback or KeywordUnderstander(ds)
        cities = "; ".join(f"{cid} ({c['name_en']}/{c['name_hi']})" for cid, c in ds.cities.items())
        problems = "; ".join(f"{p['id']}: {p['en']} / {p['hi']}" for p in ds.problems)
        self.system = SYSTEM.format(cities=cities, problems=problems)
        self.tool = {
            "name": "route_message",
            "description": "Record what the user's message is about.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "intent": {"type": "string", "enum": ["complaint", "greeting", "set_lang", "other"]},
                    "city": {"type": "string", "enum": [*ds.cities.keys(), "unknown"]},
                    "problem": {"type": "string", "enum": [p["id"] for p in ds.problems] + ["unknown"]},
                    "emergency": {"type": "boolean"},
                    "lang": {"type": "string", "enum": ["hi", "en"]},
                    "location": {"type": "string"},
                    "since": {"type": "string"},
                    "details": {"type": "string"},
                },
                "required": ["intent", "city", "problem", "emergency", "lang"],
            },
        }

    def __call__(self, text: str, context: dict | None = None) -> Understanding:
        ctx = context or {}
        note = f"Context so far: city={ctx.get('city') or 'unknown'}, problem={ctx.get('problem') or 'unknown'}."
        try:
            msg = self.client.messages.create(
                model=self.model,
                max_tokens=400,
                system=self.system,
                tools=[self.tool],
                tool_choice={"type": "tool", "name": "route_message"},
                messages=[{"role": "user", "content": f"{note}\nUser message:\n{text}"}],
            )
            data = next(b.input for b in msg.content if b.type == "tool_use")
        except Exception as e:  # network, quota, bad output: never leave the user hanging
            u = self.fallback(text, context)
            u.source = f"keyword (claude failed: {type(e).__name__})"
            return u
        u = Understanding(
            city=None if data.get("city") in (None, "unknown") else data["city"],
            problem=None if data.get("problem") in (None, "unknown") else data["problem"],
            lang=data.get("lang", "hi"),
            emergency=bool(data.get("emergency")),
            intent=data.get("intent", "complaint"),
            details={k: data[k].strip() for k in ("location", "since", "details") if data.get(k, "").strip()},
            source="claude",
        )
        if u.city not in self.ds.cities:
            u.city = None
        return u


def make_understander(ds: Dataset):
    """Claude if a key is set, otherwise the offline keyword version."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            return ClaudeUnderstander(ds)
        except Exception:
            pass
    return KeywordUnderstander(ds)


if __name__ == "__main__":
    import sys

    ds = Dataset.load()
    print(json.dumps(make_understander(ds)(" ".join(sys.argv[1:])).__dict__, ensure_ascii=False, indent=1))
