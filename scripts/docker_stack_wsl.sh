#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
env_file="$repo_root/.env.docker"
action="${1:-config}"

if [[ ! -f "$env_file" ]]; then
  echo "Missing $env_file" >&2
  echo "Copy .env.docker.example to .env.docker and enter the local secrets first." >&2
  exit 1
fi

compose=(docker compose --env-file "$env_file" --file "$repo_root/compose.yaml")

validate_secrets() {
  if grep -q 'CHANGE_ME_' "$env_file"; then
    echo ".env.docker still contains CHANGE_ME values." >&2
    echo "Enter the existing passwords and API keys before starting containers." >&2
    exit 1
  fi
}

case "$action" in
  config)
    "${compose[@]}" config --quiet
    echo "Docker Compose configuration is valid."
    ;;
  pull)
    validate_secrets
    "${compose[@]}" pull postgres neo4j chroma ollama
    ;;
  build)
    validate_secrets
    "${compose[@]}" build backend frontend reranker
    ;;
  infra-up)
    validate_secrets
    "${compose[@]}" up --detach postgres neo4j chroma
    "${compose[@]}" ps
    ;;
  ai-up)
    validate_secrets
    "${compose[@]}" up --detach ollama reranker
    "${compose[@]}" ps
    ;;
  app-up)
    validate_secrets
    "${compose[@]}" up --detach backend frontend
    "${compose[@]}" ps
    ;;
  up)
    validate_secrets
    "${compose[@]}" up --detach
    "${compose[@]}" ps
    ;;
  status)
    "${compose[@]}" ps
    ;;
  logs)
    "${compose[@]}" logs --tail 200
    ;;
  stop)
    "${compose[@]}" stop
    ;;
  down)
    "${compose[@]}" down
    ;;
  *)
    echo "Usage: $0 {config|pull|build|infra-up|ai-up|app-up|up|status|logs|stop|down}" >&2
    exit 2
    ;;
esac
