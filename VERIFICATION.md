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
