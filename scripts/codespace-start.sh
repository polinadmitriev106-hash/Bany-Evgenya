#!/usr/bin/env bash
# Запуск в GitHub Codespaces (или локально): сайт всегда, бот только если задан токен.
# Повторный запуск сначала останавливает прежний процесс по pid-файлу.
set -uo pipefail
cd "$(dirname "$0")/.."

PYTHON="${PYTHON:-python}"
PORT="${WEB_PORT:-8000}"
PID_FILE="data/app.pid"
LOG_FILE="${APP_LOG:-/tmp/fotorolik.log}"
mkdir -p data

# 1. Останавливаем прежний запуск
if [ -f "$PID_FILE" ]; then
  old_pid="$(cat "$PID_FILE" 2>/dev/null || true)"
  if [ -n "$old_pid" ] && kill -0 "$old_pid" 2>/dev/null; then
    echo "Останавливаю прежний процесс $old_pid"
    kill "$old_pid" 2>/dev/null || true
    for _ in $(seq 1 20); do kill -0 "$old_pid" 2>/dev/null || break; sleep 0.5; done
    kill -9 "$old_pid" 2>/dev/null || true
  fi
  rm -f "$PID_FILE"
fi

# 2. Публичный адрес Codespaces: туда ведут ссылки из бота в кабинет
if [ -n "${CODESPACE_NAME:-}" ] && [ -n "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-}" ]; then
  export BASE_URL="https://${CODESPACE_NAME}-${PORT}.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}"
fi
export WEB_HOST=0.0.0.0
# демо-страница /demo (ролик без Telegram): в Codespaces включена, если не выключена явно
if [ -n "${CODESPACE_NAME:-}" ] && [ -z "${DEMO_MODE:-}" ] && ! grep -qE '^DEMO_MODE=' .env 2>/dev/null; then
  export DEMO_MODE=true
fi
export WEB_PORT="$PORT"

# 3. Токен бота: принимаем и TELEGRAM_BOT_TOKEN
if [ -z "${BOT_TOKEN:-}" ] && [ -n "${TELEGRAM_BOT_TOKEN:-}" ]; then
  export BOT_TOKEN="$TELEGRAM_BOT_TOKEN"
fi
bot_token_in_env_file="$(grep -E '^BOT_TOKEN=.+' .env 2>/dev/null || true)"
if [ -n "${BOT_TOKEN:-}" ] || [ -n "$bot_token_in_env_file" ]; then
  export RUN_BOT=true
  echo "Токен бота найден: запускаю бота и сайт"
else
  export RUN_BOT=false
  echo "Токена бота нет: запускаю только сайт."
  echo "Чтобы включить бота: GitHub -> Settings -> Codespaces -> Secrets -> BOT_TOKEN, затем перезапустите Codespace."
fi

# 4. ИИ для подписей: без ключей работает mock
provider="${LLM_PROVIDER:-}"
has_key=""
case "$provider" in
  anthropic) [ -n "${ANTHROPIC_API_KEY:-}" ] && has_key=1 ;;
  gigachat) [ -n "${GIGACHAT_AUTH_KEY:-}" ] && has_key=1 ;;
  openai_compat) [ -n "${OPENAI_COMPAT_API_KEY:-}" ] && [ -n "${OPENAI_COMPAT_BASE_URL:-}" ] && has_key=1 ;;
esac
if [ -n "$provider" ] && [ -z "$has_key" ]; then
  echo "Для LLM_PROVIDER=$provider нет ключа: использую mock"
  export LLM_PROVIDER=mock
fi

# 5. Запуск в фоне
echo "Сайт: ${BASE_URL:-http://localhost:$PORT} (логи: $LOG_FILE)"
nohup "$PYTHON" -m app >> "$LOG_FILE" 2>&1 &
echo $! > "$PID_FILE"
echo "Запущено, pid $(cat "$PID_FILE")"
