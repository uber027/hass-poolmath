# Pool Math Fork Development Roadmap

Baseline: `fix/ha-compatibility` at `32619f936b7378e07527d1702f1b0ea3abaaa423` (2026-12-21).

Status terms: **Implemented** means present in the branch; **Verified** means exercised by an actual automated/live check; **Blocked** means the task cannot be completed with currently available information or access. The fork checkout is not mounted in this execution workspace, so changes and repository reads use the GitHub connector. Automated tests cannot be run locally until a suitable isolated Python/HA environment is available.

## Status

| ID | Work | Status | Test status | Dependencies / notes |
|---|---|---|---|---|
| R1 | Reliability, API validation, retry/backoff, and HA compatibility | In progress | Existing synthetic reliability tests present; not run this session | Latest commit claims ISO/epoch timestamp support; verify implementation and tests |
| R2 | Privacy-safe diagnostics and logging | In progress | Not run | Coordinator currently logs exception text; audit for identifiers/secrets |
| C1 | Pool configuration parsing, enums, units, and entities | In progress | Existing integration tests present; not run | Verify mappings from authoritative evidence; preserve unknown values |
| T1 | TFP chemistry targets and dynamic target validation | In progress | Existing target code present; not run | Current FC defaults are generic and explicitly comment that they vary with CYA |
| M1 | Per-measurement freshness | In progress | Not run | API refresh time is separate from measurement timestamps |
| H1 | Historical chemistry synchronization | Not started | Not run | Requires verified share/history endpoint and secure share-code migration |
| H2 | Chemical additions and maintenance tracking | Not started | Not run | Depends on verified history schema |
| S1 | SWG production intelligence | Not started | Not run | Generic read-only calculations; no automatic control |
| Q1 | Isolated automated QA, CI, HACS, Hassfest, compatibility | In progress | Present tests/workflow not run here | Do not install dependencies in production HA |
| D1 | User/developer docs and changelog | In progress | Not applicable | Document only behavior confirmed in code |
| U1 | Focused upstream contribution preparation | Not started | Not applicable | No upstream PRs without Jason's approval |
| L1 | Versioned HACS release preparation | Not started | Not applicable | No release publication without Jason's approval |

## Repository baseline observed

- Integration includes a Pool Math client, coordinator, sensors, binary sensors, configuration flow, pool configuration parser, diagnostics, and chemistry targets.
- Existing tests cover client behavior, reliability, config flow, coordinator, diagnostics, entity IDs, and sensors.
- A Hassfest GitHub Actions workflow exists; inspect/extend it as needed.
- Existing branch history must remain fast-forward only; keep the integrated branch and use focused branches for upstream-ready contributions.

## Checkpoint

At this checkpoint no roadmap implementation changes have been committed beyond this file. The current execution environment initially mounted no Git checkout; use GitHub connector operations to inspect and change the branch. Do not report tests as run unless a test runner actually executes. Next: inspect timestamp handling and coordinator logging; verify API history availability before implementing historical features; proceed with independent, evidence-backed work while documenting blockers.

## Change log

- 2026-12-21: Initial roadmap reconciled against branch tree and key source files at baseline SHA above.
