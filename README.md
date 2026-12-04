# Dispatch

Waseem Abu Esaid entered this service in the Dispatch track of the TLV Dark Factory Buildathon.

Dispatch is a local food-delivery service built by four Band Desktop seats. Customers place orders, couriers report deliveries, and operations staff inspect the resulting dispatches and accounts. Each stage directory contains its own source, Dockerfile and run instructions.

| Seat | Responsibility |
| --- | --- |
| Factory Coordinator Graded | Release requirements, integrate the HTTP and storage layers, record independent review and freeze each stage |
| Backend Engineer Graded | Implement the service contract, data model and transitions |
| Frontend Engineer Graded | Implement the dispatch policy, packaging and user-facing interface |
| QA Reviewer Graded | Build clean revisions, exercise the packaged service, reconcile outcomes and report release findings |

| Stage | Service | Run locally |
| --- | --- | --- |
| 1 | One-order dispatch, ledger, idempotency and state transfer | [Stage 1 startup](stage-1/RUN.md) |
| 2 | Multi-order routes, shared travel pay, historical queries and the operations console | [Stage 2 startup](stage-2/RUN.md) |
| 3 | Traffic, shifts, scheduled orders, late reports and delivery estimates | [Stage 3 startup](stage-3/RUN.md) |
| 4 | Cancellations, offline couriers, undo and two-restaurant orders | [Stage 4 startup](stage-4/RUN.md) |

The [release record](VERIFICATION.md) links exact source trees to measured outcomes. The [factory guide](FACTORY.md) describes the working arrangement, and the [seat mandates](mandates/) identify the models and standing instructions used for this run.
