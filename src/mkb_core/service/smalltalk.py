"""识别寒暄与产品咨询类输入，直接给出友好的固定回复。

这类输入——比如「你好」「你是谁」「谢谢」——不是资料检索请求，走证据问答
只会得到生硬的拒答；这里用确定性规则秒回，不调用本地模型，也不引入编造风险。
"""

from __future__ import annotations

import re

_MAX_LENGTH = 20

_PUNCTUATION = re.compile(r"[\s，。．.！!？?～~·、；;：:，“”\"'‘’（）()]+")

_IDENTITY = re.compile(
    r"(你是谁|你叫什么(名字)?|你的名字|你是干什么的|你是什么(模型|软件|程序|助手|东西)?"
    r"|介绍一下你自己|自我介绍"
    r"|你能做什么|你会做什么|你会什么|你可以做什么|能帮我做(什么忙?)|你能干什么"
    r"|有什么功能|有哪些功能|功能介绍|怎么使用|怎么用|如何使用|使用说明|帮助|help)"
)
_GREETING = re.compile(
    r"((你好|您好|你们好|哈喽|哈罗|嗨|喂|早上好|上午好|中午好|下午好|晚上好"
    r"|早安|午安|晚安|在吗|在不在|hello|hi|hey)[呀哦哈啊]{0,2}){1,3}",
    re.IGNORECASE,
)
_HOW_ARE_YOU = re.compile(r"(你好吗|你怎么样|最近怎么样|最近好吗|howareyou)")
_THANKS = re.compile(r"(谢谢|多谢|感谢|辛苦了|thanks|thankyou|3q)[你您啦]{0,2}")
_FAREWELL = re.compile(r"(再见|拜拜|byebye|bye|回见|下次见|先这样|告辞)")

_IDENTITY_REPLY = (
    "我是 MKB，一个完全运行在你这台电脑上的本地 AI 文件助手，资料不出本机。\n"
    "我最擅长回答「你导入的文档里写了什么」，并把原文出处标在答案旁边；"
    "此外还能分析邮件里的待办、生成每周邮件摘要。\n"
    "想试试的话，先在「文件库」里导入一些文档，然后回来提问就行。"
)
_GREETING_REPLY = (
    "你好呀！很高兴见到你 😊\n"
    "我是 MKB，一直在你电脑里待命的资料助手。把文档导入文件库后，"
    "随时问我里面的内容，我会把原文出处标在答案旁边；"
    "也可以让我帮你盯邮件待办、汇总每周邮件。\n"
    "今天想查点什么？"
)
_HOW_ARE_YOU_REPLY = (
    "我很好，谢谢关心 😊 模型和服务都在你的电脑上正常运行。\n"
    "资料里有什么想确认的，随时问我。"
)
_THANKS_REPLY = "不客气，能帮上忙就最好啦 😊\n资料里还有想确认的细节，随时继续问。"
_FAREWELL_REPLY = "好的，先这样～\n我就在本机待命，随时回来找我。"


def smalltalk_reply(question: str) -> str | None:
    """若输入是寒暄或产品咨询，返回友好的固定回复；否则返回 None。"""
    normalized = _PUNCTUATION.sub("", question.strip().lower())
    if not normalized or len(normalized) > _MAX_LENGTH:
        return None
    if _IDENTITY.fullmatch(normalized):
        return _IDENTITY_REPLY
    if _GREETING.fullmatch(normalized):
        return _GREETING_REPLY
    if _HOW_ARE_YOU.fullmatch(normalized):
        return _HOW_ARE_YOU_REPLY
    if _THANKS.fullmatch(normalized):
        return _THANKS_REPLY
    if _FAREWELL.fullmatch(normalized):
        return _FAREWELL_REPLY
    return None
