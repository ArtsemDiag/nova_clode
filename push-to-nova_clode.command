#!/bin/bash
# Trzymamy wszystko w jednej gałęzi main.
# Skrypt: zatwierdza zmiany, ustawia bieżącą gałąź jako main i wysyła do ArtsemDiag/nova_clode.
# Двойной клик откроет Terminal и сделает всё автоматически.

cd "$(dirname "$0")" || exit 1

REMOTE="nova_clode"
URL="git@github.com:ArtsemDiag/nova_clode.git"

# Снять возможный залипший lock от прерванного процесса git.
[ -f .git/index.lock ] && rm -f .git/index.lock

# Настроить remote.
if git remote get-url "$REMOTE" >/dev/null 2>&1; then
    git remote set-url "$REMOTE" "$URL"
else
    git remote add "$REMOTE" "$URL"
fi

# Закоммитить изменения, если они есть.
if [ -n "$(git status --porcelain)" ]; then
    echo "Сохраняю изменения в коммит…"
    git add -A
    git commit -m "Aktualizacja Nova Workshop CRM"
else
    echo "Новых изменений нет — отправляю текущий коммит."
fi

# Всё держим в main: делаем текущую ветку веткой main.
git branch -M main

echo
echo "Отправляю ветку main в $URL …"
echo

if git push -u "$REMOTE" main; then
    echo
    echo "Готово. Код в ветке main: https://github.com/ArtsemDiag/nova_clode"
else
    echo
    echo "Push отклонён. Если в репозитории на GitHub уже есть свой main (напр. README),"
    echo "и вы хотите заменить его нашим кодом, выполните осторожно:"
    echo "    git push -u $REMOTE main --force"
fi

echo
echo "Окно можно закрыть."
