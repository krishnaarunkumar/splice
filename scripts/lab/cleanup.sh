#!/usr/bin/env bash
# Stop labs that were left running. Stopping the process named "splice-lab" makes
# Linux delete its namespaces, interfaces and servers. Nothing else is touched.
set -euo pipefail

if pkill -KILL -u "$(id -u)" -f '^splice-lab '; then
    echo "Stopped the lab."
else
    echo "No lab is running."
fi
