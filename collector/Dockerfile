FROM python:3.12-slim
WORKDIR /app
COPY collector/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY collector/ ./collector/
# analytics.py is shared with the API so the nightly rollup and the dashboard
# compute identically; tools/ ships here because this is the only image with
# both the Growatt client and database access, which is what backfill needs.
COPY api/analytics.py ./api/analytics.py
COPY tools/ ./tools/
RUN touch api/__init__.py
ENV PYTHONUNBUFFERED=1
CMD ["python", "-m", "collector.main"]
