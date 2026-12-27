#!/bin/sh
set -eu

image=$1
reports=$2
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
container=$(docker run -d --rm -p 127.0.0.1:8765:8765 "$image")
cleanup() {
    code=$?
    if [ "$code" -ne 0 ]; then
        docker logs "$container" >&2 || true
    fi
    docker stop "$container" >/dev/null 2>&1 || true
}
trap cleanup EXIT

for attempt in 1 2 3 4 5 6 7 8 9 10; do
    if curl -fsS http://127.0.0.1:8765/ -o /dev/null; then
        break
    fi
    test "$attempt" -lt 10
    sleep 1
done

test "$(docker image inspect --format '{{.Config.User}}' "$image")" = "10001:10001"
python "$root/tests/check_dashboard_languages.py" --url http://127.0.0.1:8765 --reports "$reports"
