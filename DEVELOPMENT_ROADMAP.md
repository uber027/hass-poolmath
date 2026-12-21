# Pool Math Fork Development Roadmap

Starting checkpoint: `fix/ha-compatibility` at `180e56f188633a7702f0d4c7cbb7d163f380bbf0`.

Status terms: **Implemented** means present in the branch; **Verified** means exercised by an actual automated/live check; **Blocked** means the task cannot be completed with currently available information or access.

## Status

| ID | Work | Status | Test status | Dependencies / notes |
|---|---|---|---|---|
| R1 | Reliability, API validation, retry/backoff, and HA compatibility | In progress | Local suite passed | Shared timestamp parser normalizes epochs and ISO timestamps to UTC for comparisons. Callback values retain their original format. |
| R2 | Privacy-safe diagnostics and logging | In progress | Local suite passed | Coordinator and config flow omit sensitive exception details. Broader audit remains. |
| C1 | Pool configuration parsing, enums, units, and entities | In progress | Existing integration tests present; not run | Verify mappings from authoritative evidence; preserve unknown values |
| T1 | TFP chemistry targets and dynamic target validation | In progress | Regression passed locally | Current FC defaults remain generic; authoritative CYA/surface guidance research still required |
| M1 | Per-measurement freshness | In progress | Not run | API refresh time is separate from measurement timestamps |
| H1 | Historical chemistry synchronization | Recent-window archive implemented | Synthetic tests passed. Live acceptance pending. | Live structure and chemistry fields confirmed. Public implementation documents test type and timestamp. Live share payload mapping, pagination, backfill and deletion behavior still require verification. |
| H2 | Chemical additions and maintenance tracking | Deferred | Not run | Live structure confirms both categories and the addition amount and unit fields. Parsing remains outside H1. |
| S1 | SWG production intelligence | Not started | Not run | Generic read-only calculations; no automatic control |
| Q1 | Isolated automated QA, CI, HACS, Hassfest, compatibility | In progress | Local suite and hosted pytest passed | Hassfest flagged the redundant aiohttp requirement, which has been removed. Hosted pytest and Hassfest passed on `71bf261`. HACS and live acceptance remain pending. |
| D1 | User/developer docs and changelog | In progress | Not applicable | Document only behavior confirmed in code |
| U1 | Focused upstream contribution preparation | Not started | Not applicable | No upstream PRs without Jason's approval |
| L1 | Versioned HACS release preparation | Not started | Not applicable | No release publication without Jason's approval |

## Repository baseline observed

- Integration includes a Pool Math client, coordinator, sensors, binary sensors, configuration flow, pool configuration parser, diagnostics, and chemistry targets.
- Existing tests cover client behavior, reliability, config flow, coordinator, diagnostics, entity IDs, and sensors.
- A Hassfest GitHub Actions workflow exists; inspect/extend it as needed.
- Existing branch history must remain fast-forward only; keep the integrated branch and use focused branches for upstream-ready contributions.

## Checkpoint

The local suite passed with 97 tests and 7 subtests on Python 3.13 and Home Assistant 2026.2.3. Install the same test toolchain in an isolated environment with `python -m pip install -r requirements-test.txt` and run `python -m pytest -q`. Config flow tests cover duplicate entry rejection through Home Assistant. The timestamp regression covers mixed epochs, ISO offsets, and timezone-naive values.

New entries save the share code in Home Assistant options. Existing entries can add or replace it through Configure after the integration verifies the pool identity. Entries without the code continue to work. Diagnostics redact share credentials and report exception types. The history request uses the verified share endpoint with `recentLogs=100` and validates the returned pool identity. The synchronization job runs separately from current polling.

Local verification passed 145 tests and 7 subtests on Python 3.13 and Home Assistant 2026.2.3, including 22 new H1 checks. The tests use synthetic responses and cover the UTC timestamp, stored record identity, unchanged windows, edits, missing versus null values, lifecycle, request failures, and rate limits. Ruff passed for the new code and tests.

## H1 history checkpoint

- The live sample from the share endpoint had a `pools` array with one pool wrapper containing `recentLogs` alongside pool metadata. The window held 87 records, including 73 chemistry tests, 12 additions, and 2 maintenance logs. The current pool endpoint did not return equivalent history.
- Git history used individual measurement timestamps from the current overview and had no mapping for the historical aliases. The public PoolMath LabCOM sync project's [test log and timeline models](https://github.com/wolfson292/poolmath-labcom-sync/blob/69fb66ff11ccbdecf2396e055ef1c99ba6bbb76d/src/PoolSync/PoolMath/PoolMathModels.cs#L270) document `type=testlog` and `logTimestamp` on test logs. Its [serialization tests](https://github.com/wolfson292/poolmath-labcom-sync/blob/69fb66ff11ccbdecf2396e055ef1c99ba6bbb76d/tests/PoolSync.Tests/PoolMathTestLogSerializationTests.cs#L20) corroborate the field names and identify `_ts` as server assigned. H1 uses the offset-aware `logTimestamp` and does not substitute `_ts`, a receipt time, or the current overview timestamps. The sanitized share sample confirms compatible types. The live acceptance run still needs to confirm the exact share field names and type value.
- A private Home Assistant Store file per config entry retains chemistry observations by account, pool, and record ID. An unchanged window triggers no save. A changed observation updates the same ID and a missing record leaves the archive alone. An explicitly marked deleted observation is skipped without removing its archived copy while deletion behavior is unverified. Conflicting copies of a record within one window invalidate that window.
- The first sync is scheduled two minutes after setup when the entry has a share code. Further syncs run hourly and honor a longer history Retry-After. Normal polling and entity updates have their own coordinator. History sync does not write to Recorder or publish statistics. Remote pagination, complete backfill, stale-response ordering, and deletion reconciliation are outside this checkpoint.

### Live acceptance checklist for H1

1. In an authorized Home Assistant test installation, install this branch and reload the integration with a saved share URL for the same pool. Verify that current chemistry entities populate on setup.
2. After the first history sync, inspect the private `.storage/poolmath.history.<entry_id>` file locally. Confirm the archive contains only the correct account and pool, with UTC `measured_at` values that match known chemistry test times. Check that zero and null measurements remain distinct and that additions and maintenance are absent. Keep archive data private.
3. Reload or restart and let the same history window sync again. Confirm the record count stays stable if there were no new tests. After a new test, confirm exactly one new record and that older records still exist when they age out of the recent window.
4. In the test installation, simulate a failed history request while permitting current pool polling. Confirm the existing archive remains and current sensors continue refreshing. Live acceptance is pending.

## Collect a history schema sample

Run the following from the repository in a private interactive terminal with Python 3. It makes one read request to the verified Pool Math endpoint and uses only the Python standard library.

```sh
python3 scripts/inspect_history_schema.py > poolmath-schema.json
```

Enter the share code at the hidden prompt. The report discovers structure automatically. To inspect an existing private response without a network request, add `--input /path/to/private-response.json`.

The report includes JSON types, field presence counts, observed nulls, array length counts, and counts for record variants with the same field names and JSON types. It recognizes ISO dates, ISO datetimes with and without offsets, and likely Unix timestamps in seconds and milliseconds. Numeric timestamp detection uses the years 2000 through 2099 as a heuristic.

Only a fixed set of public schema labels can appear verbatim. Unknown keys and any labels that match a string value or the entered share code use local aliases such as `$field_1`. Scalar values and the raw response are excluded. An aliased field's exact name and the meaning of individual record variants may still need targeted confirmation. Pagination and edit and deletion semantics remain unverified.

## Change log

- 2026-12-21: Initial roadmap reconciled against branch tree and key source files at baseline SHA above.
