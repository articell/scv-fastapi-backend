# SCV Studio v24 release candidate - NOT PUBLISHED

Accepted laptop source: `320c9184307394c4dffd5fc46426c66adb707362`, revision `22-local-results-scvid-1`.
Verified hosted baselines: Studio `cb4ab4e4f39635b09aba76c51cd3f74a5b0b6d8e` (v23), Render `b2c0d0a11106ca5c371924b818cf73057b327d4b`.
Preparation date: 20 December 2026, Europe/London. These are local candidates, not a new published baseline.

## Included since v23

- DQ_37 account-holder indicator, DQ_19 individual-name rules, DQ_28 exclusion keywords, DQ_41 v1 16-term ineligibility rule, DQ_34 v1 potential duplicate profiles, and TQ_01 through TQ_05.
- DQ_34 distinct confirmed-profile count N (not N-1), four supported responses, legacy response audit, provisional review handling, simplified evidence and compact controls; History union count with zero fallback and saved scoring metadata.
- TQ reuse of integrity detection and safeguards, source-entry display counts only, zero grading contribution, Partial status and check-level evidence rather than the separate integrity report for new runs.
- Natural TQ/FFSTP/DQ presentation; Results by SCVID without a display heading and immediately after Index in Excel; all-band potential DQ_34 listings independent of review responses; preserved filters, text identifiers, source links and findings-only sheets.
- Accepted later History and Excel refinements. The deployment-only footer count is corrected from 34 to 44. No laptop connection configuration is included.

## Contract and intentional differences

44 ordered checks: 31 DQ, 8 FFSTP, 5 TQ. Catalogue/API positions remain unchanged. Presentation sorting never reorders the response arrays.
Exact API/catalogue order: FFSTP_2D, FFSTP_9, FFSTP_10, DQ_1, FFSTP_12, DQ_24, DQ_27, FFSTP_4, DQ_4, FFSTP_5, FFSTP_6D, DQ_21, DQ_2, DQ_3, DQ_14, DQ_36, DQ_38, DQ_43, DQ_44, DQ_12, DQ_5, DQ_6, DQ_7, DQ_13, DQ_16, DQ_17, DQ_18, DQ_42, DQ_9, DQ_15, DQ_22, DQ_31, DQ_23, FFSTP_7, DQ_37, DQ_19, DQ_28, DQ_41, DQ_34, TQ_01, TQ_02, TQ_03, TQ_04, TQ_05

Backend validation-only reference/limit fields remain server-side; shared client catalogue properties, columns, options and severities are compared exactly.
FFSTP findings retain existing per-finding grading exceptions. DQ_34 contributes only distinct consistently confirmed SCVIDs after supported responses; pending/conflicting profiles remain provisional. Other DQ checks and every TQ check are reporting-only. TQ's two displayed Excel summary counts are source-entry counts and never feed grading. No final grading formula is introduced.

Studio uses `/api/v24` through the existing authenticated Worker proxy. The Render candidate adds `scv_v24` while retaining the original, v20 and v22 engines/routes byte-for-byte. v23 Studio continues to use v22 routes. The existing account-only access policy is unchanged. Production credentials remain server-side; hosted Supabase lookup, TLS, stage logging and FFSTP_12 Partial/Could not verify handling are preserved. Local SQLite/configuration stays on the laptop.
The older `backend/` directory in the Site repository is a retained legacy snapshot, not the deployed Render v24 engine. The matched Render candidate is authoritative for v24 execution.

## Verification

- 26 packaged Python DQ/TQ regression tests passed.
- Five synthetic HTTP tests passed: authentication and retained v22 validation; 44-result schema/count arrays and grading eligibility; 48/51 combined and 27/29 ABD inspection/validation and Lab; TQ Partial safeguards and one grading SCVID with three source balances retained; simulated postcode success and outage Partial handling.
- 34 Site tests passed (includes retained legacy checks plus current Worker authentication, origin, routing, retry and connection tests). Current DQ_34 Node response and History checks passed.
- Four focused headless Chrome workflows passed against accepted app source: History including legacy zero display, mixed/clean results and workbook order/navigation/filters, DQ_34 review/Lab/export, and TQ/Lab/export.
- Cross-candidate exact shared catalogue/result columns/severities, JavaScript syntax, v24 Worker routing and packaged DQ_34 asset passed. Worker build succeeded.
- Two stale browser expectations were corrected to the already accepted zero display and removed Results by SCVID heading/current worksheet position. Application behaviour was not changed by that test update.
- Broader Python TestClient suites remain BLOCKED: default environment lacks httpx2; existing isolated dependencies are incomplete (httpx2.Response / anyio._lazyimport). They were attempted, not passed. No production dependency changes were made to work around this.
- Signed-in production checks, real hosted Supabase connectivity, and desktop Excel navigation remain unverified. No production action was taken.

## Deployment and rollback - requires separate approval

1. Reconfirm both remote heads and live revisions match the recorded baselines and candidates remain clean. Rebuild/hash-compare the frozen source package if anything changed.
2. Approve the exact candidate SHAs recorded in the laptop HANDOFF.md. Render autoDeploy=yes, trigger=commit, branch=main: pushing its main branch is a production action. Do not push during preparation.
3. Push/deploy the frozen Render candidate first, preserving all service settings. Verify live source SHA and health, then a signed-in v23 combined validation (the user performs this). Stop before Studio if compatibility fails.
4. Publish the frozen Studio Worker package to the existing account-only Site. Preserve access policy revision 1 and existing server secrets. Use an authorized source push/save/version/deploy only after approval; never infer a source push is harmless.
5. User production checklist: combined Full; split Custom with selected TQ checks; DQ_34 Lab and group/subset responses; History zero display; live normal UK postcode plus bundled BFPO; Partial/Could not verify; fresh mixed and clean Excel with text Group IDs/SCVIDs, filters, source links and Index-to-Results by SCVID navigation.
6. On a blocking failure after Studio publication, restore Studio v23 first, then backend if necessary. Studio rollback commit `cb4ab4e4f39635b09aba76c51cd3f74a5b0b6d8e`, saved version `appgprj_6af890a6e1988191919790c549d856f9~appgver_67d8b8f636f081918bcd5f64e31d2fcb`, deployment `appgdep_6b23332b9888819180226dec61e35763`. Backend rollback commit `b2c0d0a11106ca5c371924b818cf73057b327d4b`, deployment `dep-dchj5m142hec73eq0v5g`.

Frozen release branches must receive no next-check development. Manual production acceptance remains pending until the user reports it.
