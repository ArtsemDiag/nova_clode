#!/bin/bash
# Запуск Nova Workshop CRM локально на этом Mac.
# Двойной клик по файлу откроет Terminal и поднимет сервер.
# Остановить сервер: Ctrl+C в этом окне Terminal.

cd "$(dirname "$0")" || exit 1

# Остановить ранее запущенный сервер на порту 8080 — иначе новый код не подхватится
# (старый процесс продолжит занимать порт, и изменения не применятся).
EXISTING="$(lsof -ti tcp:8080 2>/dev/null)"
if [ -n "$EXISTING" ]; then
  echo "Останавливаю предыдущий сервер (PID: $EXISTING)…"
  kill $EXISTING 2>/dev/null
  sleep 1
  STILL="$(lsof -ti tcp:8080 2>/dev/null)"
  [ -n "$STILL" ] && kill -9 $STILL 2>/dev/null && sleep 1
fi

echo "Запускаю Nova Workshop CRM…"
echo "Когда увидите строку 'Auto Centrum Nova działa…', откройте в браузере:"
echo "    http://127.0.0.1:8080"
echo

# Открыть браузер автоматически через 3 секунды после старта.
( sleep 3; open "http://127.0.0.1:8080" ) &

exec python3 backend/server.py
