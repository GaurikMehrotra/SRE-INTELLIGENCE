#!/bin/sh
R=${OBS_ROOT:-/tmp/sentinel-obs}; Z=$R/sandbox.sh; L=$R/logs; D=$R/data; T=10800
trap 'kill $(jobs -p) 2>/dev/null; wait; exit 0' TERM INT
$Z $T $R/bin/loki -config.file=$R/conf/loki.yaml > $L/loki.log 2>&1 &
$Z $T $R/bin/tempo -config.file=$R/conf/tempo.yaml > $L/tempo.log 2>&1 &
$Z $T $R/bin/otelcol-contrib --config=$R/conf/otel.yaml > $L/otel.log 2>&1 &
$Z $T $R/bin/prometheus --config.file=$R/conf/prometheus.yml --storage.tsdb.path=$D/prom --storage.tsdb.retention.time=6h --web.listen-address=127.0.0.1:9090 > $L/prom.log 2>&1 &
$Z $T $R/bin/alertmanager --config.file=$R/conf/am.yml --storage.path=$D/am --web.listen-address=127.0.0.1:9093 --cluster.listen-address= > $L/am.log 2>&1 &
wait
