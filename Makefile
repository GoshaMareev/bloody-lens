.PHONY: up down test integration lens rag lens-stop lens-test rag-test
up lens rag:
	docker compose up --build -d --wait
down lens-stop:
	docker compose down
test: lens-test rag-test metrics-test
lens-test:
	docker compose exec -T lens python /app/check.py
rag-test:
	docker compose exec -T lens python - < lens/check_rag.py
integration:
	./tests/integration.sh

.PHONY: metrics-test pressure
metrics-test:
	docker run --rm -i --network none --read-only --cap-drop ALL -v "$(CURDIR)/collector:/collector:ro" -e PYTHONPATH=/collector bloody-lens-app:0.2 python - < tests/metrics_test.py
pressure:
	./tests/pressure.sh
