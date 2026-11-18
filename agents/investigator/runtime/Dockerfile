FROM python:3.13-slim@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90
# Replaced by an immutable local image ID in every finalized manifest.
WORKDIR /runtime
COPY requirements.txt /runtime/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r requirements.txt
ENV PYTHONDONTWRITEBYTECODE=1 MPLCONFIGDIR=/tmp/matplotlib HOME=/tmp
WORKDIR /outputs
USER 65534:65534
ENTRYPOINT ["python", "-I", "/program/job.py"]
