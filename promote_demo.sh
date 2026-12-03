#!/bin/bash
set -e

SOURCE_JSON="data/data.candidate.json"
if [ ! -f "$SOURCE_JSON" ]; then
    if [ -f "data/data.candidate-worker-pilot.json" ]; then
        SOURCE_JSON="data/data.candidate-worker-pilot.json"
    else
        echo "[-] Error: data.candidate.json not found."
        exit 1
    fi
fi

cp "$SOURCE_JSON" docs/data.json
echo "[+] Promoted candidate data to docs/data.json successfully!"
