# Deliberately broken release used by the rehearsal's forced-bad-deploy step.
# Passes /health and /ready (so the rollout completes, like a real regression
# that only shows up under traffic) and answers every other path with HTTP 500.
FROM python:3.13-slim
COPY server.py /server.py
USER 1000
CMD ["python", "/server.py"]
