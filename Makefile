.PHONY: up down test integration lens rag lens-stop lens-test rag-test
up lens rag:
	docker compose up --build -d --wait
down lens-stop:
	docker compose down
test: lens-test rag-test
lens-test:
	docker compose exec -T lens python /app/check.py
rag-test:
	docker compose exec -T lens python - < lens/check_rag.py
integration:
	./tests/integration.sh
