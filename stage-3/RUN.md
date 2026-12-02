# Run Dispatch Stage 3

From this directory, build the image and start the service with a named volume for SQLite.

```sh
docker build -t dispatch-stage-3 .
docker run --name dispatch-stage-3 --detach --cpus 2 --memory 3g \
  --env PORT=8000 --publish 127.0.0.1:8000:8000 \
  --mount type=volume,source=dispatch-stage-3-data,target=/data \
  dispatch-stage-3
curl --fail --retry 10 --retry-connrefused http://127.0.0.1:8000/health
```

`PORT` selects the container's HTTP port. Match the container side of `--publish` to that value. Keep `DATA_DIR` on the mounted volume when replacing the container to retain orders, ledger entries and idempotency responses.

Open `http://127.0.0.1:8000/console` and enter the operations token for the seeded day. The console reads the current summary, courier shifts and routes, and up to 50 orders for the selected status. All assets are served by this container.

Admission considers up to eight waiting orders per courier and 400 across the fleet. A courier with room can still receive a dispatch when the waiting queue is full. The planner tests detailed stop insertions for up to ten nearby couriers and tests appending the stops for other eligible couriers. This bounds the work on large fleets while considering every courier for placement.

Each forecast uses the traffic rate at the leg's departure. Couriers receive new work during their shift and can finish held work after it ends. The planner normally waits until within 900 seconds of readiness. It can dispatch up to 1,800 seconds early near the end of a shift, and eligible work can pass orders awaiting readiness.
