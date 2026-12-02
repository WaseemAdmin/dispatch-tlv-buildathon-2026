# Running the factory

Create one Band Desktop room and four local coding seats. The files under `mandates/` give each seat's runtime, model, effort and standing instructions. Start each with empty memory. Give the seats the same fresh Git checkout and access to a container builder. Put requirements in a separate read-only checkout and test output in a sibling directory. Give each seat a distinct Git author and require path-limited commits so that one seat cannot accidentally commit another's unfinished work.

The human supplies the ordered requirement paths, normal test tools and workspace locations in one room message. The coordinator releases a stage by sending the full current requirements, inherited contract, file ownership, interfaces and acceptance criteria to each seat. The backend engineer owns service behavior. The frontend engineer owns the user interface and packaging, or a separable implementation component when a stage has no interface. Engineers settle interface details directly in the room. The coordinator owns integration and records the exact Git revision under review.

The reviewer works from a clean checkout of the integrated revision and exercises the same built image and public entrypoint a user would run. Keep one owner of resource-intensive checks to make timings interpretable. Collect request outcomes and latencies alongside the resulting state. For persistent services, check the state after process loss and after transfer to another instance. Preserve failed runs, assign each concrete finding to its owner, and name the repaired revision when requesting independent recheck.

Once a stage meets its review criteria, record both the commit and the Git tree for its folder. Copy that tree into the next folder before implementation starts there. A tree ID identifies the exact packaged source even if later commits change documentation or add another folder. The final verification uses a clean checkout and the organizer's isolated build. Store commands, outputs and review findings outside the service's build context.

## Decisions from this run

The service uses a single serialized SQLite transaction per API operation with WAL and full synchronous commits. This simplifies the relationship between a response, a route change and its accounting entry. It also makes time spent planning inside a transaction visible to all callers. The first-stage planner limits the waiting queue to eight orders per courier and 400 across the fleet. An engineer measured 50 near-full admissions in 443 ms in the scheduling component. The independent packaged run separately exercised 50 simultaneous operations.

The first integrated build answered its health check with HTTP 200 and the wrong JSON document for the organizer's runner. The reviewer preserved that failed run, and the coordinator changed the readiness document. The same review also exposed an argument-order mistake in the reviewer's replay driver. The corrected driver successfully reconciled the accepted responses after abrupt restart and transfer to a second instance. On the reviewed first-stage build, a 5,000-offer day scored 37,578,513 agorot and the independent reference policy scored 37,264,200 on the same day. A separate workload delivered all 5,000 orders and reconciled every ledger entry.

In Stage 2, the backend engineer and planner owner reduced database row conversion and repeated route calculations after a 50-client burst exceeded its deadline. The reviewer rebuilt the revised folder and measured a maximum of 803 ms with 800 orders already in couriers' hands. The coordinator kept the failed run alongside the repaired result. The Stage 3 reviewer also found a defect in its own recovery driver. Correcting that driver and rerunning against the same Git tree kept a test failure from being confused with a product failure.

In Stage 4, all shipped examples passed while a generated day exposed a disagreement between a courier's route and the service's delivery estimate. The reviewer located the first disagreement at offer 906. A mistaken pickup had reordered two later deliveries. Undoing the pickup silently restored their old order. The coordinator changed undo to restore the first stop while keeping the remaining route the courier had received. The planner owner separately reused equivalent forecasts for co-located pickups.

The freeze rule had a real cost. Earlier stages overwrote a courier's original location at its first pickup. After the Stage 4 requirements arrived, the team proved that two different seed locations could give the same frozen export. Stage 4 reconstructs undo information from retained predecessor receipts when possible and captures the complete origin for new reports. Exact restoration of an unrecorded predecessor origin remains a contract gap. Future teams can preserve original seed data as part of their ordinary persistence design.

## Measured time and model usage

The first coordinator clock reading was 13:16:37 on 2 December 2026, UTC+02:00. The four Git freeze tags were created at 13:55:08, 14:53:54, 15:15:30 and 15:48:20 on that clock. Requirements, implementation, independent reviews, repairs and freezes took 2 hours, 31 minutes and 43 seconds. Final clean-checkout verification followed.

The coordinator and backend seats used GPT-6.2 Astra. The frontend and QA seats used GPT-6.2 Sol. Each seat supplied a provider-session usage snapshot. The repository's `usage.json` combines the counts by model and records the first and last included provider timestamps. A snapshot taken while a seat is active excludes later work by that seat. The organizer's price table has no rate for either model, so the measured cost is reported in tokens.

| Model | Sessions | Uncached input | Cache reads | Cache writes | Output |
| --- | ---: | ---: | ---: | ---: | ---: |
| GPT-6.2 Astra | 2 | 493,044 | 68,262,784 | 0 | 144,207 |
| GPT-6.2 Sol | 2 | 1,100,867 | 147,801,216 | 0 | 344,204 |
