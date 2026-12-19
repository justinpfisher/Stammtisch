# Annals — private production runbook

This is the **current** short operating path, not a request to repeat historical acceptance. The detailed 20–21 October historical runbook is [preserved verbatim by Git](https://github.com/justinpfisher/Stammtisch/blob/8e8df15f35d2a101e815417441195818630bdea9/docs/annals-production-runbook.md); it is not authority for superseded gates or spending limits. See [current state](current-state.md) and [Issue #24](https://github.com/justinpfisher/Stammtisch/issues/24).

## Normal operation

An authenticated message to `annals@stammtischbrewery.com` enters the existing dedicated Gmail and owner-only Drive/Apps Script intake; eligible signed material is processed under **recorded scoped standing permissions**, not a fresh owner approval. Screening must preserve actual speaker attribution, member recipe quantities and syrup steps, source photography and withdrawal/revocation checks. A held image does **not** hold otherwise safe eligible text. Confirm published state only from signed repository data **and the actual live Pages derivative**; a dispatch acceptance alone is not live success.

On **21 November 2026**, the same owner-only Apps Script deployment was read back at **Version 71**, with one `runAnnalsProductionIntake` trigger every five minutes. The disabled trigger was replaced under the same account and the replacement ran unattended. The [production record](https://github.com/justinpfisher/Stammtisch/issues/24) links the live recollection and recipe that followed. That is evidence of recovery, not a guarantee of cadence or an explanation of why Google disabled the old trigger.

For an ordinary website edit: commit reviewed source to `main`, run affected checks, let Pages deploy and verify the affected public URL. **Do not enter Apps Script or perform a signing/consent exercise for copy/layout.**

## Private source and credential changes

**Members only:** [#328](https://github.com/justinpfisher/Stammtisch/pull/328) superseded the earlier outside-contribution route. Only the six authenticated members may submit, with no special subject or formatting. The October outside-submission qualification and Version 61 are historical, not pending work. Do not reopen them.

When a genuine private-code change is necessary:
1. Compare only changed modules with the reviewed `main` baseline; if there is evidence of an incident/drift, expand the comparison. Use `scripts/annals/build-install-package.py` to prepare owner-private reviewed code, never a public kit with private settings.
2. In the **same original owner-only Apps Script project**, save the affected modules and dependencies in a safe order, read back exact saved source, then advance the **existing** `/exec` deployment in place. Saving HEAD affects its trigger immediately; it does not update a versioned `/exec`.
3. Verify only the affected non-secret settings/behaviour and exactly one owner-run intake trigger. Preserve manifest/scopes, consent, Drive folders, publication receipts, permanent historical signing keys, cursors, attempts and replay/withdrawal records. Do not reset and redispatch an uncertain request.
4. If credential access is inadequate, use one authenticated owner repair; no broad key rotation, new Apps Script project or permission expansion without a real need.

The private `ANNALS_GITHUB_TOKEN_EXPIRES_AT` must reflect the token **actually installed**, not a guessed lifetime. The installed value and authenticated provider metadata both showed **16 January 2027, 00:00 UTC**, with repository-only scope. The November source fallback is not the effective cutoff. Do not rotate now. That stop occurs at **7 p.m. Toronto time on 15 January 2027**, one hour before the 8 p.m. annual CoL handover; verify the installed expiry and renew with margin in early January. Renew in place before that verified actual stop or migrate to a supported GitHub App with only required repository dispatch permission, preserving issuance and replay safeguards. Never disable the stop merely to hide the outage risk. Read-only owner diagnostics may confirm configuration without printing token values.

The OpenAI model retirement on **14 January 2027** is separate from the GitHub credential cutoff. For a model-only change, review the request and the structured response together, including text, photo screening and CoL interpretation. A captured response stays bound to its original attempt and model. Reconcile it from retained evidence without another provider call. See [OpenAI's retirement schedule](https://developers.openai.com/api/docs/deprecations) and [the existing operating record](https://github.com/justinpfisher/Stammtisch/issues/24) for the cutover status.

## CoL and new deaths

A clear authenticated member decision needs no second Club adoption. Publish ordinary settled public wording with focused checks. For changes to **recorded scores, permissions, durable rights and independent death alerts**, reconcile the actual source and existing signed allocation safeguards. Keep signed historical releases and source witnesses; a simple editorial correction should not repeat their initial qualification. Only a genuinely **new, independently confirmed** celebrity passing may generate a deduplicated death push. Backfills, corrected dates, withdrawn content and rule changes must remain silent. Use [the existing source-bound CoL protocol](col-two-stage-release.md) only while the actual signed numeric machinery still depends upon it.

## Cocktail images and other photographs

Eligible input formats are JPEG, PNG, WebP, HEIC and HEIF; real private acceptance for the latter four has not yet been demonstrated. Apply the existing installed conversion/screening safeguards and source rights before public output, strip metadata and preserve orientation. Publish a screened authentic original rather than a fabricated photographic edit if the optional transformation fails.

The [existing native-photo route](annals-photo-roundtrip-contract.md) passed an unattended real-member round trip on **21 November 2026**: the hourly worker used one included native edit, the [signed publisher](https://github.com/justinpfisher/Stammtisch/actions/runs/44879609572) and [Pages](https://github.com/justinpfisher/Stammtisch/actions/runs/44879625433) succeeded, and both the edited image and original were verified live. The next scheduled check skipped the completed job. Keep source-bound rights and one-use attempt records. Do not resend or regenerate an uncertain attempt or substitute a paid image provider. The retired US$2 reservation, former paid procedure and supervised Kingston test remain historical; no spending authority changes. If an optional edit fails, eligible text and the screened authentic original can still publish.

## Publication reliability review

The Club already has reusable safeguards for authenticated intake, signed versions, operation reservations and live readback. In practice, real messages still exposed handoffs that earlier tests treated as working. There are too few complete genuine deliveries to infer a failure rate.

| Verified incident or observation | Gap and correction |
| --- | --- |
| An interrupted November photo upload left one reserved attempt and zero completed uploads. The owner needed to reconcile it. | Tests had missed the point between upload and receipt. Read-only exact-blob reconciliation and the native attempt reservation address the general problem without a second POST or image generation. The temporary test was separate from genuine delivery. [November record](https://github.com/justinpfisher/Stammtisch/issues/24#issuecomment-6702347904) · [Reconciliation](https://github.com/justinpfisher/Stammtisch/pull/344) |
| A genuine November recipe and its editorial image bytes published before the visitor-facing image treatment was qualified. The source and measurements were retained. | Asset and manifest checks missed the visitor's card. A fresh browser check showed the Daq in Black derivative on its actual card and the original link intact. Photo completion now requires the corresponding live card hook and visitor module, the approved manifest, and exact photo bytes. The screened original is still available if enhancement fails. [Genuine recipe receipt](https://github.com/justinpfisher/Stammtisch/issues/24#issuecomment-7059529752) · [Recipe display case](https://github.com/justinpfisher/Stammtisch/pull/347) |
| An initial private History installation hit an editor error and was rolled back. The compatible syntax subsequently saved. Some scheduled intake runs timed out or overlapped. | Node acceptance had not proved Apps Script installation. Separate changes distinguished busy scans from configuration failures and removed redundant Drive reads. The evidence does not attribute all timeouts to a specific phase. [Compatibility fix](https://github.com/justinpfisher/Stammtisch/pull/359) · [Busy result](https://github.com/justinpfisher/Stammtisch/pull/364) · [Scan change](https://github.com/justinpfisher/Stammtisch/pull/367) |
| A contributor received a Christisch hold notice after the exact entry had already been verified live. | The notice relied on an earlier milestone. Matching signed publication, dispatch and live receipts now suppress the stale notice. [Notice fix](https://github.com/justinpfisher/Stammtisch/pull/368) |
| The December Joy Up assessment returned an invalid History category and cadence. Recovery placed the recurring custom in Annals. An exception notice reached the contributor, who later corrected the destination. | The provider contract and validator differed. A fixture checked whether Annals could dispatch without confirming that the fallback preserved the intended destination. The corrected route retains invalid assessments for the owner. The signed replacement was verified live before the old card was retired. The first retirement attempt stopped before reservation. The precise cause was unavailable, and the successful retry used the same publisher after journal reconciliation. [Original incident](https://github.com/justinpfisher/Stammtisch/issues/24#issuecomment-7757027333) · [Destination correction and live receipts](https://github.com/justinpfisher/Stammtisch/pull/396) |

| The 18 December CoL addendum reached the provider and the completed response failed the operative-provision check. It targeted the same existing section twice and assigned a member-passing rule to ordinary celebrity scoring. The owner notice reached the Annals desk and the original, model response and attempted operation remained private. Rules and scores stayed unchanged during intake. | CoL now supplies the model with the receiving contract's exact existing keys and takes the unmodified comparison text from the retained base. A deterministic source check can restore unique whitespace-only excerpts and recover interrupted responses. Clearly introduced, separately headed additions enter the existing owner engineering route from the original wording. Neither route spends again or grants publication or scoring authority. Technical holds go to the owner, while a genuine member question retains the private clarification route. [Operating record](https://github.com/justinpfisher/Stammtisch/issues/24) |

The existing tests cover authenticated and rejected sources, literal recipes, optional photos and original fallback, source-bound History, recurring Observances and genuinely ambiguous holds. The expanded fixtures connect real signing, rendering or verification code to fictional mail, storage and hosted pages. They exercise stale HTML, a relocation anchor, a visible photo attached to the wrong entry and interrupted receipt writes. Prior successful-approval and duplicate checks missed an interruption between saving live proof and reserving the confirmation. A live receipt now permits recovery of the missing reservation for an exact, still-eligible publication. An existing reservation remains final when the mail outcome is uncertain. Photo receipt recovery reuses its exact proved result without another upload or generation.

For a material incident, use the existing owner scan and exception record. Trace the individual step, its upstream and downstream interfaces, the complete member journey and equivalent Club workflows. Record the evidence, the check that missed the failure and the focused regression. The same distinctions apply to CoL outcomes. Check the served register separately from the commit. Device delivery requires its own provider evidence. Keep technical recovery with the owner. Escalate a material source, rights or judgement question. Next genuine submission qualification still needs the actual route, live page and confirmation. Do not put private evidence in the offline fixtures or public release record.

## Incident rule

If intake appears stalled, inspect the original owner's trigger and recent **Time Driven** runs of `runAnnalsProductionIntake`. A completed run can report `enabled:false`; a normal `enabled:true` summary can have zero items. A saved cadence setting, cursor or empty hourly photo queue does not establish that the five-minute inbox ran. When there was an eligible item, distinguish intake, signed dispatch and live readback. Do not use the historical cadence helper to test or repair the trigger.

For a slow run, compare `phase_ms` alongside the existing work counters and duration. The private execution log also marks the start of setup, Sent photo controls, inbox, draft recovery, publication verification and photo verification. If Google stops a run and retains logs, the last start narrows the investigation to a phase. A missing marker gives no timing attribution. Even an empty inbox still needs to reconcile pending drafts, accepted dispatches, confirmations and photo results. The photo scan looks for result files and skips new attempt work for already-reserved originals.

Hold only the affected action for absent individual rights, invalid private authentication, genuine source conflict, unknown billable result, or independently unverified death. Continue unrelated authorised publication. Log one actionable exception privately and, when safe, a metadata-only checkpoint in Issue #24. Dated private runbooks remain in Git history; do not resurrect retired acceptance gates.

### Opening Club History through the qualified publisher

The one-time opening uses the existing owner-only History desk. Stage the exact owner-approved
opening copy and its permitted evidence bindings in `history-opening-authorized-private.json`
in the existing private production staging folder. The adapter checks the approved copy digest,
all three exact public Annals receipts, the original authenticated private sources and existing
publication and contributor-portrait rights. No evidence locators, correspondence or private
source identifiers belong in public History or an Actions payload.

Use the existing History signing and publication readiness checks. Preview the staged opening,
then publish that exact digest only while current live History is revision 0 and no unresolved
dispatch exists. Use the existing reconciliation action after the workflow and Pages complete.
The private ledger is advanced only after exact live JSON and HTML readback. Check both
directions of the Annals links, all four anchors, mobile navigation and the contributor row on
the actual domain. A failed or uncertain dispatch is not authority to resend.

An ordinary signed Annals correction or withdrawal may subtract no-longer-supported History
text, links or contributor credit in the same commit. It cannot insert new narrative. The
standalone History signer remains the only publisher for additions and rewording.

### Club Observances and Living History

Use the existing owner-only History desk and signed publisher for the two initial stages.
Verify the current signed predecessor and both Christisch sources through the desk. Publish
the combined opening with both Annals cards present. After the new JSON, HTML and both
Christisch treatments are verified live, use the separate retirement preview. Then verify
the two neutral legacy links and the retained signed archive. An uncertain dispatch stays
in the existing journal for reconciliation.

The one-shot assessment can propose Annals, Observances, History or private retention.
History targets are chapter IDs and carry no heading or cadence. Each integration needs
an exact source sentence and current standing rights. A malformed destination plan
retains its original source, provider response and validation reason for the owner.
It creates no publishable draft or default Annals route. A previously saved fallback
cannot publish from the rejected plan. Keep the original provider attempt; a technical
hold does not authorize a second call.

For a misplaced published entry with an approved Observances correction, first
publish the source-bound replacement through the existing owner desk and signer.
Verify the exact served History edition and replacement. Then publish the separate
retirement stage, retaining the signed Annals evidence and private records. The
old public fragment may point to the live replacement. Both stages are corrections
to an existing contribution and do not send another confirmation.

An integration-only response that cannot be grounded belongs in the owner's existing
exception queue. An archive-only receipt ends processing quietly. Technical validation,
storage and pending website verification go to the owner. Contact the contributor when
there is a material source, consent or rights question, or when the public link is verified.
Use the private operation, reason and provider status to diagnose the stopped stage.
Before recovering an item, reconcile any prior signed dispatch and the live result.
The scheduled verifier also closes an owner-reviewed original-text recovery when the
matching destination error, accepted dispatch, signed archive and website are evidenced.
It uses the same once-only publication confirmation. Verify the public release and
ordinary scheduled execution separately.
