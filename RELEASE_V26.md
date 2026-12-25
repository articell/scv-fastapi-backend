# v26 release

Source checkpoint: b2a6b916f1fb12133710e05394788bd37b6600f3; local revision 25-local-result-column-widths-1.

Accepted changes: transposed History with compact wrapping columns and a synchronised top scrollbar; shared DQ_34 distinct combined History count and zero display, Provisional notes and preserved saved-review/scoring metadata; History Excel unique/nonblank table headers, empty export handling and column A width 16.8; friendly Submission Layout/File Layout/Assign Layout messages; compact result amount/status columns and wider Field; historical specification archive and maintained provenance.

44 checks (31 DQ, 8 FFSTP, 5 TQ), ordered catalogue, scoring v2.1, confirmation counts, grades, result columns and validation rules are unchanged. Backend v26 adds the revised inspection wording alongside unchanged v25 and earlier API namespaces. Preserve account-only authentication, secrets, Supabase/TLS and FFSTP_12 Partial results. No laptop configuration, credentials, submissions or databases included.

Deployment: backend main push triggers Render automatically. Verify exact live commit, health and retained v25 compatibility, then push and publish the matched Studio artifact. Current request explicitly authorises publication after checks. Rollback Studio first to 6241033632bb1eb8da192bab5a10a0b8390990e5 (saved version appgprj_6af890a6e1988191919790c549d856f9~appgver_ec51ee35126c819187176ec9e34c2a78), then backend if required to db14394391ab027fd161967709811d17a7ce3add.

Local focused test results and exact package hashes are recorded in main HANDOFF.md. Production signed-in functional tests and desktop Excel remain user checks; existing broader TestClient dependency limitations remain. No browser/laptop control during release.
