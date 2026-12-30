# Independent audit of the NSE research engine at 680bba3

**Recommendation — keep Stage 4 sealed.** The archived development books reconcile and the two Sharpe tests reproduce. Several synthetic cases expose faults that could change signals or accounting, or waste the single registered evaluation. This review gives no new evidence about strategy performance outside development.

Three separate reviewers inspected execution, statistical methods and release protections. The coordinating review independently checked accounting, reproduced the key synthetic failures and cross-checked the archived books without importing the research engine. No protocol, strategy, configuration, approval, lock, production code or market file was changed. No post-2021 market observations, mixed-year files or network sources were used. Source line references below are relative to `src/quant/` at the reviewed commit.

## Release blockers

### 1. A later share adjustment can change an earlier decision or fill

**High · reproduced.** `data/pit.py:82–86` encodes prices and volume in later share units. `data/adjustments.py:93–118` restores them with floating-point arithmetic. The portal's date filter hides future rows, but the arithmetic is not exactly reversible. On otherwise identical synthetic histories, adding a bonus factor of 8/7 **after** the cutoff moved trailing volume from 1,000,000 to just below it. The broker floors participation at `engine/broker.py:154`. The earlier fill fell from 10,000 to 9,999. A separate 11-stock volatility tie changed the frozen retention signal's tenth member from J to K with a later 4/3 factor (`strategies.py:27–36`).

**Before release** preserve native exchange-unit prices and quantities, apply visible adjustments deterministically and require identical historical signals, orders, ADV, fills and balances when appending synthetic later actions. A material change to archived development paths must halt review. Do not relax the lock to accept drift.

### 2. Corporate-action verification can reproduce the same omission

**High · reproduced.** `data/pit.py:18–76` uses an inner date and seven-character issuer join, then recognizes selected phrases. One dividend for X mapped to both X and Y with a shared issuer prefix. “Right Issue 1:4” and “Capital reduction” each produced zero events and zero exceptions. A ₹2 dividend plus a ₹3 special dividend with no second “per share” produced ₹2. An unmatched row can disappear at the join. `stage4/vintage.py:51–64` repeats that parser. Byte agreement cannot establish completeness. An omitted event never reaches a held-event check.

**Before release** reconcile each relevant source row to exactly one instrument and an explicit treatment, exclusion with reason, or unresolved review item. Require separate verification of compound amounts and ticker changes. Block ambiguous or unresolved material events. These are synthetic failures, not evidence that those particular notices occurred in development.

### 3. Bonus arithmetic can lose inventory or leave a residual position

**High · reproduced.** `engine/portfolio.py:76–77,87–101,158–189` prorates whole bonus awards over decimal lots. Buy 42, 34 and 53 shares. After a 1.5 factor, the account has 193 shares. Sell 167. The remaining lot carries 25.99999999999999999999999999 and integer conversion reports **25 instead of 26**. Marking understates NAV by a full share. A full disposal can also leave a zero-basis fractional residue. The independent position check should stop the one-share discrepancy in Stage 4, after the look is reserved.

Separately, `engine/broker.py:141` truncates a pending quantity while the portfolio compensates for recurring-ratio noise. A pending full exit of three shares before a one-for-three bonus sold three of four without a rejection. The resulting ledger balances, so reconciliation alone cannot detect this error.

**Before release** use exact fractional lot allocation with whole aggregate inventory, and a common entitlement policy for orders and holdings. Verify partial sales, final liquidation, cost conservation and full exits around recurring ratios. Preserve the registered economic conventions.

### 4. Historical mismatch is checked too late to protect the sole look

**High · code path.** `stage4/audit.py:223–263` checks terms, session alignment and benchmark history. `stage4/__init__.py:50–57,76–96,135–146,224–246` reserves the look, simulates a full book and only then compares archived development records. A historical ADV serialization change alone can invalidate the attempt. The runner correctly treats such failure as consumed under the protocol. The avoidable risk is failing to detect it earlier.

**Before release** require an exact development-only replay against any separately authorized extension through the final development close before reservation. Keep the in-run comparison too. Compare all available records for each scenario. Net has full archived records, gross and stress have NAV and rights checks. Preserve legitimate pending orders at the boundary. Do not run that extension check while sealed.

### 5. Some development commands violate the strict read boundary

**High for isolation · static review only.** `walkforward.py:55–61,105`, `robustness.py:141` and `engine/experiment.py:76–88` call snapshot verification. `data/pit.py:132–149` hashes entire mixed-year TRI and calendar audit files. `metrics/benchmark.py:9–35,64` and `metrics/analysis.py:125–129,200` also provide a later-year diagnostic through the ordinary report path. Limiting score dates does not limit file reads. This establishes an exposure route, not a demonstrated change in scores.

**While sealed** avoid legacy refresh, backtest, report and M5 rerun paths on shared caches. Use physically bounded inputs and deny access outside their inventory. Add read-boundary tests. The dedicated rehearsal reader stops at the approved prefix. Both real pins are unset. Local Python APIs and filesystem controls are not independent access control.

## Other controls and methodology

| Priority | Finding and evidence | Recommended check |
| --- | --- | --- |
| Medium | `stage4/audit.py:280–334` trusts ledger cash flows, split awards and claim values. A fabricated ₹100 one-share buy with zero debit, unchanged cash and inflated NAV passed. | Independently derive cash flows, fees, basis and entitlement economics from verified inputs. |
| Medium | `stage4/audit.py:82–94` accepts a synthetic calendar with one date per year. Other checks constrain the real development prefix. A session omitted by both extended TRI and PIT could escape the included-date checks. | Retain the documented manual calendar review and bind an independent expected session set before approval. |
| Medium | `stage4/__init__.py:119–123` rereads exceptions after reservation. A concurrent change can alter held-event checks after verification. | Use the verified in-memory exception set throughout, or immutable input storage. |
| Medium | `robustness.py:213–238,258–275` records unmodelled held events but continues. `metrics/robustness.py:106–120` can include affected variants in the deflated Sharpe calculation. The research log reports none in the recorded grid. | Flag the entire affected analysis invalid pending event review. |
| Medium | `walkforward.py:55–59` checks raw bytes. The M5 manifest expects CRLF for EXP-010/011/012 and LF for the cost file. Git stores all four as LF. A uniform checkout can fail even when the normalized registration passes. | Preserve a byte-exact research bundle and verify it in isolation. Keep original hashes. |
| Low | `metrics/significance.py:23` discards series indexes. A one-day label shift yielded a zero-width zero gap. Current callers use aligned columns. | Reject unequal, duplicate or unordered indexes for labelled inputs. |
| Interpretation | `walkforward.py:148–155` and `stage4/score.py:31–38` set exposure annually but multiply daily returns by that weight, implying frictionless daily rebalancing. The first development fold uses scored 2016 history only, as documented. | Label the blend explicitly. A 50% target with TRI 100 → 200 → 100 produces +12.5%, versus 0% with fixed units. This diagnostic does not decide promotion. |

The release workflow uses operator-supplied names and external pins. Separate identities and durable custody of the one-look record still require host controls. The registered CLI rejects an unpinned release, and the reservation survives failure. No actual access approval, registration change or holdout simulation was attempted.

## Independent development checks

The standalone checker verifies the pinned development archive and output manifest, all 48 payload hashes and the calendar. It reconstructs closing marks, holdings, rational FIFO allocation, disposal basis, gross cash flows, scheduled fees, settlement, rights-inclusive NAV and both net return series. All **8,892 daily balances** reconciled across 1,482 dates, two roles and three cost scenarios. The archive supplies fill prices, action terms and rights marks. This check does not independently establish opening liquidity, source completeness, statutory fee accuracy, tax treatment or entitlement fair values.

For 1,239 scored sessions per candidate, direct daily differences, sample volatility, √252 scaling and a separate implementation of 10,000 paired circular draws of ten sessions with seed 42 reproduced the net returns, Sharpes, gaps, gap intervals and raw one-sided p-values.

| Role | Net cumulative | Sharpe | Gap to TRI | Raw p |
| --- | ---: | ---: | ---: | ---: |
| EXP-012 primary | 129.33% | 1.106051 | 0.106744 | 0.276072 |
| EXP-011 comparison | 127.25% | 1.104819 | 0.105512 | 0.290771 |

Neither test establishes superiority. The three-candidate Holm adjustment addresses that comparison set only. The wider search, correlated variants, shared development history and fixed block length limit interpretation. Deflated Sharpe is a sensitivity diagnostic. The walk-forward folds use previously explored history and the rehearsal adds no independent observations. No defect was found in the primary threshold direction or the full-precision decision logic. No change to the gate is proposed.

## Reproduction

From the repository root, use the original local development artifacts for the second command. The probes assert the observed defects at this revision. Invert those expectations for regression tests when fixes are authorized.

```powershell
.venv/Scripts/python.exe audits/probes.py
.venv/Scripts/python.exe audits/development.py
.venv/Scripts/python.exe -m quant.registration --development
.venv/Scripts/python.exe -m pytest tests/test_stage4.py tests/test_stage4_release.py tests/test_registration.py tests/test_walkforward.py tests/test_rights.py
```

Both audit scripts completed, the lock verified, and 44 targeted tests passed. The tests exercise existing controls. They do not rule out the counterexamples above. The archive paths and SHA-256 values in the checker restrict it to this specific development rehearsal.
