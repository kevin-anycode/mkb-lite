from mkb_core.service.pinyin import pinyin_keys


def test_chinese_name_produces_full_and_initial_keys() -> None:
    full, initials = pinyin_keys("合同2024")
    assert full == "hetong2024"
    assert initials == "ht2024"


def test_ascii_characters_pass_through_lowercase() -> None:
    full, initials = pinyin_keys("Report-v2")
    assert full == "reportv2"
    assert initials == "reportv2"


def test_mixed_and_punctuation() -> None:
    full, initials = pinyin_keys("项目 方案（终稿）")
    assert full == "xiangmufanganzhonggao"
    assert initials == "xmfazg"  # 方案 = fang + an，首字母 f、a


def test_empty_and_symbol_only() -> None:
    assert pinyin_keys("") == ("", "")
    assert pinyin_keys("！！！") == ("", "")
