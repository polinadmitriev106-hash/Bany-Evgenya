"""Ограничение частоты запросов: защита формы заявок и демо-страницы от спама и лишней нагрузки.

Счётчики живут в памяти процесса и обнуляются при перезапуске. Пока сайт работает одним
процессом, этого достаточно. Если однажды появится несколько процессов (или несколько машин
за балансировщиком), у каждого будет свой счёт и общий лимит окажется в разы слабее —
тогда счётчики придётся вынести в общее хранилище вроде Redis.
"""

import time
from collections import deque


class RateLimiter:
    """Скользящее окно: не больше limit запросов за window_sec секунд с одного ключа."""

    def __init__(self, limit: int, window_sec: float):
        self.limit = max(1, limit)
        self.window_sec = max(1.0, window_sec)
        self._hits: dict[str, deque[float]] = {}
        self._next_cleanup = 0.0

    def allow(self, key: str, now: float | None = None) -> bool:
        """Пускаем, если с этого ключа за последнее окно было меньше limit запросов.

        now передаётся только в тестах: в бою время берём у time.monotonic (оно не прыгает
        от перевода часов и не идёт назад).
        """
        moment = time.monotonic() if now is None else now
        self._cleanup(moment)
        border = moment - self.window_sec
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= border:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(moment)
        return True

    def _cleanup(self, moment: float) -> None:
        """Раз в окно выбрасываем ключи, которые давно молчат: иначе словарь растёт без предела."""
        if moment < self._next_cleanup:
            return
        self._next_cleanup = moment + self.window_sec
        border = moment - self.window_sec
        for key in [key for key, hits in self._hits.items() if not hits or hits[-1] <= border]:
            del self._hits[key]
