#!/bin/bash
# Starts the local OpenAI-compatible model server on Apple Silicon (MLX). The GPU cannot be used
# from Docker, so the server runs on the host.
#
# Usage: infra/scripts/llm_up.sh            (model from LLM_MODEL in .env)
#        LLM_SERVER_COMMAND="..." infra/scripts/llm_up.sh   (use another server command)
#
# Flags differ between server versions. Check `mlx-openai-server launch --help` for the version
# you installed and set LLM_SERVER_COMMAND if they differ from the defaults below.
set -euo pipefail
cd "$(dirname "$0")/../.."
set -a; . ./.env; set +a
PORT="${LLM_PORT:-8000}"
PARSER="${LLM_TOOL_PARSER:-qwen3_coder}"
if [ -n "${LLM_SERVER_COMMAND:-}" ]; then
  exec bash -c "$LLM_SERVER_COMMAND"
fi
if command -v mlx-openai-server >/dev/null 2>&1; then
  exec mlx-openai-server launch --model-path "$LLM_MODEL" --model-type lm \
    --tool-call-parser "$PARSER" --port "$PORT"
fi
echo "mlx-openai-server is not installed; falling back to mlx_lm.server (no tool-call parser)." >&2
exec python -m mlx_lm.server --model "$LLM_MODEL" --port "$PORT"
