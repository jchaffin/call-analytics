.PHONY: dev prod db-push db-seed db-clean

dev:
	@echo "Starting dev via scripts/start.sh"
	./scripts/start.sh

prod:
	@echo "Building dashboard"
	cd dashboard && yarn build
	@echo "Starting backend :8000 and dashboard :3000"
	( cd backend && PORT=8000 python main.py ) & \
	( cd dashboard && yarn start )

db-push:
	cd dashboard && yarn prisma db push

db-seed:
	cd dashboard && yarn db:seed

db-clean:
	cd dashboard && yarn db:clean


