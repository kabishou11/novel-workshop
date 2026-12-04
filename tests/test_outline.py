"""章节大纲解析与变动字段的写法。"""

import unittest

from . import support  # noqa: F401  (把 src 放进 sys.path)
from novel_workshop.errors import OutlineError
from novel_workshop.outline import cn_to_int, parse_outline, split_heading, split_items, split_names

SAMPLE = """<!-- 说明行会被跳过 -->
# 第3章 青溪渡

> 引用说明也会被跳过。

- 时间：开春第三日清晨
- 地点：青溪渡
- 视角人物：陆青禾
- 出场人物：陆青禾、渡伯
- 备注：不是登记字段，会被忽略
- 数字事实：三文钱、十二年
- 资源变动：铜钱-3文；灵石＋2枚
- 伤病变动：陆青禾:右掌=受伤
- 境界变动：陆青禾=炼气三层
- 待埋伏笔：F-001：石碑背面的刻痕只在雾天发亮
- 待回收伏笔：无
- 知识解锁：k-002

## 节拍
1. 陆青禾走上跳板。
- 用横线写的节拍也算
2. 她数出三文钱。

## 小结
（示例，非正典）她到了渡口。
付了船资。

## 其它小节
不解析。
"""


class OutlineParsingCase(unittest.TestCase):
    def setUp(self):
        self.outline = parse_outline(SAMPLE)

    def test_heading_and_fields(self):
        self.assertEqual(self.outline.number, 3)
        self.assertEqual(self.outline.title, "青溪渡")
        self.assertEqual(self.outline.heading, "第3章 青溪渡")
        self.assertEqual(self.outline.get("时间"), "开春第三日清晨")
        self.assertNotIn("备注", self.outline.fields)
        self.assertEqual(self.outline.cast, ["陆青禾", "渡伯"])
        self.assertEqual(self.outline.pov, "陆青禾")

    def test_beats_and_summary(self):
        self.assertEqual(len(self.outline.beats), 3)
        self.assertEqual(self.outline.beats[1], "用横线写的节拍也算")
        self.assertEqual(self.outline.summary.split("\n")[0], "（示例，非正典）她到了渡口。")
        self.assertTrue(self.outline.render().startswith("<!--"))

    def test_registered_numbers_include_time(self):
        self.assertEqual(self.outline.registered_numbers(), ["三文钱", "十二年", "开春第三日清晨"])

    def test_typed_changes(self):
        plant = self.outline.foreshadows_to_plant()
        self.assertEqual((plant[0].code, plant[0].content), ("F-001", "石碑背面的刻痕只在雾天发亮"))
        self.assertEqual(self.outline.foreshadows_to_pay(), [])
        self.assertEqual(self.outline.knowledge_unlocks(), ["K-002"])
        resource = self.outline.resource_changes()
        self.assertEqual([(r.name, r.delta, r.unit) for r in resource], [("铜钱", -3.0, "文"), ("灵石", 2.0, "枚")])
        injury = self.outline.injury_changes()
        self.assertEqual((injury[0].person, injury[0].injury, injury[0].new_state), ("陆青禾", "右掌", "受伤"))
        rank = self.outline.rank_changes()
        self.assertEqual((rank[0].person, rank[0].rank), ("陆青禾", "炼气三层"))
        self.assertEqual(self.outline.item_changes(), [])

    def test_bad_change_syntax_is_reported_with_field_name(self):
        bad = SAMPLE.replace("陆青禾:右掌=受伤", "陆青禾的右掌受了伤")
        with self.assertRaises(OutlineError) as caught:
            parse_outline(bad).injury_changes()
        self.assertIn("伤病变动", str(caught.exception))
        with self.assertRaises(OutlineError):
            parse_outline(SAMPLE.replace("铜钱-3文", "铜钱少了三文")).resource_changes()
        with self.assertRaises(OutlineError):
            parse_outline(SAMPLE.replace("陆青禾:右掌=受伤", "陆青禾:右掌=好了")).injury_changes()
        with self.assertRaises(OutlineError):
            parse_outline(SAMPLE.replace("F-001：石碑", "石碑")).foreshadows_to_plant()


class OutlineErrorsCase(unittest.TestCase):
    def test_number_fallbacks(self):
        numbered_text = support.outline_text(number=4)
        text = numbered_text.replace("# 第4章 测试章", "# 没有章号的标题")
        outline = parse_outline(text, fallback_number=4)
        self.assertEqual((outline.number, outline.title), (4, "没有章号的标题"))
        with self.assertRaises(OutlineError):
            parse_outline(text)  # 既无章号又无文件名
        with self.assertRaises(OutlineError):
            parse_outline(numbered_text, fallback_number=5)  # 标题章号与文件名不一致

    def test_missing_heading_or_beats(self):
        with self.assertRaises(OutlineError):
            parse_outline("没有一级标题\n\n## 节拍\n1. 有一拍")
        with self.assertRaises(OutlineError):
            parse_outline("# 第1章 空\n\n## 节拍\n\n## 小结\n无")
        with self.assertRaises(OutlineError):
            parse_outline("# 第九十九百万章 无法识别\n\n## 节拍\n1. 有一拍")

    def test_heading_split_and_helpers(self):
        self.assertEqual(split_heading("第十二章 山门"), (12, "山门"))
        self.assertEqual(split_heading("第3回 别传"), (3, "别传"))
        self.assertEqual(split_heading("楔子"), (None, "楔子"))
        self.assertEqual(cn_to_int("一百零三"), 103)
        with self.assertRaises(ValueError):
            cn_to_int("甲")
        self.assertEqual(split_items("无"), [])
        self.assertEqual(split_items("F-001：甲；F-002：乙、丙"), ["F-001：甲", "F-002：乙、丙"])
        self.assertEqual(split_names("甲、乙，丙；丁"), ["甲", "乙", "丙", "丁"])
        self.assertEqual(split_names("（无）"), [])


if __name__ == "__main__":
    unittest.main()
