# Run Dispatch Stage 1

From this directory, build the image and start the service with a named volume for SQLite.

```sh
docker build -t dispatch-stage-1 .
docker run --name dispatch-stage-1 --detach --cpus 2 --memory 3g \
  --env PORT=8000 --publish 127.0.0.1:8000:8000 \
  --mount type=volume,source=dispatch-stage-1-data,target=/data \
  dispatch-stage-1
curl --fail --retry 10 --retry-connrefused http://127.0.0.1:8000/health
```

`PORT` selects the container's HTTP port. Match the container side of `--publish` to that value. Keep `DATA_DIR` on the mounted volume when replacing the container to retain orders, ledger entries and idempotency responses.

Admission considers up to eight queued orders per courier and 400 across the fleet. Orders already dispatched are separate. At the fleet limit, an idle courier can still make room by dispatching an order in the same response. The limits keep same-time bursts and long restaurant prep from producing arbitrarily deep routes that each admission has to rescore.
