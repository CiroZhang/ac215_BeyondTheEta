#!/usr/bin/env bash
# Shows Kubernetes scaling: sends many requests to the api's /health from inside the cluster for a few minutes, while
# printing how many api copies are running. The api's autoscaler (api.yaml) adds copies when their CPU passes 50%, up
# to 6, and removes them about 5 minutes after the load stops. /health needs no Gemini call, so the test costs nothing
# and changes no data (it writes no prediction logs).
# Usage: k8s/load_test.sh [seconds, default 240] [parallel loops, default 40]
set -euo pipefail
SECONDS_TOTAL=${1:-240}
LOOPS=${2:-40}
NS=beyond-eta

echo "Before:"; kubectl -n $NS get hpa api
# the load: a temporary pod running $LOOPS request loops at once; removed when done
kubectl -n $NS delete pod load --ignore-not-found >/dev/null
kubectl -n $NS run load --image=busybox:1.36 --restart=Never --command -- /bin/sh -c "
  end=\$((\$(date +%s) + $SECONDS_TOTAL))
  for i in \$(seq 1 $LOOPS); do
    (while [ \$(date +%s) -lt \$end ]; do wget -q -O /dev/null http://api:8000/health; done) &
  done
  wait" >/dev/null
echo "Load running for ${SECONDS_TOTAL}s ($LOOPS loops). api copies every 15 s:"
end=$(($(date +%s) + SECONDS_TOTAL + 30))
while [ "$(date +%s)" -lt "$end" ]; do
  echo "$(date +%H:%M:%S) $(kubectl -n $NS get hpa api -o jsonpath='cpu {.status.currentMetrics[0].resource.current.averageUtilization}% of requested, replicas {.status.currentReplicas} -> {.status.desiredReplicas}')"
  sleep 15
done
kubectl -n $NS delete pod load --ignore-not-found >/dev/null
echo "After:"; kubectl -n $NS get hpa api; kubectl -n $NS get pods -l app=api
