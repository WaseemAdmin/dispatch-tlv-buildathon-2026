# Dispatch

Dispatch helps food-delivery companies organize their daily operations. It assigns orders to couriers, fits compatible orders into existing routes, and estimates arrival times. In the operations console, staff can track active, delivered, and cancelled orders and see each courier's remaining pickup and drop-off stops.

Dispatch keeps the current day's order history and records courier pay, restaurant payouts, and the platform's share per delivery. The day's state can be exported for later review and cost analysis.

Waseem Abu Esaid's entry for the Dispatch track of the TLV Dark Factory Buildathon was built by four Band Desktop seats.

## Demo and presentation

- [Download the final demo video (MP4, 1:48)](https://github.com/WaseemAdmin/dispatch-tlv-buildathon-2026/releases/download/submission-presentation/Dispatch-BAND-Submission-Film.mp4)
- [Download the HackerSquad submission video (MP4, 2:25)](https://github.com/WaseemAdmin/dispatch-tlv-buildathon-2026/releases/download/submission-presentation/TLV-Hackathon-Dispatch-HackerSquad-Final-Chapters.mp4)
- [Download the judging presentation (PowerPoint)](https://github.com/WaseemAdmin/dispatch-tlv-buildathon-2026/releases/download/submission-presentation/Dispatch-BAND-Submission-Deck.pptx)

## How Dispatch handles changes

- **Planning a route.** Dispatch considers the stops already on a courier's route, how many orders they can carry, and when their shift ends. It uses restaurant readiness and traffic to estimate arrival times and looks for ways to fit new orders into existing routes.
- **Cancellations and offline couriers.** Customers can cancel orders that are still waiting for dispatch. When a courier goes offline, orders they have picked nothing up for go back into the pool for reassignment. The courier can finish the orders they have already started picking up.
- **Undoing a mistaken report.** A courier can use Undo if their last accepted report was a mistaken pickup or delivery. Dispatch records the state before an accepted stop report. Undo restores the order and puts the undone stop at the front while keeping the remaining stop order for work the courier still holds. If a courier marked an order delivered too early, Undo makes it active again and removes the completed delivery from the payment ledger.
- **Retries and restarts.** Dispatch saves related order, route, and payment changes together in one SQLite transaction. It returns the saved response when the same request is retried with the same idempotency key. With the database on a persistent Docker volume, a restart can resume the current day.

For an imported first pickup whose older export discarded the courier's starting location, Undo uses the retained pickup location. The independent QA review documents this limit and the separate route-order defect that was fixed and retested. [Stage 4 review](VERIFICATION.md#stage-4)

## Run Dispatch

Start with Stage 4 to see the latest operations console. Follow its Docker startup instructions, check `/health`, then open `http://127.0.0.1:8000/console` and use the operations token for your seeded day. Each stage folder contains its own source, Dockerfile, and startup instructions.

| Stage | Main additions | Run locally | Published checks passed |
| --- | --- | --- | ---: |
| 1 | Single-order dispatch, payment ledger, safe retries, and state transfer | [Stage 1 startup](stage-1/RUN.md) | 5/5 |
| 2 | Multi-order routes, shared travel pay, order history, and the operations console | [Stage 2 startup](stage-2/RUN.md) | 11/11 |
| 3 | Traffic, courier shifts, scheduled orders, late reports, and delivery estimates | [Stage 3 startup](stage-3/RUN.md) | 17/17 |
| 4 | Cancellations, offline couriers, Undo, and orders from two restaurants | [Stage 4 startup](stage-4/RUN.md) | 23/23 |

The organizers' isolated runner checked each folder against the published checks for its stage and all earlier stages. The [Stage 4 limits](FACTORY.md#remaining-limits) cover Undo after a legacy import and concurrent-import coverage.

## How to read the run evidence

- [Factory guide](FACTORY.md) and [seat mandates](mandates/) describe the four roles, their settings, and how independent review worked.
- [Original Band room export](room.json) includes the kickoff, seat handoffs, and QA findings.
- [Model usage](usage.json) records the four-seat usage snapshot by model.
- [Release record](VERIFICATION.md) ties the frozen source revisions to the review results.
