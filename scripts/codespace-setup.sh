#!/usr/bin/env bash
# Первый запуск Codespace: зависимости и .env с безопасными демо-значениями.
# Повторный запуск ничего не ломает: готовый .env не перезаписывается.
set -euo pipefail
cd "$(dirname "$0")/.."

PYTHON="${PYTHON:-python}"
"$PYTHON" -m pip install --upgrade pip >/dev/null
"$PYTHON" -m pip install -r requirements.txt

if [ ! -f .env ]; then
  cp .env.example .env
  secret_key="$("$PYTHON" -c 'import secrets; print(secrets.token_urlsafe(32))')"
  admin_token="$("$PYTHON" -c 'import secrets; print(secrets.token_urlsafe(12))')"
  # sed без -i, чтобы одинаково работало на Linux и macOS
  sed -e "s|^SECRET_KEY=.*|SECRET_KEY=${secret_key}|" \
      -e "s|^ADMIN_TOKEN=.*|ADMIN_TOKEN=${admin_token}|" \
      -e "s|^LLM_PROVIDER=.*|LLM_PROVIDER=mock|" \
      -e "s|^VIDEO_PROVIDER=.*|VIDEO_PROVIDER=demo|" \
      -e "s|^PAYMENT_MODE=.*|PAYMENT_MODE=off|" \
      -e "s|^DEMO_MODE=.*|DEMO_MODE=true|" \
      .env > .env.tmp && mv .env.tmp .env
  echo "Создан .env с демо-значениями. Пароль админки: строка ADMIN_TOKEN в файле .env"
fi

# База SQLite и таблицы создаются сами при старте приложения (python -m app)
mkdir -p data
echo "Готово. Сайт запустится сам: scripts/codespace-start.sh"
