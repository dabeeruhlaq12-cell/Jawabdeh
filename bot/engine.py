"""The conversation: one incoming message in, a list of reply messages out.

State is kept in memory only, keyed by a salted hash of the sender, and forgotten
after 30 minutes. Nothing is written to disk and message text is never logged.
"""
from __future__ import annotations

import hashlib
import os
import re
import time
from dataclasses import dataclass, field

from .data import UI, Dataset, answer
from .understand import Understanding, make_understander

TTL_SECONDS = 30 * 60
SALT = os.environ.get("JAWABDEH_SALT", "change-me")

TEXT = {
    "hi": {
        "welcome": "नमस्ते! 🙏 मैं *जवाबदेह* हूँ।\n\nअपनी समस्या और शहर लिखें, जैसे:\n_\"इंदौर में हमारी गली की नाली 5 दिन से जाम है\"_\n\nमैं बताऊँगा कौन सा विभाग ज़िम्मेदार है, कहाँ शिकायत करें, और शिकायत का मैसेज तैयार करके दूँगा।\n\nEnglish के लिए *English* लिखें।\n_आपकी बातचीत सेव नहीं होती, 30 मिनट बाद भूल जाते हैं।_",
        "ask_city": "आप किस शहर से हैं? शहर का नाम लिखें।\n\nअभी ये शहर जुड़े हैं: {cities}",
        "ask_problem": "समस्या क्या है? नंबर भेजें या अपने शब्दों में लिखें:\n\n{menu}",
        "emergency": "🚨 *अभी 112 पर कॉल करें* (पुलिस, फ़ायर, एम्बुलेंस)।\nजान का ख़तरा हो तो ऑनलाइन शिकायत का इंतज़ार न करें।",
        "lang_set": "ठीक है, अब हिंदी में जवाब दूँगा।",
        "not_understood": "माफ़ कीजिए, समझ नहीं पाया। समस्या और शहर लिखें, जैसे: _\"उज्जैन में स्ट्रीटलाइट बंद है\"_",
    },
    "en": {
        "welcome": "Hello! 🙏 I'm *Jawabdeh*.\n\nTell me your problem and city, for example:\n_\"Drain blocked in our lane in Indore for 5 days\"_\n\nI'll tell you which department is responsible, where to complain, and give you a ready complaint message.\n\nहिंदी के लिए *हिंदी* लिखें।\n_Your chat is not saved; it is forgotten after 30 minutes._",
        "ask_city": "Which city are you in? Type the city name.\n\nCities covered so far: {cities}",
        "ask_problem": "What is the problem? Send a number or describe it in your words:\n\n{menu}",
        "emergency": "🚨 *Call 112 now* (police, fire, ambulance).\nIf someone is in danger, do not wait on an online complaint.",
        "lang_set": "OK, I'll reply in English now.",
        "not_understood": "Sorry, I didn't get that. Tell me the problem and city, e.g. _\"Streetlight not working in Ujjain\"_",
    },
}


@dataclass
class Session:
    city: str | None = None
    problem: str | None = None
    lang: str = "hi"
    details: dict = field(default_factory=dict)
    awaiting: str | None = None  # "city" | "problem"
    lang_locked: bool = False  # user picked a language explicitly
    seen: float = field(default_factory=time.time)


def sender_key(sender: str) -> str:
    return hashlib.sha256((SALT + sender).encode()).hexdigest()[:24]


def guard_details(details: dict, user_text: str) -> dict:
    """Drop anything the model put in that the user did not actually say: numbers
    (phone-like runs) and web addresses that are not in the user's own message."""
    clean = {}
    for k, v in details.items():
        v = re.sub(r"https?://\S+|\b[\w-]+\.(?:gov|nic|com|in|org)\S*", lambda m: m.group(0) if m.group(0) in user_text else "", v)
        v = re.sub(r"\d{4,}", lambda m: m.group(0) if m.group(0) in user_text else "", v)
        v = re.sub(r"\s{2,}", " ", v).strip(" ,.")
        if v:
            clean[k] = v[:200]
    return clean


class Engine:
    def __init__(self, ds: Dataset | None = None, understand=None):
        self.ds = ds or Dataset.load()
        self.understand = understand or make_understander(self.ds)
        self.sessions: dict[str, Session] = {}

    # -- helpers
    def _session(self, sender: str) -> Session:
        now = time.time()
        for k in [k for k, s in self.sessions.items() if now - s.seen > TTL_SECONDS]:
            del self.sessions[k]
        s = self.sessions.setdefault(sender_key(sender), Session())
        s.seen = now
        return s

    def _city_list(self, lang: str) -> str:
        key = "name_hi" if lang == "hi" else "name_en"
        return ", ".join(sorted(c[key] for c in self.ds.cities.values()))

    def _menu(self, lang: str) -> str:
        return "\n".join(f"{i}. {p[lang]}" for i, p in enumerate(self.ds.problems, 1))

    # -- main entry
    def handle(self, sender: str, text: str) -> list[str]:
        s = self._session(sender)
        text = (text or "").strip()
        if not text:
            return [TEXT[s.lang]["not_understood"]]

        # Numbered menu reply
        if s.awaiting == "problem" and text.isdigit() and 1 <= int(text) <= len(self.ds.problems):
            s.problem = self.ds.problems[int(text) - 1]["id"]
            s.awaiting = None
            return self._next(s)

        u: Understanding = self.understand(text, {"city": s.city, "problem": s.problem})

        if u.intent == "set_lang":
            s.lang, s.lang_locked = u.lang, True
            out = [TEXT[s.lang]["lang_set"]]
            if s.city and s.problem:
                out += answer(self.ds, s.city, s.problem, s.lang, s.details)
            return out

        # Keep the earlier language when the reply is just a city name or a word or two.
        if not s.lang_locked and (len(text.split()) > 2 or u.lang == "hi"):
            s.lang = u.lang

        if u.intent == "greeting" and not (u.city or u.problem):
            s.awaiting = None
            return [TEXT[s.lang]["welcome"]]

        if u.problem and u.problem != s.problem:
            s.details = {}
        if u.city:
            s.city = u.city
        if u.problem:
            s.problem = u.problem
        s.details.update(guard_details(u.details, text))

        out: list[str] = []
        if u.emergency:
            out.append(TEXT[s.lang]["emergency"])

        if not (u.city or u.problem) and not u.emergency:
            if s.awaiting == "city":
                return [TEXT[s.lang]["ask_city"].format(cities=self._city_list(s.lang))]
            return [TEXT[s.lang]["not_understood"]]
        return out + self._next(s)

    def _next(self, s: Session) -> list[str]:
        if not s.city:
            s.awaiting = "city"
            return [TEXT[s.lang]["ask_city"].format(cities=self._city_list(s.lang))]
        if not s.problem:
            s.awaiting = "problem"
            return [TEXT[s.lang]["ask_problem"].format(menu=self._menu(s.lang))]
        s.awaiting = None
        msgs = answer(self.ds, s.city, s.problem, s.lang, s.details)
        s.problem, s.details = None, {}  # next message is a fresh problem; city is remembered
        return msgs
