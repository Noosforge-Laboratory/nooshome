#!/bin/sh
# Runs any NoosHome command from any folder: ~/nooshome/nooshome.sh setup-code
cd "$(dirname "$(readlink -f "$0")")" && exec python3 -m nooshome "$@"
