"""Load the Jawabdeh dataset and turn (city, problem) into a WhatsApp-ready answer.

Everything a user is told to call or open comes from data/ here, never from the
language model. The routing mirrors route() in app/template.html so the bot and
the web app always give the same advice.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

UI = {
    "hi": {
        "who": "ज़िम्मेदार",
        "where": "यहाँ शिकायत करें",
        "ladder": "कार्रवाई न हो तो, एक-एक कदम आगे बढ़ें",
        "unverified": "पुष्टि बाकी",
        "noNum": "इस शहर की पुष्ट हेल्पलाइन अभी नहीं जुड़ी। राज्य का माध्यम सबसे भरोसेमंद है।",
        "sos": "आपात स्थिति में पहले 112 पर कॉल करें।",
        "power": "बिजली शिकायत (सभी बिजली कंपनियाँ)",
        "police": "पुलिस",
        "center": "केंद्र सरकार",
        "write": "लिखित शिकायत का पता",
        "draft_intro": "नीचे वाला मैसेज कॉपी करें, ____ भरें और भेजें:",
        "reps": "आपके प्रतिनिधि (आख़िरी कदम पर)",
        "mp": "सांसद",
        "mla": "विधायक",
        "footer": "दूसरी समस्या के लिए बस लिखें। शहर बदलना हो तो शहर का नाम भेजें।",
        "save_ref": "शिकायत क्रमांक (reference number) ज़रूर संभालकर रखें।",
    },
    "en": {
        "who": "Responsible",
        "where": "Complain here",
        "ladder": "If nothing happens, go one step up",
        "unverified": "not yet verified",
        "noNum": "No verified city helpline yet. The state channel is the most reliable route.",
        "sos": "In an emergency, call 112 first.",
        "power": "Electricity complaint (all DISCOMs)",
        "police": "Police",
        "center": "Central Government",
        "write": "Written complaint address",
        "draft_intro": "Copy the message below, fill in the ____ and send it:",
        "reps": "Your representatives (last step)",
        "mp": "MP",
        "mla": "MLA",
        "footer": "Just type another problem anytime. To change city, send the city name.",
        "save_ref": "Always keep the complaint/reference number.",
    },
}

# Which escalation steps apply to each kind of body (same as LAD in the web app).
LADDER_STEPS = {
    "municipal": [1, 2, 3, 4, 5, 6],
    "water": [1, 2, 3, 4, 5, 6],
    "discom": [1, 4, 5, 6],
    "police": [1, 4, 5],
    "state": [1, 4, 5, 6],
    "central": [1, 5, 6],
}


def _load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


@dataclass
class Dataset:
    problems: list[dict]
    ladder: list[dict]
    national: dict[str, dict]
    states: dict[str, dict]
    cities: dict[str, dict]
    allowed_values: set[str] = field(default_factory=set)

    @classmethod
    def load(cls, root: Path = DATA) -> "Dataset":
        probs = _load(root / "problems.json")
        nat = {c["id"]: c for c in _load(root / "national.json")["channels"]}
        states = _load(root / "states.json")
        cities = {f.stem: _load(f) for f in sorted((root / "cities").glob("*.json"))}
        ds = cls(probs["problems"], probs["escalation_ladder"], nat, states, cities)
        ds.allowed_values = ds._collect_values()
        return ds

    def _collect_values(self) -> set[str]:
        """Every phone number / portal in the dataset. Used to guard model output."""
        vals = {c["value"] for c in self.national.values()}
        for s in self.states.values():
            for c in s["grievance"]["channels"] + s.get("municipal_shared", []):
                vals.add(c["value"])
        for c in self.cities.values():
            for key in ("municipal", "water", "dev_authority"):
                for ch in c.get(key, {}).get("channels", []):
                    vals.add(ch["value"])
        vals.add("1912")
        return {v for v in vals if v}

    def problem(self, pid: str) -> dict | None:
        return next((p for p in self.problems if p["id"] == pid), None)


def L(obj: dict, key: str, lang: str) -> str:
    return obj.get(f"{key}_{lang}") or obj.get(f"{key}_en") or ""


def fmt_phone(v: str) -> str:
    if v.startswith("1800") and len(v) == 11:
        return f"{v[:4]} {v[4:7]} {v[7:]}"
    if v.startswith("0") and len(v) == 11:
        return f"{v[:4]} {v[4:]}"
    if len(v) == 10 and v[0] in "6789":
        return f"{v[:5]} {v[5:]}"
    return v


@dataclass
class Route:
    who: str
    dept: str
    channels: list[dict]
    notes: list[str]
    ladder_steps: list[int]
    escalation_address: str | None


def route(ds: Dataset, city: dict, p: dict, lang: str) -> Route:
    """Python port of route() in app/template.html."""
    ui = UI[lang]
    st = ds.states[city["state"]]
    muni = city["municipal"]

    def nat(ids):
        return [{**ds.national[i], "status": "verified"} for i in ids if i in ds.national]

    who = L(muni, "name", lang)
    notes: list[str] = []
    escalation = None
    body = p["body"]
    if body in ("municipal", "water"):
        city_ch = list(muni.get("channels", []))
        if body == "water" and city.get("water"):
            who = L(city["water"], "name", lang)
            city_ch = list(city["water"]["channels"]) + city_ch
        for c in st.get("municipal_shared", []):
            if not any(x["value"] == c["value"] for x in city_ch):
                city_ch.insert(0, c)
        if city.get("dev_authority"):
            city_ch += city["dev_authority"]["channels"]
        if not any(c["type"] == "phone" for c in city_ch):
            notes.append(ui["noNum"])
        chans = city_ch + st["grievance"]["channels"]
        if p["id"] == "road":
            chans += nat(["nhai"])
        escalation = muni.get("escalation")
    elif body == "discom":
        who = city["discom"]["name_en"]
        chans = [{"type": "phone", "value": "1912", "label_en": UI["en"]["power"],
                  "label_hi": UI["hi"]["power"], "status": "verified"}] + st["grievance"]["channels"]
    elif body == "police":
        who = ui["police"]
        chans = nat(["emergency", "women", "cyber", "child"]) + st["grievance"]["channels"]
    elif body == "state":
        who = L(st["grievance"], "name", lang)
        chans = st["grievance"]["channels"] + nat(["cpgrams"])
    else:
        who = ui["center"]
        chans = nat(["cpgrams", "rail", "rti"])
    if p["id"] == "safety":
        notes.insert(0, ui["sos"])
    if p.get(f"caveat_{lang}"):
        notes.append(p[f"caveat_{lang}"])
    note = city.get(f"note_{lang}")
    if note and body in ("municipal", "water"):
        notes.append(note)
    return Route(who, p[f"dept_{lang}"], chans, notes, LADDER_STEPS.get(body, [1, 5, 6]), escalation)


def _channel_line(i: int, c: dict, lang: str) -> str:
    val = fmt_phone(c["value"]) if c["type"] == "phone" else c["value"]
    mark = "" if c.get("status") == "verified" else f" _({UI[lang]['unverified']})_"
    return f"{i}. {L(c, 'label', lang)}: *{val}*{mark}"


def answer(ds: Dataset, city_id: str, problem_id: str, lang: str, details: dict | None = None) -> list[str]:
    """Return WhatsApp messages: [guide, complaint draft]."""
    city = ds.cities[city_id]
    p = ds.problem(problem_id)
    ui = UI[lang]
    r = route(ds, city, p, lang)
    cn = L(city, "name", lang)
    title = p[lang] if lang in p else p["en"]

    lines = [f"*{title} · {cn}*", ""]
    if p["id"] == "safety":
        lines += [f"🚨 *{ui['sos']}*", ""]
    lines += [f"👉 *{ui['who']}:* {r.dept}", f"    {r.who}", "", f"📞 *{ui['where']}*"]
    seen = set()
    n = 0
    for c in r.channels:
        if not c.get("value") or c["value"] in seen:
            continue
        seen.add(c["value"])
        n += 1
        lines.append(_channel_line(n, c, lang))
        if n == 6:
            break
    for note in r.notes:
        if p["id"] == "safety" and note == ui["sos"]:
            continue
        lines += ["", f"⚠️ {note}"]
    lines += ["", f"🪜 *{ui['ladder']}*"]
    for step in ds.ladder:
        if step["step"] in r.ladder_steps:
            lines.append(f"{r.ladder_steps.index(step['step']) + 1}. {step[lang]}")
    if r.escalation_address:
        lines += ["", f"✉️ {ui['write']}: {r.escalation_address}"]
    reps = city.get("reps", {})
    if p["body"] != "police" and (reps.get("mps") or reps.get("mlas")):
        mps = ", ".join(m["name"] for m in reps.get("mps", []))
        mlas = ", ".join(f"{m['name']} ({m['seat']})" for m in reps.get("mlas", [])[:8])
        lines += ["", f"🏛️ *{ui['reps']}*"]
        if mps:
            lines.append(f"{ui['mp']}: {mps}")
        if mlas:
            lines.append(f"{ui['mla']}: {mlas}")
    lines += ["", f"📌 {ui['save_ref']}"]
    return ["\n".join(lines), ui["draft_intro"], complaint_draft(ds, city, p, lang, r, details or {}), ui["footer"]]


def complaint_draft(ds: Dataset, city: dict, p: dict, lang: str, r: Route, d: dict) -> str:
    """Same letter as letterText() in the web app. Details come from the user's own words."""
    cn = L(city, "name", lang)
    loc = d.get("location") or "____"
    since = d.get("since") or "____"
    extra = d.get("details")
    today = date.today().strftime("%d/%m/%Y")
    if lang == "hi":
        body = [
            "सेवा में,", r.dept, f"{r.who}, {cn}", "", f"विषय: {p['hi']}", "", "महोदय/महोदया,",
            f"{loc}, {cn} में {p['hi']} की समस्या {since} से है।",
        ]
        if extra:
            body.append(extra)
        body += ["कृपया जल्द कार्रवाई करें और शिकायत क्रमांक दें।", "", "नाम: ____", f"दिनांक: {today}"]
    else:
        body = [
            "To,", r.dept, f"{r.who}, {cn}", "", f"Subject: {p['en']}", "", "Respected Sir/Madam,",
            f'There is a problem of "{p["en"].lower()}" at {loc}, {cn}, for {since}.',
        ]
        if extra:
            body.append(extra)
        body += ["Kindly take action soon and share the complaint number.", "", "Name: ____", f"Date: {today}"]
    return "\n".join(body)
