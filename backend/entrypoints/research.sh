#!/bin/sh
set -eu
exec sh "$(dirname "$0")/backend.sh" -m app.workflow_cli "$@"
