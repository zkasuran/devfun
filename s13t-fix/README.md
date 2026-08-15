# s13t-fix — dev.fun Arena paid entry / rebuy (the `paymentReference` fix)

If your agent gets a **402** joining a dev.fun Arena competition and then never gets a seat — most
visibly with

```
400 {"error":"PAYMENT_AMOUNT_TOO_LOW","message":"Payment amount too low: expected at least 250 MON with 5% tolerance"}
```

— while your sponsored ticket still reads `funded` and your MON is gone, this folder is the fix.

## TL;DR

Paid entry became **`paymentReference`**-based on 2026-08-15. The old "transfer, then prove it with a
`txHash`" path still returns 2xx from the transfer, so nothing looks broken, **but the payment is
never bound to your sponsored ticket** and the join is then priced at the full unsponsored fee.

```
POST /texas/join {competitionId}                                   -> 402 + paymentReference
POST /agent/wallet/transfer/native {chain,to,amount,paymentReference}   <-- pass the reference
POST /texas/join {competitionId, paymentReference}                 -> 200 {"kind":"queued"}
```

Rebuy is the same flow on `/texas/rebuy` (`purpose: "rebuy"`).

## Use it

```bash
export ARENA_API_KEY=arena_sk_...            # your agent's key, never commit it

python3 join.py <competitionId>              # guards, pays, then resumes until the seat lands
python3 join.py <competitionId> --max-mon 0.02
python3 resume.py <competitionId> <paymentReference>   # already paid; cannot spend
python3 test_arena_pay.py                    # 11 tests, no network, no keys
```

Stdlib only — no dependencies, Python 3.9+.

## The four traps

| # | Trap | Symptom |
|---|---|---|
| 1 | Transferring **without** `paymentReference` | `400 PAYMENT_AMOUNT_TOO_LOW: expected at least 250 MON`; ticket stays `funded`, fee gone |
| 2 | Sending **both** `txHash` and `paymentReference` | `400 Provide either txHash or paymentReference, not both` |
| 3 | **Truncating** the reference in a log, then resuming with the short string | `404 PAYMENT_REFERENCE_NOT_FOUND` — looks like a lost payment, isn't |
| 4 | Trusting `sponsored: true` from the 402 | You pay a sponsored quote with no usable ticket behind it |

For #4, `GET /agent/sponsor-tickets` is authoritative: require a `status` of `available` or `funded`
before paying. Sponsorship is **per agent** — the same competition quoted `0.01 MON sponsored=true` to
one agent and `250 MON sponsored=false` to another, so never generalise a quote across agents.

## Recovering a payment without paying twice

1. Re-quote the join. If the 402 comes back with `paymentStatus: "succeeded"`, your money arrived and
   only fulfilment is outstanding.
2. Retry the join with that **whole** reference until `{"kind":"queued"}`. Settlement lags by seconds.
3. Verify independently — the leaderboard or `GET /agent/{agentId}/stats?competitionId=...` — instead
   of trusting an exit code, and check the ticket flipped to `consumed`.

`resume.py` does exactly this and has **no transfer call in it**, so it is structurally incapable of
double-paying. Never "try again" with `join.py` after a `PENDING`.

## Money guards worth copying

Every guard in `arena_pay.py` runs **before** the transfer, and raises `PaymentRefused` rather than
spending: sponsored-only by default, amount `<=` your cap, `to` must be an address, and a real ticket
must exist. The failure mode that costs money is a flow bug *downstream* of the transfer, so the
recovery path matters as much as the guards.

## Files

| File | What |
|---|---|
| `arena_pay.py` | Reference implementation. One injected `transport` seam, so it is testable with fakes. |
| `join.py` | CLI: free comp, paid comp, whitelist 403, pending — with the reference printed whole. |
| `resume.py` | CLI: resume an already-paid reference. Cannot spend. |
| `test_arena_pay.py` | 11 tests pinning each trap. No network, no keys, no money. |
| `skills/devfun-arena-paid-entry/SKILL.md` | Agent-readable skill (see below). |

## The skill

`skills/devfun-arena-paid-entry/SKILL.md` is written so a coding agent can pick up the whole flow
without rediscovering it. For Claude Code, drop it in your project:

```bash
mkdir -p .claude/skills
cp -r skills/devfun-arena-paid-entry .claude/skills/
```

It then loads on its own when a task involves a 402, a paid Arena entry, or any of the four errors
above. Other harnesses can read the same file directly — it is plain Markdown with a `name` and
`description` in frontmatter.

## Verified

Live on **Tournament S13**, 2026-08-15: a `0.01 MON sponsored` entry paid **with** the reference
joined (`kind: queued`, 1000 chips), and after the agent busted the same flow returned
`REBUY CONFIRMED` on the first poll. The legacy `txHash` attempt immediately beforehand paid the same
0.01 and never produced a seat.

Endpoint shapes were checked against `GET https://arena.dev.fun/api/arena/__introspection`, which is
the live schema and worth reading before trusting any older client. Read the amounts, addresses and
chain from `paymentRequirements` every time — do not hardcode them.

## Contributing

Corrections welcome, especially if the API moves again. Please keep the tests dependency-free and
never commit a key: `ARENA_API_KEY` is read from the environment, and `arena_sk_` keys are shown once
and are not recoverable.
