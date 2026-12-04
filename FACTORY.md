# Running the factory

## Why I chose four seats

I chose four seats so each agent could focus on its own specialty. The backend engineer and frontend engineer cover two different kinds of development, so I gave each a seat. I gave QA its own seat to focus on testing the integrated service and to look for edge cases independently of the engineers who built it. I added a coordinator to divide responsibilities, organize the handoffs and keep the three specialists working together when their work intersects. Clear ownership reduces confusion and conflicting changes.

## Set up the factory

1. Create a fresh Band Desktop room and four Codex seats. Apply the matching mandate and model settings below. Start with empty saved and shared memory.
2. Give the seats access to the same fresh Git checkout and the tools they need to build and test. This run used Git and Docker. Keep requirements in a separate read-only checkout and test output in a sibling directory.
3. Give each seat the distinct Git author listed in its mandate. Limit each agent's commits to its assigned files.

| Seat | Owns | Codex model and effort | Mandate |
| --- | --- | --- | --- |
| Factory Coordinator Graded | Intake, file ownership, integration, and stage freezes | `gpt-6.2-astra`, high | [Coordinator](mandates/factory-coordinator-graded.md) |
| Backend Engineer Graded | Service behavior, data, and backend implementation tests | `gpt-6.2-astra`, high | [Backend](mandates/backend-engineer-graded.md) |
| Frontend Engineer Graded | Interface and startup, or a separate component when there is no interface | `gpt-6.2-sol`, medium | [Frontend](mandates/frontend-engineer-graded.md) |
| QA Reviewer Graded | Independent verification, findings, and rechecks | `gpt-6.2-sol`, high | [QA](mandates/qa-reviewer-graded.md) |

## Run a stage

At the start of the run, the participant sends one kickoff message with the ordered requirement paths, test tools, and workspace locations. The four seats handle the stage decisions and handoffs in the room.

1. **Release the stage.** The coordinator gives the seats only the current stage's requirements, with direct `@handle` handoffs covering inherited behavior, file ownership, interfaces, and acceptance criteria.
2. **Build and hand off.** The engineers agree on their interface in the room and commit changes in their assigned files. The coordinator integrates the changes and sends QA the exact commit, build instructions, and review criteria.
3. **Review independently.** QA builds that commit from a clean checkout. It derives its own expected results and tests through the service's normal entrypoint, including error cases and recovery where applicable. One seat at a time runs heavy checks so other workloads do not distort latency measurements.
4. **Repair and recheck.** If QA finds a blocking defect, it posts how to reproduce it and preserves the failed run. The coordinator assigns the repair and sends QA the replacement commit. QA reruns the failing scenario and the relevant release checks before reporting its result.
5. **Freeze and carry forward.** The coordinator records the review result, any remaining limit, the reviewed commit, and the Git tree for the stage folder. After freezing it, the coordinator copies the frozen sources into the next folder before opening the next stage's requirements. Run the organizer's isolated checks from a clean checkout at the end.

## What this design costs

Separate development and QA add handoffs and clean builds. The coordinator has to track which revision is ready and send each repair back for review. QA gets time to test cases beyond the engineers' implementation checks. In Stage 3, QA found an import-path error in its own recovery test driver. It fixed the driver and reran the checks against the same application tree, which kept the cause of the failure traceable.

Freezing each stage gives the reviewer an exact version to rebuild and an authentic older export to test against. It also preserves earlier data choices. The legacy location gap below is a consequence of data that the earlier versions discarded. The four frozen folders passed their cumulative shipped checks at 5/5, 11/11, 17/17, and 23/23. The [release record](VERIFICATION.md) has the per-stage results and performance measurements.

## What independent QA caught

The first integrated Stage 4 candidate passed all 23 shipped checks. On a separate generated day, QA traced a mismatch at offer 906 between the courier's route and the service's delivery estimate. Undo restored the mistaken pickup to the route but could also put the remaining stops back in an older order. The coordinator repaired Undo to restore the pickup at the front and preserve the remaining stop order the courier had already received.

Both QA messages are searchable by ID in the [original room export](room.json).

| QA result | Commit | Room message ID |
| --- | --- | --- |
| Reported the route-order defect as a release blocker | `932e7f2` | `a7d870ea-3cf0-474d-a187-a4b9e7cc5ec7` |
| Confirmed the repair on the same scenario through 1,300 offers | `ddd364c` | `293e7be2-a907-4528-8f03-16e1e81f0b4d` |

The [Stage 4 release record](VERIFICATION.md#stage-4) identifies the candidate, fix, and independent checks.

## Remaining limits

A separate Undo limit applies when Stage 4 imports a courier whose only recorded stop is a first pickup from Stage 1, 2, or 3. Those stages overwrote the courier's starting location at that pickup. QA showed that different starting locations produced byte-identical old exports. Stage 4 restores the previous location when the record contains it and stores the complete origin for new reports. When the older export lacks the location, Undo restores the order, route, and financial effects and uses the retained pickup location.

The release record includes a full-volume individual import at 908 ms. Throughput and latency for 50 distinct full-volume imports at once remain unmeasured on this release.

## Measured time and model usage

On 2 December 2026 it took **2 hours, 31 minutes and 43 seconds** from the coordinator's first clock reading to the Stage 4 freeze tag, including implementation, review and repair. The clean-checkout verification followed. The interval from the first to the last written seat message in the [room export](room.json) was **2 hours, 52 minutes and 59 seconds**, rounded to the nearest second.

[The usage snapshot](usage.json) combines four provider sessions and records the time range for each model. Its totals cover the work recorded at collection time. The organizer's price table leaves both models unpriced, so the table reports measured token usage.

| Model | Sessions | Uncached input | Cache reads | Cache writes | Output |
| --- | ---: | ---: | ---: | ---: | ---: |
| GPT-6.2 Astra | 2 | 493,044 | 68,262,784 | 0 | 144,207 |
| GPT-6.2 Sol | 2 | 1,100,867 | 147,801,216 | 0 | 344,204 |
