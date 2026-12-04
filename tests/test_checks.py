"""机械校验：字数、禁忌词、开篇、重复、数字登记。"""

import unittest

from . import support  # noqa: F401  (把 src 放进 sys.path)
from novel_workshop.checks import (
    check_opening,
    count_chars,
    count_cjk,
    count_visible,
    extract_number_expressions,
    find_banned,
    find_duplicate_paragraphs,
    find_repeated_ngrams,
    int_to_cn,
    normalize_number,
    paragraph_metrics,
    unregistered_numbers,
)
from novel_workshop.issues import BLOCKING, WARNING


class WordCountCase(unittest.TestCase):
    def test_two_methods(self):
        text = "你好，世界！\n\nHello world 123"
        self.assertEqual(count_cjk(text), 4)
        self.assertEqual(count_visible(text), 4 + 2 + 10 + 3)  # 汉字 + 两个标点 + Hello world + 123
        self.assertEqual(count_chars(text, "cjk"), 4)
        self.assertEqual(count_chars(text, "visible"), 19)
        with self.assertRaises(ValueError):
            count_chars(text, "nope")


class BannedWordsCase(unittest.TestCase):
    def test_hits_are_ordered_and_counted(self):
        text = "他顿时愣住。她仿佛看见了什么。他又愣了一次，仿佛没听见。"
        hits = find_banned(text, ["仿佛", "顿时"])
        self.assertEqual([h.term for h in hits], ["顿时", "仿佛"])
        self.assertEqual([h.count for h in hits], [1, 2])
        self.assertIn("顿时", hits[0].excerpt)

    def test_regex_mode_and_bad_pattern(self):
        self.assertEqual(len(find_banned("一二三", [r"二[三]"], use_regex=True)), 1)
        with self.assertRaises(ValueError):
            find_banned("x", ["("], use_regex=True)
        self.assertEqual(find_banned("x", ["", " "]), [])


class OpeningCase(unittest.TestCase):
    def test_follows_protagonist(self):
        body = "陆青禾推开门，风灌了进来。\n\n屋子里没有人。"
        self.assertEqual(check_opening(body, "陆青禾"), [])

    def test_missing_protagonist(self):
        body = "雾气贴着水面漫上来，远处传来橹声。" + "山是青的。" * 20 + "\n\n陆青禾这才抬头。"
        issues = check_opening(body, "陆青禾", window=60)
        self.assertEqual([i.severity for i in issues][:1], [BLOCKING])
        self.assertEqual(issues[0].category, "开篇")
        soft = check_opening(body, "陆青禾", window=60, strict=False)
        self.assertEqual(soft[0].severity, WARNING)

    def test_aliases_and_long_first_paragraph(self):
        body = "阿禾推开门。\n\n" + "很长。" * 100
        self.assertTrue(all(i.category == "节奏" for i in check_opening(body, ["阿禾", "陆青禾"], max_paragraph=60)))
        metrics = paragraph_metrics(body)
        self.assertEqual(metrics["paragraphs"], 2)
        self.assertEqual(metrics["dialogue_ratio"], 0.0)


class RepetitionCase(unittest.TestCase):
    def test_duplicate_paragraph_is_blocking(self):
        body = "第一段。\n\n第一段。\n\n第二段。"
        issues = find_duplicate_paragraphs(body)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].severity, BLOCKING)

    def test_repeated_phrase_is_merged(self):
        phrase = "他把铜铃系回腰间"
        body = "\n\n".join([phrase + "，出门。", "别的话。", phrase + "，回头。", phrase + "，坐下。"])
        issues = find_repeated_ngrams(body, n=6, max_count=3)
        self.assertEqual(len(issues), 1)
        self.assertIn("铜铃", issues[0].evidence)
        self.assertEqual(issues[0].severity, WARNING)
        self.assertEqual(find_repeated_ngrams("短", n=8), [])
        self.assertEqual(find_repeated_ngrams("各不相同的句子，没有复沓。", n=6, max_count=3), [])


class NumberCase(unittest.TestCase):
    def test_int_to_cn(self):
        data = {0: "零", 9: "九", 10: "十", 15: "十五", 20: "二十", 110: "一百一十", 101: "一百零一",
                1010: "一千零一十", 2000: "二千", 10005: "10005"}
        for value, expected in data.items():
            self.assertEqual(int_to_cn(value), expected)

    def test_extract_skips_ordinals_and_stop_phrases(self):
        text = "第三日她数出三文钱，走了一里地，停了片刻，又走了12里，第一次不害怕。一个时辰后到。"
        self.assertEqual(extract_number_expressions("第十二个年头，头七个弟子，初九出门。"), [])
        self.assertEqual(extract_number_expressions("船上还有两个少年。"), ["两个"])
        found = extract_number_expressions(text)
        self.assertIn("三文", found)
        self.assertIn("一里", found)
        self.assertIn("十二里", found)
        self.assertNotIn("三日", found)
        self.assertNotIn("一个", found)
        self.assertNotIn("一次", found)

    def test_registration_matching(self):
        registered = ["三文钱", "开春第三日清晨"]
        known, unknown = unregistered_numbers("她付了三文钱，在雾里走了十二里。", registered)
        self.assertEqual(known, ["三文"])
        self.assertEqual(unknown, ["十二里"])
        self.assertEqual(normalize_number("12里"), "十二里")
        self.assertEqual(normalize_number("十二年"), "十二年")
        self.assertEqual(normalize_number("1.5里"), "1.5里")


if __name__ == "__main__":
    unittest.main()
