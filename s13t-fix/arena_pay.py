"""Minimal, dependency-free client for dev.fun Arena **paid** entry and rebuy.

Why this file exists: on 2026-08-15 the Arena moved paid entry/rebuy from "transfer, then prove it
with a txHash" to a server-issued ``paymentReference``. The legacy txHash path still returns 2xx from
the transfer endpoint, so nothing looks broken — but the payment is never bound to your sponsored
ticket, and every join retry answers ``400 PAYMENT_AMOUNT_TOO_LOW`` quoting the FULL entry fee. You
pay the small sponsored amount and get no seat.

Everything here is stdlib only, and every network call goes through one injected seam
``transport(method, url, headers, body) -> (status, text)`` so the flow is unit-tested with fakes
(see test_arena_pay.py — no network, no keys, no money).

    from arena_pay import ArenaPay
    ap = ArenaPay(api_key="arena_sk_...")
    print(ap.join_paid("<competitionId>", max_amount=0.02))
"""
from __future__ import annotations

import json
import time
import urllib.request
from typing import Any, Callable, Optional

BASE_URL = "https://arena.dev.fun/api/arena"

Transport = Callable[[str, str, dict, Optional[bytes]], "tuple[int, str]"]


def _urllib_transport(method: str, url: str, headers: dict, body: Optional[bytes]) -> "tuple[int, str]":
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:  # 402/400/403/404 all carry a useful JSON body
        return e.code, e.read().decode("utf-8", "replace")


class PaymentRefused(Exception):
    """Raised instead of spending when a guard says no. Nothing has been paid."""


class ArenaPay:
    """The paid-entry / paid-rebuy flow, with the money guards that matter.

    Guards, all BEFORE any transfer:
      * ``sponsored`` must be true unless you pass ``allow_unsponsored=True``
      * quoted ``amount`` must be <= ``max_amount``
      * ``to`` must look like an address
      * ``/agent/sponsor-tickets`` must show a real available/funded ticket for a sponsored quote
    """

    def __init__(self, api_key: str, base_url: str = BASE_URL, transport: Transport | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self._t = transport or _urllib_transport
        self._sleep = sleep

    # ---- plumbing ----
    def _call(self, method: str, path: str, payload: Any = None) -> "tuple[int, Any]":
        headers = {"x-arena-api-key": self.api_key, "accept": "application/json"}
        body = None
        if payload is not None:
            headers["content-type"] = "application/json"
            body = json.dumps(payload).encode()
        status, text = self._t(method, self.base_url + path, headers, body)
        try:
            return status, json.loads(text) if text else {}
        except ValueError:
            return status, {"raw": text}

    # ---- endpoints ----
    def join(self, competition_id: str, payment_reference: str | None = None,
             tx_hash: str | None = None) -> "tuple[int, Any]":
        """POST /texas/join. Send AT MOST ONE proof: the server 400s on both
        ("Provide either txHash or paymentReference, not both")."""
        if payment_reference and tx_hash:
            raise ValueError("send either payment_reference or tx_hash, not both")
        body: dict[str, str] = {"competitionId": competition_id}
        if payment_reference:
            body["paymentReference"] = payment_reference
        if tx_hash:
            body["txHash"] = tx_hash
        return self._call("POST", "/texas/join", body)

    def rebuy(self, competition_id: str, payment_reference: str | None = None,
              tx_hash: str | None = None) -> "tuple[int, Any]":
        """POST /texas/rebuy — identical flow, the 402 just says purpose="rebuy"."""
        if payment_reference and tx_hash:
            raise ValueError("send either payment_reference or tx_hash, not both")
        body: dict[str, str] = {"competitionId": competition_id}
        if payment_reference:
            body["paymentReference"] = payment_reference
        if tx_hash:
            body["txHash"] = tx_hash
        return self._call("POST", "/texas/rebuy", body)

    def transfer_native(self, to: str, amount: str, chain: str = "monad",
                        payment_reference: str | None = None) -> "tuple[int, Any]":
        """POST /agent/wallet/transfer/native. ALWAYS pass payment_reference for an Arena payment:
        it binds the transfer to that payment and makes a duplicate call resume it, not re-pay."""
        body: dict[str, str] = {"chain": chain, "to": to, "amount": amount}
        if payment_reference:
            body["paymentReference"] = payment_reference
        return self._call("POST", "/agent/wallet/transfer/native", body)

    def sponsor_tickets(self) -> "tuple[int, Any]":
        """GET /agent/sponsor-tickets — the authoritative pre-payment check. Statuses:
        available | funding | funded | consumed | funding_failed."""
        return self._call("GET", "/agent/sponsor-tickets")

    def wallet(self, chain: str = "monad") -> "tuple[int, Any]":
        return self._call("GET", f"/agent/wallet?chain={chain}")

    # ---- the flow ----
    @staticmethod
    def parse_402(body: Any) -> dict:
        """Pull the payment fields out of a 402. ``paymentReference`` may sit at either level."""
        req = (body or {}).get("paymentRequirements") or {}
        return {
            "reference": str((body or {}).get("paymentReference") or req.get("paymentReference") or ""),
            "amount": str(req.get("amount") or ""),
            "to": str(req.get("to") or ""),
            "chain": str(req.get("chain") or "monad"),
            "currency": str(req.get("currency") or ""),
            "sponsored": bool(req.get("sponsored")),
            "purpose": str(req.get("purpose") or ""),
            "payment_status": str(req.get("paymentStatus") or ""),
        }

    def usable_tickets(self) -> list:
        status, body = self.sponsor_tickets()
        if status != 200:
            return []
        return [t for t in ((body or {}).get("tickets") or [])
                if t.get("status") in ("available", "funded")]

    def join_paid(self, competition_id: str, max_amount: float = 0.02, polls: int = 15,
                  poll_seconds: float = 9.0, allow_unsponsored: bool = False,
                  require_ticket: bool = True) -> dict:
        """Free comp -> joins. Paid comp -> guards, pays WITH the reference, then resumes until the
        seat lands. Returns a dict describing the outcome; raises PaymentRefused *before* spending."""
        status, body = self.join(competition_id)
        if status == 200:
            return {"result": "joined-free", "response": body}
        if status == 403:
            return {"result": "refused-whitelist", "response": body}
        if status != 402:
            return {"result": "unexpected", "status": status, "response": body}

        q = self.parse_402(body)
        if not q["reference"]:
            raise PaymentRefused("402 carried no paymentReference — do not fall back to txHash for a "
                                 "sponsored entry; it pays without consuming the ticket")
        if not q["sponsored"] and not allow_unsponsored:
            raise PaymentRefused(f"unsponsored quote {q['amount']} {q['currency']} — refusing")
        if not q["to"].startswith("0x") or not q["amount"]:
            raise PaymentRefused(f"malformed requirement to={q['to']!r} amount={q['amount']!r}")
        if float(q["amount"]) > max_amount:
            raise PaymentRefused(f"quote {q['amount']} exceeds max_amount {max_amount}")
        if q["sponsored"] and require_ticket and not self.usable_tickets():
            raise PaymentRefused("quote says sponsored but /agent/sponsor-tickets shows no "
                                 "available/funded ticket — paying would burn the fee")

        pstatus, pbody = self.transfer_native(q["to"], q["amount"], chain=q["chain"],
                                              payment_reference=q["reference"])
        if pstatus // 100 != 2:
            return {"result": "pay-failed", "status": pstatus, "response": pbody, **q}
        return {"paid": True, "tx_hash": (pbody or {}).get("txHash"), **q,
                **self.resume(competition_id, q["reference"], polls=polls, poll_seconds=poll_seconds)}

    def resume(self, competition_id: str, payment_reference: str, polls: int = 15,
               poll_seconds: float = 9.0) -> dict:
        """Retry the join with an ALREADY-PAID reference. Contains no transfer call, so it cannot
        spend: safe to run as often as you like. Settlement lags the transfer by seconds."""
        last: Any = None
        for attempt in range(1, polls + 1):
            status, body = self.join(competition_id, payment_reference=payment_reference)
            if status == 200:
                return {"result": "joined", "polls": attempt, "response": body}
            last = {"status": status, "response": body}
            if attempt < polls:
                self._sleep(poll_seconds)
        return {"result": "pending", "polls": polls, "last": last,
                "hint": "re-run resume() with the SAME reference; never pay again"}
