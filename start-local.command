#!/bin/bash
# Запуск Nova Workshop CRM локально на этом Mac.
# Двойной клик по файлу откроет Terminal и поднимет сервер.
# Остановить сервер: Ctrl+C в этом окне Terminal.

cd "$(dirname "$0")" || exit 1

echo "Запускаю Nova Workshop CRM…"
echo "Когда увидите строку 'Auto Centrum Nova działa…', откройте в браузере:"
echo "    http://127.0.0.1:8080"
echo

# Открыть браузер автоматически через 3 секунды после старта.
( sleep 3; open "http://127.0.0.1:8080" ) &

exec python3 backend/server.py
