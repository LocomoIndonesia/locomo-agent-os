# Custom PostgreSQL 15 image combining pgvector + Apache AGE
# Preserves 100% PG15 major-version compatibility with existing `locomo_pg_data` volume.
FROM pgvector/pgvector:pg15

ARG AGE_GIT_REF=release/PG15/1.6.0

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        bison \
        flex \
        git \
        ca-certificates \
        postgresql-server-dev-15 \
    && git clone --depth 1 --branch "${AGE_GIT_REF}" https://github.com/apache/age.git /tmp/age \
    && make -C /tmp/age PG_CONFIG=/usr/bin/pg_config install \
    && rm -rf /tmp/age \
    && apt-get purge -y --auto-remove \
        build-essential \
        bison \
        flex \
        git \
        postgresql-server-dev-15 \
    && rm -rf /var/lib/apt/lists/*
