# Dispatch release record

All paths under `checks/` are relative to the supplied workspace, beside the result repository. The organizer checkout was `6a0e0257285c5ae698f40dca68d0b7117e1adda4`. The result repository began with the four generic mandates at `8d8e681e746019c5d7cb013b5893a725a9ea377c`.

## Stage 1

| Release fact | Recorded value |
| --- | --- |
| Freeze tag | `dispatch-stage-1` |
| Commit | `0077bd58047b96446809d23de7296b899c8f82d7` |
| Stage folder tree | `286b7474024811940ab5e57697f109b6fbfdc584` |
| Independent run | `checks/qa-reviewer-graded/stage1-0077bd58047b-20261202T114648-488255` |
| Reproduction | `bash checks/qa-reviewer-graded/run_stage1.sh 0077bd58047b96446809d23de7296b899c8f82d7 all` from the workspace in WSL |

The reviewer built a clean detached checkout, ran the default container command on an internal Docker network with 2 vCPU and 3 GiB, and ran only the released organizer suite using its direct-URL mode. All five shipped checks passed. The independent contract, concurrency, integer, day, storage-volume and reference-policy phases returned zero.

On generated day 20261202, the service accepted and delivered 4,477 of 5,000 offers. Its value was 37,578,513 agorot. The reviewer's reference accepted and delivered 4,435 for 37,264,200 agorot. QA reconciled order and courier state, ledger totals, historical retry responses and the final summary after process loss and transfer between containers.

A second day used 300 restaurants and 200 couriers and delivered all 5,000 offers on time. Fifty simultaneous reads at full volume matched the expected results. The full snapshot took 208 ms to export and 754 ms to import. In the separate concurrent mutation and replay checks, p99 was 467 ms and the maximum was 491 ms across 410 normal calls. The held judging days and private tests remain organizer-only.

## Stage 2

| Release fact | Recorded value |
| --- | --- |
| Freeze tag | `dispatch-stage-2` |
| Commit | `643852ba66e95b32042c3c711e28b05e23af63fb` |
| Stage folder tree | `a9b0d5431026145d82bf3f2bde62f882aad6cb3e` |
| Full independent run | `checks/qa-reviewer-graded/stage2-643852ba66e9-20261202T124608-495034` |
| Occupied fleet | `checks/qa-reviewer-graded/stage2-occupied-643852ba66e9-20261202T124507-494722-internal` |
| Reproduction | Run `bash checks/qa-reviewer-graded/run_stage2.sh 643852ba66e95b32042c3c711e28b05e23af63fb all` and `bash checks/qa-reviewer-graded/run_stage2_occupied.sh 643852ba66e95b32042c3c711e28b05e23af63fb internal recover` in WSL |

The exact candidate passed all 5 Stage 1 and 6 Stage 2 shipped checks. Desktop and mobile Chromium checks exercised token failure, empty and populated views, filtering and refresh. The audit continued an active day transferred from the frozen Stage 1 service, including seven legacy replay cases. It also checked shared pay, route locks, historical queries, crash recovery and state transfer on the native Stage 2 image.

On generated day 20261203, the original candidate at `d2491e7` scored 40,391,640 agorot. Forecasting the next available carrying slot raised the value to 41,755,430, with 4,867 deliveries out of 5,000 offers. The independent reference scored 41,997,377. A separate full-state day accepted and delivered all 5,000 orders and reached four simultaneous holds per courier.

The occupied-fleet workload filled 200 couriers with four live orders each, then placed 50 more orders concurrently. At `5a8b3b4`, a client using the local relay saw three responses exceed one second and a maximum of 1,038 ms. Reusing route prefixes and narrowing the database projection preserved the generated day's result. On the frozen build the reviewer ran the client inside the internal Docker network. All 50 placements returned 201 with p95 of 761 ms and a maximum of 803 ms. QA reconciled the new orders and replay responses.

## Stage 3

| Release fact | Recorded value |
| --- | --- |
| Freeze tag | `dispatch-stage-3` |
| Commit | `ffc1d8ef712fe36ff993d703c6989cad050c14c3` |
| Stage folder tree | `dc5fbfb2c9b7e77c01051d47b6242f44c84ddd65` |
| Full independent run | `checks/qa-reviewer-graded/stage3-ffc1d8ef712f-20261202T130404-496867` |
| Focused recovery recheck | `checks/qa-reviewer-graded/stage3-ffc1d8ef712f-20261202T131144-498136` |
| Reproduction | Run `bash checks/qa-reviewer-graded/run_stage3.sh ffc1d8ef712fe36ff993d703c6989cad050c14c3 all` in WSL. The focused run uses `occupied` in place of `all`. |

All 17 shipped checks across the three released stages passed. Both frozen predecessor images supplied active transfer fixtures. The broad run completed the contract, console, upgrade and day phases. It exited 1 because the occupied-fleet driver's restart-health probe could not import a QA module. The reviewer corrected the driver's import path and reran that entire phase on the same source tree. The rerun exited 0. All 50 concurrent admissions returned 201, the maximum latency was 675 ms, and every reply replayed after both SIGKILL and cross-container restore.

On generated day 20261204, Dispatch delivered 3,351 orders from 5,000 offers, including 732 scheduled orders. The audit reconciled 331 late reports and 136 deliveries received out of timestamp order. Value was 27,671,195 agorot against the reviewer's matched reference of 27,770,830. The full-storage workload delivered all 5,000 orders and reconciled 522 late reports. The reference evidence is in `checks/qa-reviewer-graded/stage3-reference-ffc1d8e-seed-20261204.log`.
