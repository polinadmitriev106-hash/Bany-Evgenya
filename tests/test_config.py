"""Адрес сайта: клиенту в Telegram можно давать только настоящий, а не localhost.

Пока сайт не опубликован, бот вместо ссылки зовёт в заявку (калькулятор) или говорит,
что кабинета нет. Иначе клиент получал бы адрес вида http://localhost:8000/calculator.
"""

import pytest

from app.config import Settings, is_public_host


@pytest.mark.parametrize("host,expected", [
    ("localhost", False),
    ("127.0.0.1", False),
    ("0.0.0.0", False),
    ("::1", False),
    ("", False),
    ("192.168.1.5", False),      # сетевой адрес: у клиента его нет
    ("10.0.0.7", False),
    ("172.16.0.3", False),
    ("testserver", False),       # имя машины в локальной сети
    ("banya-master.ru", True),
    ("www.banya-master.ru", True),
    ("8.8.8.8", True),
])
def test_is_public_host(host, expected):
    assert is_public_host(host) is expected


def test_site_is_public_from_settings():
    assert Settings(_env_file=None, BASE_URL="http://localhost:8000").site_is_public is False
    assert Settings(_env_file=None, SITE_URL="https://banya-master.ru").site_is_public is True
    assert Settings(_env_file=None, SITE_URL="http://192.168.1.5:8000").site_is_public is False
    # при этом сам адрес сайта не меняется: он нужен для canonical и og:url
    local = Settings(_env_file=None, BASE_URL="http://localhost:8000")
    assert local.site_url == "http://localhost:8000"
