#!/usr/bin/env bash
# Writes backend/.env for a server, with private tokens. Never overwrites an existing file.
set -euo pipefail
cd "$(dirname "$0")/.."

env_file=backend/.env
if [ -e "$env_file" ]; then
  echo "$env_file already exists, so nothing was changed."
  exit 0
fi

operator=$(openssl rand -hex 16)
organizer=$(openssl rand -hex 16)

umask 077
cat > "$env_file" <<EOF
LLM_PROVIDER=hosted
LLM_BASE_URL=${LLM_BASE_URL:-http://ollama:11434/v1}
LLM_MODEL=${LLM_MODEL:-qwen2.5:1.5b}
LLM_API_KEY=
# The first question after a start waits for the model to load.
LLM_TIMEOUT_SECONDS=90
# Long enough to talk to a client between questions.
SESSION_TIMEOUT_SECONDS=1800
OPERATOR_TOKENS=$operator:harbor-and-hearth
ORGANIZER_TOKENS=$organizer:harbor-and-hearth
EOF

echo "Created $env_file. Save these two tokens in a password manager."
echo "Operator token (edit what the host knows):  $operator"
echo "Organizer token (see questions' mood/topics): $organizer"
