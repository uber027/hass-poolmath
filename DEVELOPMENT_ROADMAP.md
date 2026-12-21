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
| H1 | Historical chemistry synchronization | In progress | Not run | Verified share-code endpoint `https://api.poolmathapp.com/share/{share_code}.json?recentLogs=100` returned 87 records in one authorized sample: 73 chemistry, 12 additions, 2 maintenance. Exact fields, pagination, limits, ordering, edits and deletion semantics remain unverified. Current-pool endpoint did not return equivalent history with this parameter. |
| H2 | Chemical additions and maintenance tracking | Not started | Not run | Depends on verified history schema |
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

New entries save the share code in Home Assistant options. Existing entries can add or replace it through Configure after the integration verifies the pool identity. Entries without the code continue to work. Diagnostics redact share credentials and report exception types. The history request uses the verified share endpoint with `recentLogs=100` and validates the returned pool identity. It is currently exercised only with synthetic responses and is separate from polling.

Local verification passed 123 tests and 7 subtests on Python 3.13 and Home Assistant 2026.2.3. This includes 19 synthetic schema inspector checks covering privacy, timestamps, nullability, record variants, nested structure, and both input modes. Ruff checks passed for the inspector and its tests. No live credentials or responses were used. The history parser still depends on confirming the live response envelope and record fields.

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
