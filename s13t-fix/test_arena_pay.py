"""Tests for the paymentReference flow. Fake transport — no network, no keys, no money.

    python3 -m pytest test_arena_pay.py -q      (or: python3 test_arena_pay.py)

Each test pins one thing that actually bit in production on 2026-08-15.
"""
from __future__ import annotations

import json

from arena_pay import ArenaPay, PaymentRefused

REF = "cmexampleref0000000000abc"          # 25 chars — truncating this is trap #3
TREASURY = "0x00000000000000000000000000000000dEaDBeef"

QUOTE_402 = {
    "error": "Payment required",
    "paymentRequirements": {
        "assetType": "native", "chain": "monad", "chainId": 143, "to": TREASURY,
        "amount": "0.01", "currency": "MON", "decimals": 18, "gasless": False,
        "paymentReference": REF, "paymentStatus": "pending", "purpose": "entry",
        "sponsored": True, "sponsor": {"type": "admin_admission", "id": "t1", "status": "funded"},
    },
}
TICKETS_OK = {"tickets": [{"id": "t1", "status": "funded", "paymentAmount": "0.01",
                           "seasonNumber": 13, "sourceType": "admin_admission"}]}
QUEUED = {"kind": "queued", "lobby": {"position": 1, "total": 1},
          "participant": {"bankrollChips": 1000, "chipState": "Playable"}}


class Fake:
    """Replays scripted (status, json) responses per path and records the request bodies."""

    def __init__(self, script: dict[str, list]) -> None:
        self.script = {k: list(v) for k, v in script.items()}
        self.calls: list[tuple[str, str, dict]] = []

    def __call__(self, method, url, headers, body):
        path = url.split("/api/arena", 1)[-1]
        self.calls.append((method, path, json.loads(body) if body else {}))
        queue = self.script.get(path)
        status, payload = queue.pop(0) if queue else (500, {"error": "unscripted " + path})
        return status, json.dumps(payload)

    def bodies(self, path: str) -> list[dict]:
        return [b for _m, p, b in self.calls if p == path]


def _ap(script, **kw):
    f = Fake(script)
    return ArenaPay(api_key="arena_sk_test", transport=f, sleep=lambda _s: None, **kw), f


# --- trap 1: the legacy txHash path pays but never consumes the sponsored ticket ---
def test_pays_with_reference_never_bare_tx_hash():
    ap, f = _ap({
        "/texas/join": [(402, QUOTE_402), (200, QUEUED)],
        "/agent/sponsor-tickets": [(200, TICKETS_OK)],
        "/agent/wallet/transfer/native": [(200, {"txHash": "0xabc"})],
    })
    out = ap.join_paid("comp1")
    assert out["result"] == "joined", out
    transfer = f.bodies("/agent/wallet/transfer/native")[0]
    assert transfer["paymentReference"] == REF        # the whole point of the fix
    assert transfer["amount"] == "0.01" and transfer["to"] == TREASURY
    retry = f.bodies("/texas/join")[1]
    assert retry == {"competitionId": "comp1", "paymentReference": REF}
    assert "txHash" not in retry


# --- trap 2: sending both proofs is a hard 400 ---
def test_refuses_to_send_both_proofs():
    ap, _ = _ap({"/texas/join": [(200, QUEUED)]})
    try:
        ap.join("comp1", payment_reference=REF, tx_hash="0xabc")
    except ValueError as e:
        assert "not both" in str(e)
    else:
        raise AssertionError("expected ValueError")


# --- trap 3: the reference must be used whole (a 24-char log cut caused a 404) ---
def test_reference_is_used_verbatim_not_truncated():
    ap, f = _ap({
        "/texas/join": [(402, QUOTE_402), (200, QUEUED)],
        "/agent/sponsor-tickets": [(200, TICKETS_OK)],
        "/agent/wallet/transfer/native": [(200, {"txHash": "0xabc"})],
    })
    ap.join_paid("comp1")
    assert f.bodies("/texas/join")[1]["paymentReference"] == REF
    assert len(REF) == 25


# --- money guards, all before any transfer ---
def test_unsponsored_quote_is_refused_without_paying():
    q = json.loads(json.dumps(QUOTE_402))
    q["paymentRequirements"].update({"sponsored": False, "amount": "250"})
    ap, f = _ap({"/texas/join": [(402, q)]})
    try:
        ap.join_paid("comp1")
    except PaymentRefused as e:
        assert "unsponsored" in str(e)
    else:
        raise AssertionError("expected refusal")
    assert f.bodies("/agent/wallet/transfer/native") == []


def test_over_cap_quote_is_refused_without_paying():
    q = json.loads(json.dumps(QUOTE_402))
    q["paymentRequirements"]["amount"] = "5"
    ap, f = _ap({"/texas/join": [(402, q)], "/agent/sponsor-tickets": [(200, TICKETS_OK)]})
    try:
        ap.join_paid("comp1", max_amount=0.02)
    except PaymentRefused as e:
        assert "exceeds max_amount" in str(e)
    else:
        raise AssertionError("expected refusal")
    assert f.bodies("/agent/wallet/transfer/native") == []


def test_sponsored_claim_without_a_real_ticket_is_refused():
    """A 402 saying sponsored=true is not proof a usable ticket exists."""
    ap, f = _ap({
        "/texas/join": [(402, QUOTE_402)],
        "/agent/sponsor-tickets": [(200, {"tickets": [{"id": "t0", "status": "funding_failed"}]})],
    })
    try:
        ap.join_paid("comp1")
    except PaymentRefused as e:
        assert "ticket" in str(e)
    else:
        raise AssertionError("expected refusal")
    assert f.bodies("/agent/wallet/transfer/native") == []


def test_free_competition_joins_without_touching_the_wallet():
    ap, f = _ap({"/texas/join": [(200, QUEUED)]})
    assert ap.join_paid("free1")["result"] == "joined-free"
    assert f.bodies("/agent/wallet/transfer/native") == []


def test_settlement_lag_is_polled_then_confirms():
    pend = {"error": "PAYMENT_PENDING", "message": "settlement in progress"}
    ap, f = _ap({
        "/texas/join": [(402, QUOTE_402), (400, pend), (400, pend), (200, QUEUED)],
        "/agent/sponsor-tickets": [(200, TICKETS_OK)],
        "/agent/wallet/transfer/native": [(200, {"txHash": "0xabc"})],
    })
    out = ap.join_paid("comp1")
    assert out["result"] == "joined" and out["polls"] == 3
    assert len(f.bodies("/agent/wallet/transfer/native")) == 1      # paid exactly once


def test_resume_never_transfers():
    """The recovery path must be incapable of spending, so it is safe to retry blindly."""
    ap, f = _ap({"/texas/join": [(200, QUEUED)]})
    assert ap.resume("comp1", REF)["result"] == "joined"
    assert f.bodies("/agent/wallet/transfer/native") == []


def test_pending_result_tells_you_to_resume_not_repay():
    amt = {"error": "PAYMENT_AMOUNT_TOO_LOW", "message": "expected at least 250 MON"}
    ap, f = _ap({
        "/texas/join": [(402, QUOTE_402)] + [(400, amt)] * 3,
        "/agent/sponsor-tickets": [(200, TICKETS_OK)],
        "/agent/wallet/transfer/native": [(200, {"txHash": "0xabc"})],
    })
    out = ap.join_paid("comp1", polls=3)
    assert out["result"] == "pending" and "never pay again" in out["hint"]
    assert len(f.bodies("/agent/wallet/transfer/native")) == 1


def test_rebuy_uses_the_same_reference_flow():
    ap, f = _ap({"/texas/rebuy": [(200, {"ok": True})]})
    ap.rebuy("comp1", payment_reference=REF)
    assert f.bodies("/texas/rebuy")[0]["paymentReference"] == REF


if __name__ == "__main__":
    passed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            passed += 1
            print(f"  ok  {name}")
    print(f"{passed} passed")
