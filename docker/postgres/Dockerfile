# PostgreSQL 18 + PostGIS + pg_cron для периодического обновления
# материализованного представления cars_requiring_maintenance_mv.
FROM postgis/postgis:18-3.6

RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-18-cron \
    && rm -rf /var/lib/apt/lists/*
