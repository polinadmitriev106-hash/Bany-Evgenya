"""Собирает воркфлоу n8n «Баня — заявки с сайта».

Воркфлоу простой: вебхук принимает заявку с формы, проверяет поля, отсекает роботов
и повторов и отправляет карточку в Telegram. Разбора заявки через ИИ и записи в таблицу
здесь нет — для заявок бани это лишнее.

Запуск:  python tools/make_n8n_banya_workflow.py --out "заявки-n8n/Баня — заявки с сайта.json"
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

WORKFLOW_ID = "BanyaZayavki001"  # 16 знаков, как у остальных воркфлоу этого n8n

# Кому уходят карточки. 1094249083 — id Евгения: он сам писал боту бани, поэтому Telegram
# разрешает боту отправлять ему сообщения. Заявки с личного сайта и с «Шестерёнки» сюда
# не попадают: у каждого сайта свой бот, и этот чат получает только заявки бани.
CHAT_ID = "1094249083"

# Второй получатель — чат клиента (записан 22.12.2026 по просьбе Полины, user id 268651184).
# Карточка уходит и Евгению, и сюда: если один чат отвалится, заявка всё равно дойдёт.
# Условие то же — человек должен сам написать боту бани, иначе Telegram ответит
# «chat not found» и карточка не уйдёт (воркфлоу из-за этого не падает).
CLIENT_CHAT_ID = "271300574"

# Каким ботом отправляются карточки. Подключение заведено под бота бани
# (@banyavnetrybot) — того же, что стоит в .env проекта; карточки с других сайтов
# этот бот не отправляет.
TELEGRAM_CREDENTIAL = {"id": "BanyaTgBotChar01", "name": "Бот бани (banyavnetrybot)"}

CHECK_CODE = r"""
// Проверка заявки с формы: чистим поля, отсекаем роботов и мусор.
const cut = (value, limit) => String(value ?? '').replace(/\s+/g, ' ').trim().slice(0, limit);
const esc = (value) => String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

const raw = $input.first().json;
const body = raw.body && typeof raw.body === 'object' ? raw.body : raw;

const name = cut(body.name, 80);
const phone = cut(body.phone, 25);
const comment = cut(body.comment, 1000);
const honeypot = cut(body.website, 50);           // скрытое поле: заполнил робот
const digits = phone.replace(/\D/g, '');

const isRobot = honeypot.length > 0;
const valid = !isRobot && name.length >= 2 && digits.length >= 10 && digits.length <= 15;

const when = new Date().toLocaleString('ru-RU', { timeZone: 'Asia/Yekaterinburg' });
const admin_text = [
  '🏠 <b>Заявка с сайта «Евгений. Отделка парных»</b>',
  '',
  `Имя: ${esc(name)}`,
  `Телефон: ${esc(phone)}`,
  `Про баню: ${esc(comment) || 'не указано'}`,
  '',
  `Когда: ${esc(when)}`,
  'Источник: bany-evgenya.vercel.app',
].join('\n');

return [{ json: {
  valid,
  is_robot: isRobot,
  route: isRobot ? 'silent' : (valid ? 'ok' : 'invalid'),
  admin_text,
} }];
"""

STICKY_TEXT = """## Баня — заявки с сайта

Форма на `bany-evgenya.vercel.app` отправляет имя, телефон и описание сюда,
на вебхук `POST /webhook/banya-booking`.

- **Проверка заявки** — чистит поля, отсекает роботов (скрытое поле `website`) и мусор.
- **Карточка в Telegram** — заявка уходит в чат из поля `chatId`. Там стоит `1094249083`
  (чат Евгения), а отправляет её подключение «Бот бани»: заявки этого сайта не идут
  через бота личного сайта.
- **Карточка клиенту** — та же заявка уходит вторым получателем в чат `271300574`.
  Оба узла с `onError: continueRegularOutput`: падение одного не мешает другому.
- Форме возвращается `{"ok": true}`, если карточка дошла хотя бы одному получателю,
  и `{"ok": false}`, если не дошла никому — на сайте это подписано честно:
  «Заявка не ушла, позвоните».

Адрес вебхука наружу: `https://<туннель>-5679.euw.devtunnels.ms/webhook/banya-booking`.
Порт 5679 ведёт в прокси, который пропускает только `/webhook/*`."""


def build(site_origin: str, chat_id: str, client_chat_id: str) -> list[dict]:
    nodes = [
        {
            "parameters": {
                "httpMethod": "POST",
                "path": "banya-booking",
                "responseMode": "responseNode",
                "options": {
                    "allowedOrigins": f"{site_origin},http://localhost:8020,http://127.0.0.1:8020",
                },
            },
            "id": "b1a2c3d4-0001-4a00-9000-000000000001",
            "name": "Заявка с сайта",
            "type": "n8n-nodes-base.webhook",
            "typeVersion": 2,
            "position": [-40, 300],
            "webhookId": "banya-booking",
        },
        {
            "parameters": {"mode": "runOnceForAllItems", "jsCode": CHECK_CODE},
            "id": "b1a2c3d4-0002-4a00-9000-000000000002",
            "name": "Проверка заявки",
            "type": "n8n-nodes-base.code",
            "typeVersion": 2,
            "position": [220, 300],
        },
        {
            "parameters": {
                "conditions": {
                    "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                    "conditions": [
                        {
                            "id": "b1a2c3d4-0003-4a00-9000-000000000003",
                            "leftValue": "={{ $json.valid }}",
                            "rightValue": "",
                            "operator": {"type": "boolean", "operation": "true", "singleValue": True},
                        }
                    ],
                    "combinator": "and",
                },
                "options": {},
            },
            "id": "b1a2c3d4-0004-4a00-9000-000000000004",
            "name": "Заявка валидна?",
            "type": "n8n-nodes-base.if",
            "typeVersion": 2,
            "position": [480, 300],
        },
        {
            "parameters": {
                "chatId": chat_id,
                "text": "={{ $json.admin_text }}",
                "additionalFields": {
                    "appendAttribution": False,
                    "disable_web_page_preview": True,
                    "parse_mode": "HTML",
                },
            },
            "id": "b1a2c3d4-0005-4a00-9000-000000000005",
            "name": "Карточка в Telegram",
            "type": "n8n-nodes-base.telegram",
            "typeVersion": 1.2,
            "position": [760, 200],
            "credentials": {"telegramApi": TELEGRAM_CREDENTIAL},
            # если Telegram не принял сообщение (например, чат не найден), воркфлоу
            # не падает целиком: форма получит ok:false и предложит позвонить
            "onError": "continueRegularOutput",
        },
        {
            # второй получатель: та же карточка уходит в чат клиента. Ошибка здесь
            # тоже не роняет воркфлоу — заявка уже ушла Евгению.
            # Текст берётся из «Проверка заявки», а не из $json: после первого узла
            # Telegram в $json лежит ответ sendMessage, и $json.admin_text пустой —
            # Telegram ответит «message text is empty» (проверено на тесте 22.12.2026).
            "parameters": {
                "chatId": client_chat_id,
                "text": "={{ $('Проверка заявки').first().json.admin_text }}",
                "additionalFields": {
                    "appendAttribution": False,
                    "disable_web_page_preview": True,
                    "parse_mode": "HTML",
                },
            },
            "id": "b1a2c3d4-0012-4a00-9000-0000000012",
            "name": "Карточка клиенту",
            "type": "n8n-nodes-base.telegram",
            "typeVersion": 1.2,
            "position": [1020, 200],
            "credentials": {"telegramApi": TELEGRAM_CREDENTIAL},
            "onError": "continueRegularOutput",
        },
        {
            "parameters": {
                "respondWith": "json",
                # ok:false только если карточку не принял никто из двоих: дошла одному —
                # заявка не потеряна, и форма не гонит человека звонить зря
                "responseBody": (
                    "={{ ($('Карточка в Telegram').first().json.error "
                    "&& $('Карточка клиенту').first().json.error) "
                    "? { ok: false, error: 'Заявка не ушла: карточка не передана в Telegram.' } "
                    ": { ok: true, message: 'Заявка принята. Перезвоним в рабочее время.' } }}"
                ),
                "options": {},
            },
            "id": "b1a2c3d4-0006-4a00-9000-000000000006",
            "name": "Ответ: заявка принята",
            "type": "n8n-nodes-base.respondToWebhook",
            "typeVersion": 1.1,
            "position": [1280, 100],
        },
        {
            "parameters": {
                "conditions": {
                    "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                    "conditions": [
                        {
                            "id": "b1a2c3d4-0007-4a00-9000-000000000007",
                            "leftValue": "={{ $json.route }}",
                            "rightValue": "silent",
                            "operator": {"type": "string", "operation": "equals"},
                        }
                    ],
                    "combinator": "and",
                },
                "options": {},
            },
            "id": "b1a2c3d4-0008-4a00-9000-000000000008",
            "name": "Это робот?",
            "type": "n8n-nodes-base.if",
            "typeVersion": 2,
            "position": [760, 400],
        },
        {
            "parameters": {
                "respondWith": "json",
                "responseBody": '={{ { ok: true, message: "Заявка принята." } }}',
                "options": {},
            },
            "id": "b1a2c3d4-0009-4a00-9000-000000000009",
            "name": "Ответ: принято молча",
            "type": "n8n-nodes-base.respondToWebhook",
            "typeVersion": 1.1,
            "position": [1060, 420],
        },
        {
            "parameters": {
                "respondWith": "json",
                "responseBody": (
                    '={{ { ok: false, error: "Проверьте имя и телефон: заявка не принята." } }}'
                ),
                "options": {},
            },
            "id": "b1a2c3d4-0010-4a00-9000-0000000010",
            "name": "Ответ: заявка не принята",
            "type": "n8n-nodes-base.respondToWebhook",
            "typeVersion": 1.1,
            "position": [1060, 560],
        },
        {
            "parameters": {
                "content": STICKY_TEXT,
                "height": 460,
                "width": 460,
                "color": 4,
            },
            "id": "b1a2c3d4-0011-4a00-9000-0000000011",
            "name": "Как это работает",
            "type": "n8n-nodes-base.stickyNote",
            "typeVersion": 1,
            "position": [-60, 60],
        },
    ]

    def main(target: str, index: int = 0) -> list[list[dict]]:
        return [[{"node": target, "type": "main", "index": index}]]

    connections = {
        "Заявка с сайта": {"main": main("Проверка заявки")},
        "Проверка заявки": {"main": main("Заявка валидна?")},
        "Заявка валидна?": {"main": [main("Карточка в Telegram")[0], main("Это робот?")[0]]},
        "Карточка в Telegram": {"main": main("Карточка клиенту")},
        "Карточка клиенту": {"main": main("Ответ: заявка принята")},
        "Это робот?": {"main": [main("Ответ: принято молча")[0], main("Ответ: заявка не принята")[0]]},
    }

    return [
        {
            "id": WORKFLOW_ID,
            "name": "Баня — заявки с сайта",
            "active": False,
            "nodes": nodes,
            "connections": connections,
            "settings": {"executionOrder": "v1"},
            "staticData": None,
        }
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Собрать воркфлоу n8n для заявок бани")
    parser.add_argument("--out", required=True, help="куда записать JSON")
    parser.add_argument("--site", default="https://bany-evgenya.vercel.app", help="адрес сайта")
    parser.add_argument("--chat-id", default=CHAT_ID, help="чат для карточек")
    parser.add_argument("--client-chat-id", default=CLIENT_CHAT_ID, help="второй чат для карточек")
    args = parser.parse_args()

    data = build(args.site, args.chat_id, args.client_chat_id)
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"Готово: {target} (узлов: {len(data[0]['nodes'])}, "
        f"чаты: {args.chat_id}, {args.client_chat_id})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
