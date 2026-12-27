# Перенос бота «Евгений. Отделка парных» на VPS (Ubuntu 24.04)

Пошаговая инструкция: от чистого сервера до работающего бота, который живёт без вашего компьютера.
Реальные токены и пароли в этот файл не попадают — в `.env.example` везде заглушки.

Вводные для этого бота (заполните перед началом):

| Что | Значение |
|---|---|
| Сервер | `__IP_СЕРВЕРА__`, пользователь `__USER__`, вход по SSH-ключу |
| Код | свой приватный репозиторий `github.com/polinadmitriev106-hash/Bany-Evgenya` (git clone), либо `scp` |
| Данные | SQLite `data/app.db` + папка `data/media` (фото и ролики) |
| Внешние порты | бот работает на **long polling** — входящий порт ему не нужен. Наружу нужны 80 и 443 для сайта, который отдаёт тот же контейнер; nginx стоит на хосте и ходит на `127.0.0.1:8000` |
| Куда кладём | проект `/opt/banya/app`, копии базы `/opt/banya/backups` |

> **Регион сервера.** Бот собирает телефоны клиентов с сайта. По 152-ФЗ персональные данные
> россиян нужно хранить в России — берите российского хостера (Timeweb, Selectel, Yandex Cloud).
> Зарубежный VPS годится только для тестовых данных.

---

## 1. Что уже поправлено в проекте

**`docker-compose.yml`** (одинаковый в этой папке и в `photo-to-video-bot`):

- `restart: unless-stopped` — было, оставили: контейнер поднимется после перезагрузки сервера и после сбоя;
- `logging` — добавлена ротация `json-file`, `max-size: 10m`, `max-file: 3`. Без неё логи растут
  бесконечно и однажды забивают диск;
- `stop_grace_period: 30s` — при остановке контейнеру дают договорить с Telegram, а не убивают сразу;
- данные переехали с именованного тома на папки хоста: `./data:/app/data` (база и ролики)
  и `${BACKUPS_HOST_DIR}:/backups` (копии базы);
- порт по-прежнему только `127.0.0.1:8000` — наружу ничего лишнего не торчит;
- у сервиса `db` (профиль postgres, по умолчанию выключен) пароль берётся из `POSTGRES_PASSWORD`.

**Почему том заменён на папку хоста.** В старом варианте резервные копии писались внутрь контейнера
(`BACKUP_DIR=~/BanyaBackups` → `/home/appuser/BanyaBackups`) и **исчезали при каждой пересборке**.
Теперь копии лежат на диске сервера, а база переносится обычным `rsync`/`scp`.

**Проверено и менять не нужно:** `Dockerfile` ставит `ffmpeg` и шрифт с кириллицей, работает
не от root (`useradd appuser`), имеет `HEALTHCHECK`; `.dockerignore` исключает `.env` и `data`,
`.gitignore` исключает `.env` (в репозитории лежит только `.env.example`), папка `data/` не коммитится.

---

## 2. Настройка чистого сервера

Подключаемся (на Windows подойдёт PowerShell или Git Bash):

```bash
ssh __USER__@__IP_СЕРВЕРА__
```

### 2.1 Docker из официального репозитория (не через get.docker.com)

```bash
sudo apt update && sudo apt install -y ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

Добавляем себя в группу docker и включаем Docker в автозапуск:

```bash
sudo usermod -aG docker $USER
sudo systemctl enable --now docker
```

Выходим и заходим снова (группа применяется только в новой сессии), потом проверяем:

```bash
exit
```

```bash
ssh __USER__@__IP_СЕРВЕРА__
docker run --rm hello-world
docker compose version
```

### 2.2 Фаервейр

```bash
sudo apt install -y ufw
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
sudo ufw status verbose
```

Порт 8000 открывать не нужно: он привязан к `127.0.0.1` и виден только с самого сервера.

### 2.3 Полезное для маленького VPS

Swap — чтобы сборка образа и ffmpeg не убивали контейнер по нехватке памяти (нужен, если RAM ≤ 2 ГБ):

```bash
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
free -h
```

Автоматические обновления безопасности и защита SSH от перебора:

```bash
sudo apt install -y unattended-upgrades fail2ban
sudo dpkg-reconfigure -plow unattended-upgrades
sudo systemctl enable --now fail2ban
```

---

## 3. Перенос кода на сервер

### Вариант А (основной) — через приватный репозиторий

Сначала убедитесь, что репозиторий **приватный**: в нём телефон клиента и фотографии объектов.

На сервере создаём ключ только для этого репозитория:

```bash
ssh-keygen -t ed25519 -C "vps-banya" -f ~/.ssh/banya_deploy -N ""
cat ~/.ssh/banya_deploy.pub
```

Публичную строку добавляем в GitHub: репозиторий → **Settings → Deploy keys → Add deploy key**,
 имя `vps-banya`, права — только чтение (галочку «Allow write access» не ставим).

Настраиваем доступ и клонируем проект:

```bash
mkdir -p ~/.ssh && chmod 700 ~/.ssh
cat >> ~/.ssh/config <<'EOF'
Host github-banya
  HostName github.com
  User git
  IdentityFile ~/.ssh/banya_deploy
  IdentitiesOnly yes
EOF
sudo mkdir -p /opt/banya
sudo chown -R $USER:$USER /opt/banya
git clone git@github-banya:polinadmitriev106-hash/Bany-Evgenya.git /opt/banya/app
```

### Вариант Б — копированием с компьютера

В PowerShell на своём компьютере (каталог `.venv`, `.git` и `data` копировать не нужно):

```powershell
scp -r "C:\Users\polin\Desktop\бани\выгрузка-на-github" __USER__@__IP_СЕРВЕРА__:/opt/banya/app
```

---

## 4. Данные и `.env` на сервере

### 4.1 Папки и права

В контейнере приложение работает не от root, а от `appuser` с UID 1000. Папки, которые ему
подключены, должны принадлежать тому же UID — иначе бот не сможет записать базу и копии.

```bash
cd /opt/banya/app
mkdir -p data /opt/banya/backups
sudo chown -R 1000:1000 data /opt/banya/backups
```

### 4.2 Секреты

`cp .env.example .env` и заполняем. Токен бота, админский пароль и `SECRET_KEY` — обязательно;
остальное можно оставить по умолчанию.

```bash
cd /opt/banya/app
cp .env.example .env
nano .env
chmod 600 .env
```

Что поменять относительно шаблона:

| Переменная | Значение на сервере | Зачем |
|---|---|---|
| `BOT_TOKEN` | токен от @BotFather | без него бот молчит |
| `BOT_PROXY` | пусто | если VPS в России или за рубежом с прямым доступом; прокси нужен только когда Telegram закрыт |
| `ADMIN_TG_IDS` / `LEADS_TG_IDS` | ваш Telegram id | кому приходят заявки |
| `BASE_URL` | `https://ваш-домен` | ссылки в кабинет и кнопки |
| `SECRET_KEY` | случайная строка, см. ниже | подпись cookie, на https обязательна |
| `ADMIN_TOKEN` | длинный пароль | вход в `/admin`; пусто = админка выключена |
| `ADMIN_TOTP_SECRET` | по желанию | второй фактор: `python tools/make_admin_totp.py --write` уже внутри контейнера |
| `BACKUP_DIR` | `/backups` | копии на диск сервера, а не внутрь контейнера |
| `BACKUPS_HOST_DIR` | `/opt/banya/backups` | какую папку хоста подключать как `/backups` |
| `TRUST_PROXY` | `true` | за nginx иначе все посетители считаются одним адресом и лимит заявок общий |
| `DEMO_MODE` | `false` | демо-страница не для клиентов |
| `BACKUP_PASSWORD` | по желанию | шифрование копий; пароль храните отдельно от сервера |
| `WEB_HOST` / `WEB_PORT` | `0.0.0.0` / `8000` | уже заданы в compose |

Случайный `SECRET_KEY`:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Готовый локальный `.env` можно просто перенести (тогда ничего не переписываем руками):

```powershell
scp "C:\Users\polin\Desktop\бани\photo-to-video-bot\.env" __USER__@__IP_СЕРВЕРА__:/opt/banya/app/.env
```

### 4.3 Текущая база и медиа

Если переносите историю заявок и клиентов, а не начинаете с чистого листа:

1. **Остановите бота на своём компьютере** — иначе Telegram будет отдавать сообщения то одному,
   то другому экземпляру:

```powershell
cd "C:\Users\polin\Desktop\бани\photo-to-video-bot"; docker compose down
```

2. Убедитесь, что SQLite дописан на диск. Если локально база жила в именованном томе
   (можно посмотреть командой `docker volume ls`), выгружаем её в папку:

```powershell
docker volume ls
docker run --rm -v photo-to-video-bot_appdata:/from -v "C:\Users\polin\Desktop\бани\перенос-данных":/to alpine sh -c "cp -av /from/. /to/"
```

3. Отправляем базу и медиа на сервер. Файлы `app.db-wal` и `app.db-shm` копируем вместе с базой,
   если они есть, — в них ещё не дописанные данные:

```powershell
scp "C:\Users\polin\Desktop\бани\перенос-данных\app.db" __USER__@__IP_СЕРВЕРА__:/opt/banya/app/data/
```

```powershell
scp -r "C:\Users\polin\Desktop\бани\перенос-данных\media" __USER__@__IP_СЕРВЕРА__:/opt/banya/app/data/
```

4. На сервере выставляем владельца ещё раз (scp приносит файлы от вашего пользователя):

```bash
sudo chown -R 1000:1000 /opt/banya/app/data
ls -la /opt/banya/app/data
```

---

## 5. Запуск

```bash
cd /opt/banya/app
docker compose up -d --build
```

Первая сборка занимает несколько минут: скачиваются образ Python, `ffmpeg` и зависимости.

Старый том `appdata` после перехода на папки больше не используется — можно удалить позже,
когда убедитесь, что данные на месте:

```bash
docker volume rm photo-to-video-bot_appdata
```

И никогда не выполняйте `docker compose down -v`: ключ `-v` удаляет тома с данными.

---

## 6. Сайт наружу: nginx и HTTPS

Бот работает на long polling, поэтому сертификат нужен только для сайта, который отдаёт тот же
контейнер на `127.0.0.1:8000`.

Сначала A-запись домена у регистратора должна указывать на `__IP_СЕРВЕРА__`. Проверить:

```bash
dig +short ваш-домен.ru
```

Установка и настройка:

```bash
sudo apt install -y nginx certbot python3-certbot-nginx
sudo nano /etc/nginx/sites-available/banya
```

Содержимое файла (замените домен на свой):

```nginx
server {
    listen 80;
    server_name ваш-домен.ru;

    client_max_body_size 20m;   # MAX_PHOTO_MB=15, с запасом

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 300s;   # RENDER_TIMEOUT_SEC=300 — сборка ролика не должна обрываться
        proxy_send_timeout 300s;
    }
}
```

Включаем и получаем сертификат:

```bash
sudo ln -s /etc/nginx/sites-available/banya /etc/nginx/sites-enabled/banya
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl reload nginx
sudo certbot --nginx -d ваш-домен.ru --redirect
```

Certbot сам продлевает сертификат. Проверить, что таймер включён:

```bash
systemctl list-timers | grep certbot
```

---

## 7. Проверка

```bash
cd /opt/banya/app
docker compose ps
docker compose logs --tail=100 app
```

Контейнер должен быть `Up ... (healthy)`. Живые логи:

```bash
docker compose logs -f app
```

Сайт отвечает внутри сервера:

```bash
curl -sS -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/healthz
```

и снаружи, по домену:

```bash
curl -sSI https://ваш-домен.ru/healthz | head -1
```

Автозапуск после перезагрузки сервера — просто проверить:

```bash
sudo reboot
```

```bash
ssh __USER__@__IP_СЕРВЕРА__ 'docker compose -f /opt/banya/app/docker-compose.yml ps'
```

Наконец, напишите боту в Telegram и отправьте тестовую заявку с сайта: она должна прийти
в Telegram, а в `/backups` появиться свежая копия базы.

```bash
ls -la /opt/banya/backups
```

---

## 8. Обновление бота (памятка)

Обычное обновление с GitHub — две команды:

```bash
cd /opt/banya/app && git pull && docker compose up -d --build
```

Проверить результат и подчистить старые образы:

```bash
cd /opt/banya/app && docker compose ps && docker image prune -f
```

Если меняли `.env` — перезапуск обязателен, контейнер читает файл только при старте:

```bash
cd /opt/banya/app && docker compose up -d
```

Откатиться на прошлую версию:

```bash
cd /opt/banya/app && git log --oneline -10 && git checkout <коммит> && docker compose up -d --build
```

Правила, чтобы не потерять данные:

- не запускайте `docker compose down -v`;
- бот не должен работать одновременно на компьютере и на сервере — Telegram отдаёт сообщения
  только одному экземпляру;
- раз в неделю копируйте `/opt/banya/backups` к себе (`scp -r __USER__@__IP_СЕРВЕРА__:/opt/banya/backups .`):
  копии на том же диске не спасают, если диск умрёт;
- если включите `BACKUP_PASSWORD`, пароль держите вне сервера — без него копии не восстановить.

---

## 9. Если что-то не работает

| Симптом | Что смотреть |
|---|---|
| Бот не отвечает в Telegram | `docker compose logs -f app`; запущен ли второй экземпляр бота; нужен ли `BOT_PROXY` |
| Сайт открывается по IP, но не по домену | A-запись, `sudo nginx -t`, `sudo certbot --nginx -d домен` |
| 502 Bad Gateway | `docker compose ps` — контейнер упал; смотрите `docker compose logs --tail=200 app` |
| Заявка не приходит в Telegram | `ADMIN_TG_IDS` / `LEADS_TG_IDS`, доставку карточки мастеру смотрите в логах |
| Ролик не собирается | есть ли `ffmpeg` (он в образе), размер фото против `MAX_PHOTO_MB`, `RENDER_TIMEOUT_SEC` |
| Копии не появляются | `BACKUP_DIR=/backups` и `BACKUPS_HOST_DIR` в `.env`, права на `/opt/banya/backups` (UID 1000) |
| Ошибка прав на `data` | `sudo chown -R 1000:1000 /opt/banya/app/data` |
| На сервере кончилось место | `docker system df`, `docker image prune -f`, `df -h` |

---

## 10. Чек-лист перед тем, как считать перенос законченным

- [ ] `docker compose ps` — `Up (healthy)` и `restart: unless-stopped` в конфиге;
- [ ] бот отвечает в Telegram, а локальный экземпляр **остановлен**;
- [ ] сайт открывается по `https://` и заявка с него приходит в Telegram;
- [ ] в `/opt/banya/backups` лежат свежие копии, папка принадлежит UID 1000;
- [ ] `sudo ufw status` — открыты только 22, 80, 443;
- [ ] `docker compose logs` ограничены 10 МБ × 3 файла;
- [ ] `.env` на сервере с правами `600` и **не** попал в git (`git status` чист);
- [ ] сервер перезагружен — бот поднялся сам;
- [ ] копия `/opt/banya/backups` сохранена вне сервера.
