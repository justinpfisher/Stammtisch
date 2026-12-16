> **Current authority — 15 October 2026, photographs and CoL implementation:**
> Read [the current photo/CoL release and handoff](annals-photos-col-release-2026-10-15.md).
> The owner authorises automatic eligible six-member photographs under standing
> private attestation, subject to revocations and exceptional third-party/privacy
> holds. One genuinely authenticated member may independently introduce a prospective
> CoL change; no second member, vote or owner-adoption approval is required.
> Older proposal-only/per-image restrictions below are superseded within that scope.
> Preserve source consistency, exact meaning, historical results and all platform
> safeguards. New capabilities stay disabled until signing remediation, hosted
> acceptance and the documented private adapters are qualified.

# Celebration Sheet monitor

**Current cadence, verified 16 December 2026:** [GMKtec ten-minute checks and due hourly reconciliation](gmktec-col-monitor.md#ordinary-operations) are installed. The [5:45 p.m. Toronto run](https://github.com/justinpfisher/Stammtisch/actions/runs/49924149123) came from the GMKtec task. The [earlier successful scheduled run](https://github.com/justinpfisher/Stammtisch/actions/runs/49912254185) came from hosted cron. GitHub remains the sole publisher, and its hosted hourly fallback remains best effort. The next genuine edit and first real failure handoff remain ordinary operational checks.

The full Google Sheets monitor and publisher remain GitHub-hosted and **read-only toward the Celebration Google Sheet**. When publishing is enabled, a separate guarded step can update the website's two public data files and request a GitHub Pages build. The Sheet is never changed. Access uses Sheets `spreadsheets.get` with `includeGridData=true` and a service account restricted to `spreadsheets.readonly`.

The monitor compares tabs by stable Google Sheet ID, so a tab rename is an alert rather than a delete/add pair. It compares entered values and formulas, notes, user-entered and effective formats, merged ranges, row and column properties, conditional formats, validations, and tab properties. It also tracks named ranges, banding, charts, filter views, protected ranges, slicers, tables, and developer metadata. It deliberately excludes effective values and displayed values from comparison, so formula recalculation such as `TODAY()` aging does not alert. The Sheets API does not provide a complete equivalent of all drawing-layer or embedded-image content; this monitor does not replace an XLSX visual/avatar comparison.

The encrypted baseline and encrypted detailed report are uploaded as a 30-day GitHub Actions artifact after a successful end-to-end check. When publishing is blocked, only the encrypted change report is uploaded separately, and the last good baseline is retained for retry. Never commit the raw workbook, encrypted snapshots or reports. This repository is public: workflow artifacts can be downloaded by signed-in users with repository access, so encryption is required but a separate private monitoring repository is recommended for stronger operational privacy. GitHub Issues contain only sheet IDs and change categories; they never contain cell values, formulas, notes, or excerpts.

## Setup

1. Create a dedicated Google service account, enable the Google Sheets API, and share only this spreadsheet with that service account as **Viewer**. Do not grant Editor access.
2. Add `GOOGLE_SHEETS_SERVICE_ACCOUNT_JSON` as a GitHub Actions secret containing the complete service-account JSON.
3. Generate a Fernet key locally with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`, then add it as the `MONITOR_STATE_KEY` Actions secret. Keep this key private; losing it makes prior state artifacts unreadable.
4. Manually run **Celebration sheet monitor** with `initialize=true`. This fetches the Sheet and creates the first encrypted baseline. It is intentionally not treated as an unchanged check.
5. After initialization, scheduled runs are on by default. Set repository variable `CELEBRATION_SHEET_MONITOR_ENABLED` to `false` only when you deliberately want to pause scheduled checks; unset or `true` means active. Set `CELEBRATION_SHEET_MONITOR_ISSUES_ENABLED` to `false` only if issue alerts should be disabled; alerts are enabled by default.

The workflow requests one GitHub Actions run per hour at minute **17** (00:17, 01:17, and so on) with `timezone: America/Toronto`, preserving Eastern local time through daylight saving changes. This keeps the existing read-only monitor and moves the requested start away from the high-load top-of-hour window. GitHub's cron delivery is **best-effort**, not a guaranteed hourly execution clock: six scheduled Sheet runs were observed over the 24 hours preceding 21 October 2026 at 10:33 p.m. Toronto (24 expected). Judge effectiveness from actual subsequent workflow-run timestamps; do not infer hourly completion from the YAML schedule. Changes to the workflow file on `main` also trigger a one-time reconciliation, so the upgrade itself checks for a pre-existing gap. It has concurrency protection and fails closed if credentials, API access, state decryption, or a complete baseline is unavailable. A failed fetch never replaces the previous baseline. After an artifact expires, run the explicit manual initialization again; the scheduler never silently creates a new baseline.

## Guarded website publishing after a change

The monitor continues to check every tab and report formatting, notes and structural changes. **Every successful non-initialization check also reconciles the current workbook against the website's published register**, even when the monitor says nothing has changed since its last encrypted baseline. This catches workbook edits made *before* publishing automation was activated, or missed while the site was unavailable. A note- or formatting-only edit does not cause a website rebuild unless separately published register data is already out of date. The pipeline reuses the same read-only Google Sheets API response, without Google Drive permissions.

1. Convert the API response to the existing strict importer's cell format. Resolve the same eight logical tabs even if their visible names change: unique case-insensitive title matches, member identity in the tab's B1 cell plus score structure, and distinct leaderboard/button structures. The leaderboard must still link to each of the six unique members. Do **not** guess new members, ignore additional unmapped tabs, or rewrite the source Sheet. Require fifty numbered selections per member, matching scores and leaderboard totals, and an unchanged competition year.
2. Preserve reviewed corrections in `data/celebration-confirmations.json`. For any newly reported death, reuse exact matching independently vetted evidence first. The no-key Wikidata/news verifier remains the fallback. When separately authorised and configured, OpenAI web discovery finds actual article sources without requiring a Wikidata death statement; code independently reads back the identity and death-date evidence from two distinct news publishers before admitting it.
3. If the evidence passes, store the actual death date, publication links and verification method in the public confirmation record. Preserve the club's discovery date separately. If independent sources cannot be confirmed, or the group discovery date is missing, stop and create a review issue without publishing the new claim.
4. Update only `data/celebration.json` and `data/celebration-confirmations.json`. Member lists, leaderboards, commemorations, award calculations, draft previews, search and filters all read the public data file. Dates are labelled as either group-recorded or independently verified actual deaths. Optional independently sourced `deathTiming` is kept separately from `actualDeathAt` for the informational Reaper’s Recess comparison; see [timing evidence hierarchy](celebration-awards.md#dates-and-finalization). It does not change actual death dates, group discovery, scoring, draft awards, handover or push eligibility.
5. Run Python and Node regression tests, commit changed data to `main`, and explicitly request a GitHub Pages build. Require both the target commit's completed Pages build **and an exact comparison between the committed public JSON and the visitor-facing public JSON** (with retries for CDN propagation). Advance the encrypted monitoring baseline only after this full confirmation.

The workflow never edits the source Google Sheet, changes official rules, awards badges, conducts drafts, adds speeches or finalizes a year automatically. A competition-year change or unsupported tab structure requires review.

### Retries, permissions and privacy

The workflow needs `actions: read`, `contents: write`, `issues: write` and `pages: write`. Keep the two existing Actions secrets and explicit first initialization. Scheduled checks are enabled by default after the first explicit initialization; use repository variable `CELEBRATION_SHEET_MONITOR_ENABLED=false` to pause them. The GitHub Actions identity must be allowed to update the two site data files on `main`, which must remain the GitHub Pages publishing branch and root.

A failed import, missing death verification, test failure, git push conflict or Pages build error retains the previous encrypted baseline for a later retry. If the baseline is already ahead of the published website, the next successful reconciliation still catches up by comparing directly against the published register, without requiring another Sheet edit. The detailed report is uploaded encrypted, not in a public issue. If the public site data has already been committed, the workflow can retry the Pages build without duplicating the commit. Checks are serialized, and competing `main` branch updates cannot be force-pushed over.

GitHub Issues include only change categories, sheet IDs, pending counts and workflow links—not cell values or celebrity names from unpublished edits. The full workbook response remains temporary on the GitHub runner, is not retained in Actions artifacts and is never committed. Only the existing public-site fields and verified public source links are committed.

The evidence gate is intentionally conservative. If a trustworthy announcement cannot be confirmed by two independent accessible news pages, a vetted manual confirmation is still required. This avoids publishing a false death solely because a spreadsheet entry or Wikidata statement changed. The existing monthly and annual celebrity discovery searches remain separate.

### Optional broader public-source discovery

The Responses API integration is source-implemented but **off unless explicitly configured**. The existing no-key path and manually vetted source records continue without OpenAI API spending. Do not enable it or use another project's credential without specific authority for costs and access. Required configuration: a dedicated authorised `COL_DEATH_OPENAI_API_KEY` Actions secret and repository variable `COL_DEATH_WEB_SEARCH_ENABLED=true`. Use the existing monitor only; no independent publisher or Sheet access change.

Only already-public celebrity name and birth date enter the research request. The model supplies candidate citations and short evidence passages, not a death verdict. Code checks provider-retrieved source URLs, direct readable article text, exact birth date, actual date (including a uniquely anchored relative date), and distinct publishers; known wire copies are grouped. It records only supported public links and dates, not model passages or source cell contents. The ordinary importer and prospective scoring gate retain their authority.

Reserve no more than two unresolved identities per run and eight per UTC month; each request uses the pinned GPT-5.4 mini model, at most four tool calls and 2,200 output tokens. An encrypted reservation is uploaded before any request and retained independently of the authoritative workbook baseline. Unknown/failed attempts consume their reservation; no blind billed retry. The state is refreshed during configured monitor operation. An expired visible receipt fails closed, rather than allowing a repeat. These are request bounds, not a provider spending guarantee. Confirm actual permitted spending, credential scope, runtime response schema, source readback and measured usage on an authorised genuine case before treating the automated route as live. Do not manufacture a death or change the Sheet to test it. Disable the variable to return to free research; retain already-vetted evidence.

### Testing

Run `python -m unittest discover -s tests -p 'test_*.py'` and `node --test tests/*.test.mjs`. The same checks run automatically on relevant pull requests. A full live check still requires valid read-only Google Sheets credentials and the Pages permissions described above.

## Mapping and automation assurance review — October 7, 2026

The importer is validated against the eight established logical tabs: `LEADERBOARD`, `buttons`, `matt`, `fish` (Justin), `jerome`, `ken`, `marc` and `jamie`. A full synthetic workbook reconstructed from the already-published data validates the **six member identities, 300 numbered positions, Ken's BB entry, all source row IDs, all counted point totals, all dated passings, leaderboard references and six button definitions**. A real production import previously succeeded using the authenticated read-only Google Sheets API. This does not mean private, unreleased spreadsheet cells were copied into repository tests.

Additional fail-closed checks guard against duplicate/missing numbered positions, score formulas referring to absent or repeated selections, empty names, missing/invalid birth and counted-death dates, date-like text pasted into the date column, a club discovery date preceding an independently verified actual death, unreviewed removal of an already-published club passing and exact-titled tabs whose member identity has changed. Existing independently reviewed confirmations (for example, Dolly Parton's historic missing Sheet date) are applied **before** checking for unresolved counted passings, so a legitimate backfill does not become an erroneous blocker or duplicate the awarded points. Invalid or unsupported data produces a **metadata-only failure issue**, retains the prior encrypted baseline and does not deploy.

For independently verified dates of death, the recorded point value is also checked against the club's calendar-age and doubled-diamond rules, except for explicitly approved group allocations such as Kevin Keegan's split. Repeated instances of the same celebrity across members must use the same group discovery date. Literal changes to unawarded point values are publishable; routine ageing formula recalculations remain non-publishing events.\n\nA successful GitHub Pages build alone is no longer the publication success criterion; the public `data/celebration.json` must also match the validated committed file. Public visitors' browsers request the register with a no-store cache policy when loading the page, to avoid serving a stale JSON response from their own browser cache.

### What updates automatically

Every successful normal hourly check reimports the current workbook and compares the validated public fields to the website, even when the encrypted monitor baseline already includes an earlier edit. Meaningful, supported edits to member names and selections, recorded scores, formulas, deaths, group-recorded dates and button descriptions publish together if all mapping, date, scoring and external-evidence checks pass. Standings, searchable lists, commemorations, badges and draft previews recalculate from the same public register.

### What needs review or cannot be sensed automatically

- A new annual competition, new member, unknown tab, ambiguous renamed tab, changed source formula grammar, contested death or a new unverified passing that cannot be corroborated is **not** an authorised automatic publishing event. It remains pending with an issue until the cause is reviewed. An unsafe source correction is not silently accepted.
- A format-only edit, note-only edit, or routine formula recalculation that changes no *published* content does not produce a needless website deployment. Purely calendar-driven age changes remain anchored to the most recent published register snapshot; an unchanged source register does not force a new snapshot each day.
- The Sheets API cannot fully observe all drawing/image-layer changes. Replacing portraits or other website assets, altering official rules, club event details, or changing an unrelated page is a separate editorial/deployment task. The API monitor cannot promise to publish those from a spreadsheet edit.
- Google/GitHub scheduling **requests hourly polling at minute 17**, not an instant Google Sheets edit webhook. Scheduled events may be delayed or dropped under GitHub load; network failure, a missing/expired encrypted baseline or permission problems can also delay publication. Failures are reported and the last good state is preserved for retry. Open browser tabs do not instantly refresh themselves; a page reload loads the new data after deployment.

The automation must stay **read-only** toward the Google Sheet. Public member data is only written to the two allowlisted website JSON files; worksheet contents, formulas and notes outside those public fields stay out of GitHub issues and artifacts except for the existing encrypted report.

## Routine efficiency

Each normal run still reads and validates the workbook, reconciles published fields,
checks any new death evidence, confirms live public data and promotes encrypted state
only after success. The full regression suite runs when validated public JSON changes;
unchanged hourly observations reuse reviewed code qualification. Backend/monitor tests
still run in PR CI. Annals-only edits no longer trigger extra Sheet runs.

The existing monitor remains hourly-configured (off-peak minute 17 rather than 58); encrypted baseline/report retention, fail-closed publication, read-only Google access and notification behaviour are unchanged. Do not reinitialise
the baseline or repeat initial acceptance for ordinary repository updates.
