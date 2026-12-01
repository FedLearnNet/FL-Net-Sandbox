#!/bin/sh

# Starts the test platform and all clients (every directory in clients/ that
# has a docker-compose.yml) in parallel using `docker compose up -d`.

cd "$(dirname "$0")" || exit 1

if [ ! -f data/sapbert/sapbert.onnx ]; then
    echo "ERROR: data/sapbert/sapbert.onnx is missing. Reinitialize the bundle to download it: python3 init_test_bundle.py" >&2
    echo "This deletes the existing deployments including all their data." >&2
    echo "Alternatively, download it manually and save it as data/sapbert/sapbert.onnx: https://cloud.uni-hamburg.de/s/DmNHT4ZjzPNNc4b/download" >&2
    exit 1
fi

# Space separated, so deployment directory names must not contain whitespace.
DEPLOYMENTS="platforms/test"
for dir in clients/*/; do
    [ -f "$dir/docker-compose.yml" ] && DEPLOYMENTS="$DEPLOYMENTS ${dir%/}"
done

JOBS=""
for dir in $DEPLOYMENTS; do
    # Run from within the directory so compose finds its docker-compose.yml and .env.
    # Output is prefixed with the directory to keep the parallel logs readable.
    # The exit code of compose (not sed) is passed out of the pipe via fd 3.
    (
        cd "$dir" || exit 1
        docker compose config --images | grep -Ev ':(testingtag|tmptag)$' | xargs -n1 docker pull || exit 1
        status=$( { { docker compose up -d 2>&1; echo $? >&3; } | sed -u "s|^|[$dir] |" >&4; } 3>&1 ) 4>&1
        exit "$status"
    ) &
    JOBS="$JOBS $!:$dir"
done

FAILED=""
for job in $JOBS; do
    wait "${job%%:*}" || FAILED="$FAILED ${job#*:}"
done

if [ -n "$FAILED" ]; then
    echo "Failed to start:$FAILED" >&2
    exit 1
fi

echo "Started: $DEPLOYMENTS"
