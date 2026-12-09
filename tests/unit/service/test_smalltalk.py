import pytest

from mkb_core.service.smalltalk import smalltalk_reply


@pytest.mark.parametrize(
    "question",
    [
        "你好",
        "你好呀！",
        "您好！",
        "嗨~",
        "hello",
        "HI!",
        "早上好",
        "晚上好。",
        "在吗",
        "哈喽，你好！",
    ],
)
def test_greetings_get_friendly_reply(question: str) -> None:
    reply = smalltalk_reply(question)
    assert reply is not None
    assert "很高兴见到你" in reply


@pytest.mark.parametrize(
    "question",
    ["你是谁", "你叫什么名字？", "你能做什么", "有什么功能", "怎么用", "帮助"],
)
def test_identity_questions_introduce_product(question: str) -> None:
    reply = smalltalk_reply(question)
    assert reply is not None
    assert "资料不出本机" in reply


@pytest.mark.parametrize(
    ("question", "marker"),
    [
        ("谢谢啦", "不客气"),
        ("感谢！", "不客气"),
        ("再见", "待命"),
        ("你好吗", "我很好"),
    ],
)
def test_other_smalltalk_categories(question: str, marker: str) -> None:
    reply = smalltalk_reply(question)
    assert reply is not None
    assert marker in reply


@pytest.mark.parametrize(
    "question",
    [
        "今天天气怎么样",
        "你好，合同的交付日期是什么？",
        "帮我写一首关于春天的诗",
        "你好请问这份合同的违约金比例是多少呢",
        "a" * 30,
        "",
    ],
)
def test_real_questions_are_not_smalltalk(question: str) -> None:
    assert smalltalk_reply(question) is None
