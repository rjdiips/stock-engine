# Stage 4 data vintage and release review

The [registration](HOLDOUT.md) remains sealed. This workflow runs offline.
Preparing and approving a vintage never starts a strategy or reserves a look.
All development decisions are simulated, including decisions entered by hand.

## Development rehearsal

```powershell
uv run python -m quant.stage4.release rehearse --dry-run
```

The parent directory of the printed release is the vintage ID. Use that ID to
verify the handoff and optionally run the [joint rehearsal](STAGE4_RUNNER.md).

```powershell
uv run python -m quant.stage4.release check --dry-run --id <id>
uv run python -m quant.stage4 --dry-run --release-id <id>
```

To exercise each step separately, replace the first command with the sequence
below. Read the files and compare each printed SHA-256 before proceeding.

```powershell
uv run python -m quant.stage4.release prepare --dry-run
uv run python -m quant.stage4.release review --dry-run --id <id> --expected <vintage-sha256> --note "Calendar and event review exercise"
uv run python -m quant.stage4.release approve --dry-run --id <id> --expected <review-sha256> --note "Release exercise"
```

Use `reject` in place of `review` for an unresolved issue. A rejection ends
that case. Preserve incomplete or rejected directories and start a new case
after resolving the issue. Each record is created once. Any missing or changed
required input blocks the handoff. A dry runner without an ID remains available
for a standalone development replay.

## What to review

Under `runs/stage4-vintages/dry/<id>/` inspect the following files.

| File | Evidence |
| --- | --- |
| `inputs.zip` | Dated equity archives, annual action files, PIT manifest and tables, exceptions, bounded TRI and Python source excluding the independent pins |
| `inventory.json` | SHA-256 by source, table and code file, plus mapped notices and dispositions |
| `vintage.json` | Scope, roles, destination, inventory and archive hashes, calendar counts, benchmark and rights hashes, exception dispositions |
| `review.json` | Reviewer, UTC time, rationale, decision and exact vintage digest |
| `release.json` | Access evidence, scoped approval, review digest and runner input hashes |

1. Verify the original registration and development evidence. Confirm both
   frozen roles, the snapshot dates and the destination. The workflow reads
   only named ZIPs for verified sessions and annual actions for those years.
   The development TRI reader stops at the last calendar row. The mixed-year
   calendar audit is excluded. Legacy hashes in the PIT manifest are metadata.
2. Reconcile annual counts and dates against exchange sessions. Preparation
   confirms active EQ trading each day, matches TRI dates and reproduces the
   entire roster, scaled bars, corporate actions and exceptions using the
   original PIT rules. Check for omissions shared by the benchmark and source
   calendar independently before any real approval.
3. Review issuer continuity, material events and entitlements. Inspect every
   exception against source records. A stop-if-held entry retains the engine's
   hard stop. No review can waive a missing held price, unresolved material
   event, unknown held offer or accounting discrepancy. Resolve any required
   supplement under the original protocol before a look.
4. Record the review basis and evidence references. An independent approver
   checks the bundle and review digest. Each transition rechecks the original
   lock, current inputs, source hashes, code and archive. The runner checks
   the chain before reservation and records the release in `reserved.json`.

## Registered access remains disabled

No command generates authorization, edits pins, builds an extension or
installs a release. Both pins in `src/quant/stage4/trust.py` are unset. M5.2 also requires an
[independent custody directory](M52.md#failure-and-custody-rules) bound by
`custody_root` and `custody_sha256` in the separately pinned access record.
The following describes the future operator handoff only.

- After the complete registered window and explicit permission, an independent
  operator would archive the authorization in `configs/experiments/stage4-access.json`
  and pin its exact SHA-256 as `ACCESS_DIGEST`. Required fields are the original
  `registration` digest, exact `roles` and `window`, `dry_run=false`,
  `authorized=true`, `complete_window_available=true`, an independently reviewed
  full-calendar `sessions_sha256` as described in [M5.1](M51.md), the written
  `authorization` and ISO `authorized_on` after the window and no later than today.
- Registered preparation requires a separately prepared `data/pit_stage4`
  with a standalone benchmark ending at the last session. Registered cases
  have a separate directory. The manual steps use `--registered`. Review and
  approval require distinct `--actor` names, `--note` and the exact `--expected`
  digest. Automatic rehearsal is unavailable.
- After independent verification, only a byte-identical copy of that case's
  release at `configs/experiments/stage4-release.json` and a separately reviewed
  `RELEASE_DIGEST` can admit the registered runner. Its canonical destination
  and one-look rules still apply. Registered mode rejects user-selected IDs.

These are local integrity checks. Names are attestations, not authenticated
signatures. Keep authorization, pins, directories and original evidence under
independent access control. Preserve the archive privately under the source
data terms. Never commit market data or operator credentials.
