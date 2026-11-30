# Narrow lab image. The runner supplies the selected base and stages only source.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
RUN apt-get update && apt-get install -y --no-install-recommends openssl \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /opt/diet/requirements.txt
RUN pip install --no-cache-dir -r /opt/diet/requirements.txt
COPY src /opt/diet/src
ENV PYTHONPATH=/opt/diet/src PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
