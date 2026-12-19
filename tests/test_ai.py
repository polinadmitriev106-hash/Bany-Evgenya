from app.ai import assistant, editor
from app.llm.mock import MockLLM


class FakeLLM:
    def __init__(self, answer=None, error=None):
        self.answer, self.error = answer, error

    async def complete(self, system, user, max_tokens=600):
        if self.error:
            raise self.error
        return self.answer


async def test_valid_json():
    llm = FakeLLM('{"title": "Парилка мечты", "post": "Сделали баню.", "hashtags": ["баня", "#парилка"]}')
    cap = await editor.generate_caption(llm, "парилка")
    assert cap.title == "Парилка мечты" and cap.hashtags == ["#баня", "#парилка"]


async def test_json_in_code_block():
    llm = FakeLLM('Вот:\n```json\n{"title": "Т", "post": "П", "hashtags": "#a #b"}\n```')
    cap = await editor.generate_caption(llm, "x")
    assert cap.title == "Т" and cap.hashtags == ["#a", "#b"]


async def test_broken_and_error_give_fallback():
    for llm in (FakeLLM("не json вовсе"), FakeLLM(error=RuntimeError("down"))):
        cap = await editor.generate_caption(llm, "липовая парилка")
        assert cap.title == "Липовая парилка" and cap.hashtags


def test_title_cut_and_hashtags_normalized():
    cap = editor.parse_caption('{"title": "' + "о" * 60 + '", "post": "p", "hashtags": ["#Баня", "баня", '
                               '"отделка бань", "", "#парилка!"]}')
    assert len(cap.title) <= 40
    assert cap.hashtags == ["#Баня", "#отделкабань", "#парилка"]


async def test_mock_editor_works():
    cap = await editor.generate_caption(MockLLM(), "парилка из липы, полок 3 яруса")
    assert cap.title and cap.post and cap.hashtags[0].startswith("#")


async def test_assistant_mock_faq_and_limit():
    assert "9:16" in await assistant.answer(MockLLM(), "Какой формат для рилс?")
    long = await assistant.answer(FakeLLM("а" * 1000), "вопрос")
    assert len(long) <= assistant.MAX_ANSWER
    # без ИИ отвечает FAQ, и в ответе про стоимость есть ссылка на прайс
    fallback = await assistant.answer(FakeLLM(error=TimeoutError()), "сколько стоит?")
    assert "прайс" in fallback
    limiter = assistant.RateLimiter(limit=2, period=600)
    assert limiter.allow(1) and limiter.allow(1) and not limiter.allow(1) and limiter.allow(2)


async def test_assistant_keeps_answer_with_price_from_the_list():
    """Цена с номером позиции из прайса — ответ модели уходит клиенту как есть."""
    llm = FakeLLM("Монтаж стеновой доски со скрытым крепежом — 1 680 ₽/м² (прайс, поз. 19)")
    assert "поз. 19" in await assistant.answer(llm, "сколько стоит обшить стены вагонкой")


async def test_assistant_replaces_answer_with_invented_price():
    """Модель назвала цену не из прайса — клиент получает ответ по FAQ, а не выдуманную цифру."""
    llm = FakeLLM("Обшивка стен вагонкой стоит 1 200 ₽ за м² — сейчас это выгодно.")
    reply = await assistant.answer(llm, "сколько стоит обшить стены вагонкой")
    assert "1 200" not in reply
    assert "прайс" in reply  # ответ собран из прайса, с номерами позиций


async def test_assistant_replaces_price_without_position():
    """Промпт требует номер позиции: цена без него — тоже отбой, даже если число верное."""
    llm = FakeLLM("Обшивка стен вагонкой стоит 1 680 ₽ за м².")
    reply = await assistant.answer(llm, "сколько стоит обшить стены вагонкой")
    assert "1 680 ₽ за м²" not in reply
