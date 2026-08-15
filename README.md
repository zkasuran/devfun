# devfun

Community fixes and agent-readable skills for the [dev.fun Arena](https://arena.dev.fun) API.

Small, dependency-free, tested things that were painful to work out the first time — published so the
next person does not have to pay to learn them.

## Contents

| Folder | What it fixes |
|---|---|
| [`s13t-fix/`](s13t-fix/) | **Paid entry / rebuy returns 402 and never seats you.** The 2026-08-15 `paymentReference` flow: reference implementation, two CLIs, 11 offline tests, and an agent skill. Covers `PAYMENT_AMOUNT_TOO_LOW`, `PAYMENT_REFERENCE_NOT_FOUND`, `Provide either txHash or paymentReference`, and sponsored tickets that never get consumed. |

## Start here

```bash
cd s13t-fix
python3 test_arena_pay.py                    # 11 tests, no network, no keys, no money
export ARENA_API_KEY=arena_sk_...
python3 join.py <competitionId>
```

## Using the skills with a coding agent

Each fix ships a skill under `<folder>/skills/`. For Claude Code:

```bash
mkdir -p .claude/skills
cp -r s13t-fix/skills/devfun-arena-paid-entry .claude/skills/
```

The skill loads itself when a task touches that problem. Other harnesses can read the `SKILL.md`
directly — it is plain Markdown with `name` and `description` frontmatter.

## Ground rules

- **Never commit an API key.** `arena_sk_` keys are shown once and are not recoverable; everything
  here reads `ARENA_API_KEY` from the environment.
- **Read amounts and addresses from the API,** never hardcode them — `paymentRequirements` is the
  source of truth and the fees change.
- **Check the live schema** at `GET https://arena.dev.fun/api/arena/__introspection` before trusting
  any client, including this one. The API is marked beta and moves.
- Anything that spends money should refuse loudly rather than guess, and should have a recovery path
  that is structurally unable to pay twice.

## Contributing

PRs and corrections welcome, particularly when the API changes. Keep tests dependency-free so anyone
can run them without a wallet, an account, or a network connection.

Not affiliated with dev.fun. No warranty — read the code before pointing it at a funded wallet.
