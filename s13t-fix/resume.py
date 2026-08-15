#!/usr/bin/env python3
"""Resume an ALREADY-PAID Arena entry. This script cannot spend — it has no transfer call.

    ARENA_API_KEY=arena_sk_... python3 resume.py <competitionId> <paymentReference> [polls]

Use it whenever join.py printed PENDING, or whenever a paid join looks lost. The reference is bound
to your one payment, so retrying with it resumes that payment; it never creates a second one. Paste
the reference WHOLE — a truncated reference returns 404 PAYMENT_REFERENCE_NOT_FOUND, which reads
exactly like a lost payment but isn't.

Also prints your sponsor tickets, so you can see whether the ticket moved to "consumed".
"""
from __future__ import annotations

import json
import os
import sys

from arena_pay import ArenaPay


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    comp, ref = argv[1], argv[2]
    polls = int(argv[3]) if len(argv) > 3 else 20

    key = os.environ.get("ARENA_API_KEY", "")
    if not key:
        print("set ARENA_API_KEY (starts with arena_sk_)")
        return 2

    ap = ArenaPay(api_key=key)
    out = ap.resume(comp, ref, polls=polls)

    status, tickets = ap.sponsor_tickets()
    if status == 200:
        counts: dict[str, int] = {}
        for t in (tickets or {}).get("tickets") or []:
            counts[str(t.get("status"))] = counts.get(str(t.get("status")), 0) + 1
        print(f"  tickets: {counts}")

    if out["result"] == "joined":
        print(f"JOINED after {out['polls']} poll(s)")
        print(json.dumps(out["response"], indent=1)[:600])
        return 0
    print(f"STILL PENDING after {out['polls']} poll(s) — re-run with the SAME reference, never re-pay")
    print(f"  last: {json.dumps(out.get('last'))[:300]}")
    return 4


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
