# archive/

Code that is kept for reference only. None of it is imported by the app, installed
by `requirements.txt`, built into Docker images, or tested. Don't import from here.

- `ai_engine/`: the multi-agent "swarm" extraction framework (control plane, workers,
  RabbitMQ/asyncpg persistence). It was never wired into the live request path. Module 1
  extraction is `backend/extractor.py`. Archived 2026-09-26 because there are no plans to use it.
- `backend/goal_listener.py`: the RabbitMQ listener for `ai_engine`'s control plane.
- `backend/generic_extractor.py`: the generic scraper behind the deleted `generic_api.py`.

To revive any of it, move it back and re-add its dependencies (`aio-pika`, `asyncpg`,
`beautifulsoup4`, among others).
