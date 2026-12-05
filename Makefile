.PHONY: ingest covariates forecast backtest api demo evals

ingest:
	uv run python -m ingest.run

covariates:
	uv run python -m sources.weather
	uv run python -m sources.calendar
	uv run python -m sources.events

forecast:
	uv run python -m forecast.service

MODEL ?= 209M

backtest:
	uv run python -m backtest.run --start $(START) --end $(END) --model $(MODEL)

api:
	uv run uvicorn api.main:app --reload --port 8000

demo:
	uv run python -m scripts.demo

evals:
	uv run python -m evals.run
