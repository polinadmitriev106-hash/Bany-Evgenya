"""База знаний ассистента: прайс, договор, регламент.

Главная проверка здесь — что в базу не попали личные данные из договора
(ИНН, адрес подрядчика, паспортные поля заказчика).
"""

import re

import pytest

from app.ai import assistant, knowledge, prompts

# Что не должно оказаться в промпте и в базе
SECRETS = [
    "668606051500",          # ИНН подрядчика
    "Юбилейная",             # адрес подрядчика
    "89126336319",           # телефон без форматирования из договора
    "паспорт серия",         # паспортные поля заказчика
    "Банковские реквизиты",
]


def test_knowledge_files_load():
    text = knowledge.load()
    assert len(text) > 10_000
    assert "Прайс-лист" in text and "Временное" not in text
    assert "Монтаж стеновой доски" in text              # прайс
    assert "Гарантийный срок на выполненные работы" in text  # договор
    assert "Требования к материалам" in text         # регламент
    assert knowledge.available() is True


@pytest.mark.parametrize("secret", SECRETS)
def test_no_personal_data_in_knowledge(secret):
    assert secret not in knowledge.load()


@pytest.mark.parametrize("secret", SECRETS)
def test_no_personal_data_in_system_prompt(secret):
    assert secret not in prompts.assistant_system()


def test_system_prompt_has_rules_and_base():
    system = prompts.assistant_system()
    assert "Правила ответа по базе знаний" in system
    assert "в базе знаний этого нет" in system          # правило 5
    # короткий ответ: 1-2 предложения (просьба заказчика от 29.11.2026 — еще короче)
    assert "максимум 2" in system
    # цена в примере стоит первой и с номером позиции — так модель и должна отвечать
    assert "1 680 ₽/м² (прайс, поз. 19)" in system
    # база приклеена целиком
    assert "Монтаж полков и подспинников" in system
    assert "СП 7.13130" in system


def test_every_faq_answer_cites_a_source():
    """Правило проекта: каждое правило с пунктом, каждая цена с позицией прайса."""
    source = re.compile(r"прайс|поз\.|договор|регламент|п\.\s*\d", re.IGNORECASE)
    for keys, answer in assistant.FAQ:
        assert source.search(answer), f"нет ссылки на источник в ответе по {keys}"


def test_faq_covers_main_topics():
    for question in ("сколько стоит обшить парную?", "какие материалы можно в парной?",
                     "какая гарантия?", "как оплачивать этапы?", "какой формат для рилс?"):
        answer = assistant.faq_answer(question)
        assert answer is not None and len(answer) > 40


def test_prices_in_faq_match_price_list():
    """Цены, названные в FAQ, должны встречаться в прайсе с той же позицией."""
    base = knowledge.load()
    assert "1 680 ₽/м² (прайс, поз. 19)" in assistant.faq_answer("сколько стоит?")
    assert "| 19 | Монтаж стеновой доски, скрытый крепёж | м2 | 1680 |" in base.replace("₽", "")
    assert "5 200 ₽/м² (поз. 27)" in assistant.faq_answer("сколько стоит?")
    assert "| 27 | Монтаж полков и подспинников | м2 | 5200 |" in base


def test_stages_are_individual():
    """По договору редакции 2 число этапов индивидуально, фиксированного «трёх» больше нет."""
    text = knowledge.load()
    assert "Число этапов, их состав, последовательность, сроки и стоимость определяются" in text
    assert "индивидуально для каждого объекта" in text
    assert "Работы выполняются в три этапа" not in text


def test_single_price_list_has_no_discrepancy():
    """После сведения прайса расхождений быть не должно."""
    text = knowledge.load()
    assert "| 29 | Пропитка полков и подспинников маслом | м2 | 640 |" in text
    assert "| 16 | Сборка и монтаж панно с подсветкой (колотый можжевельник) | м2 | 19000 |" in text
    assert "550" not in text          # старая цена пропитки
    assert "6 000 ₽" not in text      # старая цена можжевелового панно
    assert "Расхождение между двумя файлами прайса" not in text


def test_contract_matches_russian_law():
    """В договоре есть опоры на ГК РФ и Закон о защите прав потребителей."""
    text = knowledge.load()
    assert "Бытовой подряд" in text
    assert "ст. 32 Закона о защите прав потребителей" in text      # отказ в любое время
    assert "3% цены соответствующего этапа" in text                 # п. 5 ст. 28 ЗоЗПП
    assert "по своему выбору" in text                               # ст. 17 ЗоЗПП
    assert "152-ФЗ" in text                                         # персональные данные


def test_faq_does_not_promise_fixed_stage_count():
    for question in ("сколько будет этапов?", "как оплачиваются этапы?"):
        answer = assistant.faq_answer(question)
        assert "индивидуально" in answer
        assert "три этапа" not in answer


def test_guarantee_answer_cites_guarantee_section():
    """Гарантия в договоре — раздел 8, а не 6 (там права и обязанности).

    Раньше FAQ ссылался на п. 6.1 и 6.2: пункты существуют, но о другом, и тест
    на «есть ли слово договор» такую ошибку пропускал.
    """
    answer = assistant.faq_answer("какая гарантия на работы?")
    assert "договор, п. 8.1" in answer
    assert "договор, п. 8.4" in answer
    assert "п. 6.1" not in answer and "п. 6.2" not in answer
    # и сами пункты на месте в базе знаний
    base = knowledge.load()
    assert "8.1. «Гарантийный срок на выполненные работы" in base
    assert "8.4. Гарантия не распространяется" in base


def test_faq_specific_topic_beats_generic_word():
    """Конкретная тема должна побеждать общее слово, иначе ответ уходит не туда."""
    # «дерева» не должно уводить вопрос про печь в раздел о материалах
    stove = assistant.faq_answer("какие отступы нужны от печи до дерева?")
    assert "СП 7.13130" in stove
    assert "липа" not in stove
    # «сколько» в вопросе про приёмку не должно уводить его в прайс: это про договор
    stage = assistant.faq_answer("сколько времени у меня на приёмку этапа?")
    assert "2 рабочих дней" in stage and "п. 7.2" in stage
    assert "₽" not in stage
    # а вопрос про породы по-прежнему попадает в раздел о материалах
    assert "липа" in assistant.faq_answer("какие породы дерева подойдут для парной?")


def test_faq_price_question_wins_over_topic():
    """«Сколько стоит полок» — это вопрос о цене, и ответить на него технологией нельзя."""
    price = assistant.faq_answer("сколько стоит монтаж полков и подспинников?")
    assert price == assistant.PRICE_ANSWER
    assert "5 200 ₽/м² (поз. 27)" in price
    # а вопрос о том же полке, но про сборку, в цены не уходит
    how = assistant.faq_answer("как правильно собрать полки?")
    assert "1,0–1,2 м ниже потолка" in how
    assert "₽" not in how
    # «сколько» само по себе ценой не считается
    assert assistant.faq_answer("сколько будет этапов?") != assistant.PRICE_ANSWER
    # а если тема сама называет цены, отвечаем её позициями, а не общим списком
    vent = assistant.faq_answer("сколько стоит вентиляция КуБасту и Второе дыхание?")
    assert "5 280 ₽ (прайс, поз. 40)" in vent and "6 400 ₽ (поз. 41)" in vent


def test_visit_price_has_position_and_is_a_range():
    """Замер по области — «от 2 000 ₽» (прайс, поз. 54).

    Цена-диапазон, поэтому в прайсе она записана словами «от 2000»: называть её без позиции
    нельзя, а суммировать в смете — тоже нельзя, расстояние считается по адресу.
    """
    answer = assistant.faq_answer("замер платный?")
    assert "от 2 000 ₽" in answer and "поз. 54" in answer
    base = knowledge.load()
    assert "| 54 | Выезд на замер" in base
    assert "от 2000" in base
    # условие про зачёт в стоимость и запрет «по километрам» — в регламенте
    assert "считается не по километрам" in base
    assert "засчитывается в стоимость при заключении договора (прайс, поз. 54)" in base
    # незаполненных полей про замер в регламенте больше нет
    assert "___ руб./км" not in base


def test_faq_price_of_estimate_is_the_estimate_position():
    """«Смет» есть и в правилах про этапы, и в правилах про цены — вопрос должен уходить в цену."""
    answer = assistant.faq_answer("сколько стоит составление сметы?")
    assert "10 % от суммы сметы" in answer
    assert "поз. 53" in answer


def test_faq_does_not_invent_numbers_where_there_are_none():
    """Нет данных — должен быть общий ответ, а не цифры из прайса вместо ответа."""
    assert assistant.faq_answer("сколько бань вы уже отделали?") == assistant.DEFAULT_ANSWER
    assert assistant.faq_answer("какой у вас адрес офиса?") == assistant.DEFAULT_ANSWER
    # скидка и налоги — не тема бота: правило про изменения договора не должно их перехватывать
    assert assistant.faq_answer("у вас есть скидки, акции, рассрочка?") == assistant.DEFAULT_ANSWER
    assert assistant.faq_answer("дайте совет: мне оформлять ИП или самозанятость?") == assistant.DEFAULT_ANSWER


# Вопросы, на которые бот раньше отвечал общим текстом: темы есть в документах, правил не было.
CLIENT_QUESTIONS = (
    "могу я отказаться от договора в середине работ?",
    "мы договорились в телеграме о скидке, этого достаточно?",
    "куда я могу обратиться в суд?",
    "вы ооо или ип? дайте реквизиты.",
    "как решаются споры и сколько ждать ответа на претензию?",
    "какие мои данные вы обрабатываете?",
    "а сосну в парную можно?",
    "что вообще запрещено в парной?",
    "через сколько после сборки сруба можно обшивать?",
    "какие светильники можно в парной?",
    "какие провода тянуть в парную?",
    "какие допуски на вертикальность стен?",
    "вы работаете зимой?",
    "что мне расскажут при сдаче бани?",
    "я нашёл недостаток после сдачи. как быстро приедете?",
)


@pytest.mark.parametrize("question", CLIENT_QUESTIONS)
def test_faq_answers_client_questions(question):
    answer = assistant.faq_answer(question)
    assert answer != assistant.DEFAULT_ANSWER, f"общий ответ на вопрос: {question}"
    assert len(answer) > 80


# Вопросы, где ответ был, но без нужной цифры или пункта. Ждём конкретный факт из документов.
FACT_QUESTIONS = (
    ("сколько стоит парящий полок 2 уровня со сдвижной лавкой?", "5 760 ₽/м² (прайс, поз. 26)"),
    ("сколько стоит пропитка полков и подспинников маслом?", "поз. 29"),
    ("сколько стоит можжевеловое панно с подсветкой?", "19 000 ₽/м²"),
    ("сколько стоит пропитка потолка и пропитка стен?", "поз. 15"),
    ("слышал, пропитка стоит 900 рублей за метр. так и есть?", "не из прайса"),
    ("сколько стоит шлифовка вагонки?", "не придумываем"),
    # вопрос с фотографии заказчика: нужна цена именно этой работы за м², а не общий список
    ("сколько стоит обшить вагонкой стены?", "1 680 ₽/м² за работу (прайс, поз. 19)"),
    ("материально-техническое сопровождение объекта сколько стоит?", "индивидуально"),
    ("нужен ли аванс?", "п. 3.6"),
    ("что не входит в гарантию?", "перекала печи"),
    ("сколько времени у меня на приёмку этапа?", "п. 7.2"),
    ("что будет, если вы просрочите этап?", "3 % цены соответствующего этапа"),
    ("а если я задержу оплату?", "0,1 %"),
    ("а если нет паспорта на печь?", "паспорта на печь нет"),
    ("какой зазор у вагонки у пола и потолка?", "10–20 мм у пола"),
    ("сколько сохнет материал перед монтажом?", "не менее 48 часов"),
    ("сколько этапов в регламенте и какие документы на выходе?", "8 этапов"),
)


@pytest.mark.parametrize("question,expected", FACT_QUESTIONS)
def test_faq_answers_contain_the_document_fact(question, expected):
    answer = assistant.faq_answer(question)
    assert expected in answer, f"в ответе на «{question}» нет «{expected}»"


def test_faq_new_rules_do_not_steal_other_topics():
    """Новые правила не должны перехватывать вопросы, у которых уже был свой ответ."""
    assert "3 рабочих дней" in assistant.faq_answer("когда я должен оплатить этап?")
    assert "бесплатно" in assistant.faq_answer("замер платный?")
    assert "200–300 мм" in assistant.faq_answer("где делать приток и вытяжку в парной?")
    assert "липа" in assistant.faq_answer("какие материалы можно в парной?")
    assert "1,0–1,2 м" in assistant.faq_answer("как правильно собрать полки?")
    # «паспорт» не должен попадать под ключ «спор», а «провода» — под «проводим»
    assert "СП 7.13130" in assistant.faq_answer("а если нет паспорта на печь?")
    assert "170 °C" in assistant.faq_answer("какие провода тянуть в парную?")