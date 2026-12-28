.PHONY: up down test integration lens rag lens-stop lens-test rag-test
up lens rag:
	docker compose up --build -d --wait
down lens-stop:
	docker compose down
test: lens-test rag-test metrics-test incidents-test
lens-test:
	docker compose exec -T lens python /app/check.py
rag-test:
	docker compose exec -T lens python - < lens/check_rag.py
integration:
	./tests/integration.sh

.PHONY: metrics-test pressure
metrics-test:
	docker run --rm -i --network none --read-only --cap-drop ALL -v "$(CURDIR)/collector:/collector:ro" -e PYTHONPATH=/collector bloody-lens-app:0.3 python - < tests/metrics_test.py
pressure:
	./tests/pressure.sh

.PHONY: incidents-test incident incident-ai
incidents-test:
	docker compose exec -T lens python - < tests/incidents_test.py
incident:
	./tests/incident.sh
incident-ai:
	./tests/incident.sh --openrouter
