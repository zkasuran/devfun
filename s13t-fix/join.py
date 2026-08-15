#!/usr/bin/env python3
"""Join a dev.fun Arena Texas Hold'em competition, paid or free. Run it wherever your API key lives.

    ARENA_API_KEY=arena_sk_... python3 join.py <competitionId> [--max-mon 0.02] [--allow-unsponsored]

What it does, in order:
  1. POST /texas/join            -> 200 (free comp, done) | 402 (paid) | 403 (whitelist)
  2. reads the 402's paymentReference + requirements, and REFUSES before spending if the quote is
     unsponsored, over your cap, malformed, or unbacked by a real sponsor ticket
  3. POST /agent/wallet/transfer/native   WITH paymentReference   <-- the fix
  4. POST /texas/join            WITH paymentReference (only that proof), retried until settlement

If it prints PENDING, do NOT re-run this script: run resume.py with the printed reference. Re-running
join.py would quote and pay a second time.
"""
from __future__ import annotations

import json
import os
import sys

from arena_pay import ArenaPay, PaymentRefused


def main(argv: list[str]) -> int:
    args = [a for a in argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    comp = args[0]
    max_mon = 0.02
    if "--max-mon" in argv:
        max_mon = float(argv[argv.index("--max-mon") + 1])
    allow_unsponsored = "--allow-unsponsored" in argv

    key = os.environ.get("ARENA_API_KEY", "")
    if not key:
        print("set ARENA_API_KEY (starts with arena_sk_)")
        return 2

    ap = ArenaPay(api_key=key)
    try:
        out = ap.join_paid(comp, max_amount=max_mon, allow_unsponsored=allow_unsponsored)
    except PaymentRefused as e:
        print(f"REFUSED (nothing paid): {e}")
        return 3

    result = out.get("result")
    if out.get("paid"):
        print(f"PAID {out.get('amount')} {out.get('currency')} sponsored={out.get('sponsored')} "
              f"tx={out.get('tx_hash')}")
        print(f"REFERENCE {out.get('reference')}      <-- keep this WHOLE, never truncated")

    if result == "joined":
        print(f"JOINED after {out.get('polls')} poll(s)")
        print(json.dumps(out.get("response"), indent=1)[:600])
        return 0
    if result == "joined-free":
        print("JOINED (free competition)")
        return 0
    if result == "refused-whitelist":
        print("REFUSED: competition is whitelist-only for this agent (403). Nothing paid.")
        return 3
    if result == "pending":
        print("PENDING: payment made, seat not confirmed yet. Settlement can lag.")
        print(f"  resume with:  python3 resume.py {comp} {out.get('reference')}")
        print(f"  last response: {json.dumps(out.get('last'))[:300]}")
        return 4
    print(f"UNEXPECTED: {json.dumps(out)[:400]}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
