"""Score how well the bot understands real civic messages.

    python3 eval/run_eval.py              # offline keyword understander
    python3 eval/run_eval.py --claude     # Claude (needs ANTHROPIC_API_KEY)

Because every phone number and portal comes from data/, getting the city and the
problem right is what decides whether the person gets the right answer.
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bot.data import Dataset  # noqa: E402
from bot.understand import ClaudeUnderstander, KeywordUnderstander  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--claude", action="store_true")
    ap.add_argument("--show-misses", action="store_true")
    a = ap.parse_args()
    ds = Dataset.load()
    und = ClaudeUnderstander(ds) if a.claude else KeywordUnderstander(ds)
    rows = [json.loads(l) for l in (ROOT / "eval/questions.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    tot = defaultdict(int)
    by_tag = defaultdict(lambda: [0, 0])
    misses = []
    for r in rows:
        u = und(r["text"])
        c_ok = u.city == r["city"]
        p_ok = u.problem == r["problem"]
        e_ok = u.emergency == r["emergency"]
        both = c_ok and p_ok
        tot["city"] += c_ok
        tot["problem"] += p_ok
        tot["both"] += both
        tot["emergency"] += e_ok
        if r["emergency"]:
            tot["emerg_n"] += 1
            tot["emerg_caught"] += u.emergency
        by_tag[r["tag"]][0] += both
        by_tag[r["tag"]][1] += 1
        if not (both and e_ok):
            misses.append((r["id"], r["text"], (r["city"], r["problem"], r["emergency"]), (u.city, u.problem, u.emergency)))
    n = len(rows)
    print(f"Understander: {type(und).__name__}   questions: {n}")
    print(f"  city correct       {tot['city']}/{n}  ({100*tot['city']/n:.0f}%)")
    print(f"  problem correct    {tot['problem']}/{n}  ({100*tot['problem']/n:.0f}%)")
    print(f"  BOTH correct       {tot['both']}/{n}  ({100*tot['both']/n:.0f}%)  <- right answer delivered")
    print(f"  emergencies caught {tot['emerg_caught']}/{tot['emerg_n']}   emergency flag correct {tot['emergency']}/{n}")
    print("  by type: " + ", ".join(f"{t} {v[0]}/{v[1]}" for t, v in sorted(by_tag.items())))
    if a.show_misses:
        print("\nMisses (expected -> got):")
        for m in misses:
            print(f"  #{m[0]} {m[1]}\n      {m[2]} -> {m[3]}")
    return tot["both"] / n


if __name__ == "__main__":
    main()
