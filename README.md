# Checkout Recovery Agent

A background worker investigates failures in a simulated checkout service. It can disable a broken feature on its own, asks an operator before rolling back a release, and waits for help during a payment outage. It checks checkout health before marking an incident as fixed. The default recovery flow runs locally without a model API key.

## Run locally with Docker Compose

Install Docker with Compose v2 and start the Docker engine. From the root of your cloned repository, run:

```sh
docker compose up --build -d --wait
docker compose ps
```

The first build needs internet access to download the Python image and dependencies. Once both services show as healthy, open the [incident dashboard](http://localhost:3001/). An empty Inbox is expected until checkout sends its first alert.

If you still need a working copy, clone the repository and enter it before running the commands above:

```sh
git clone https://github.com/zahraove-ai-engineering/background-agent.git
cd background-agent
```

## Try a recovery

Trigger a feature failure from a terminal:

```sh
curl -X POST http://localhost:3004/demo/feature
```

Wait a few seconds and refresh [Activity](http://localhost:3001/activity). You should see the agent disable the feature and verify checkout health. The incident then appears as `fixed` in the Inbox. The [Events page](http://localhost:3001/events) shows the alerts and current checkout state.

You can also trigger failures from the [checkout API docs](http://localhost:3004/docs) using `POST /demo/{fault}`. Run one scenario at a time.

| Fault | What to expect |
| --- | --- |
| `feature` | The agent disables the feature and verifies recovery automatically. |
| `release` | The agent asks for rollback approval in the Inbox. To test persistence, run `docker compose restart agent` while the request is pending. Refresh the Inbox, approve the original request, and watch Activity for the rollback and health check. |
| `payment` | The agent asks for help and waits. Send `POST /demo/healthy` to simulate the payment provider recovering. The agent verifies the new state and closes the incident. |

## Tests, logs, and shutdown

Run the unit tests while the stack is up:

```sh
docker compose exec agent python -m unittest -v
```

Follow both services' logs with `docker compose logs -f agent checkout`. Stop the stack with `docker compose down`. Each service stores its SQLite database in a separate named volume, so incident history and checkout state survive container recreation. Use `docker compose down -v` only when you want to delete both databases and start fresh.

## How the services fit together

Both FastAPI services use the same image. Compose starts the checkout API first. Checkout queues outgoing alerts in SQLite and retries delivery until the agent acknowledges them. The agent records each intended repair before sending it, so it can retry with the same action ID after an interrupted request.

A healthy checkout *container* means its API is reachable, even when a simulated fault is active. The agent's `/healthz` endpoint checks its worker and database. Run one instance of each service. The dashboard has no authentication and the Compose ports bind to the local machine.

## Debug without Docker

Create and activate a Python 3.12 virtual environment, then install the dependencies from the repository root:

```sh
python -m pip install -r requirements.txt
```

Run each command in its own terminal with the same environment active:

```sh
python -m uvicorn mock_service:app --port 3004
```

```sh
python -m uvicorn app:app --port 3001
```

The same dashboard and demo URLs work in this setup.
