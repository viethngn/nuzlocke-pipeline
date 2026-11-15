#!/usr/bin/env bash
exec uv run --project "$(dirname "$0")" python -m pipeline.launch.launch start "$@"
