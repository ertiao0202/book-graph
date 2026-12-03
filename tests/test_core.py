# -*- coding: utf-8 -*-
"""纯函数单测：不调用 API、不读真实书稿，直接导入 scripts/book_graph.py 的核心函数。

运行：
    python3 -m unittest discover -s tests -v
或：
    python3 tests/test_core.py
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import book_graph as bg  # noqa: E402


class TestNormName(unittest.TestCase):
    def test_strips_punct_and_case(self):
        self.assertEqual(bg.norm_name("贾宝玉"), "贾宝玉")
        self.assertEqual(bg.norm_name(" 宝 玉 "), "宝玉")
        self.assertEqual(bg.norm_name("怡红·公子"), "怡红公子")
        self.assertEqual(bg.norm_name("Cao Cao"), "caocao")
        self.assertEqual(bg.norm_name("《魏王》"), "魏王")


class TestIsGenericTitle(unittest.TestCase):
    def test_stop_keys(self):
        for k in ("孤", "魏王", "大将军", "陛下", "主公", "逆贼", "吴王"):
            self.assertTrue(bg._is_generic_title(k), k)

    def test_suffix_rules(self):
        self.assertTrue(bg._is_generic_title("某军军师"))
        self.assertTrue(bg._is_generic_title("陈留王"))
        self.assertTrue(bg._is_generic_title("太子太傅"))

    def test_real_names_pass(self):
        for k in ("曹操", "林黛玉", "刘备", "晁盖", "西门庆"):
            self.assertFalse(bg._is_generic_title(k), k)


class TestUsableKeys(unittest.TestCase):
    def test_generic_titles_dropped(self):
        c = {"name": "曹操", "aliases": ["孟德", "魏王", "孤"]}
        keys = bg.usable_keys(c)
        self.assertIn(bg.norm_name("曹操"), keys)
        self.assertIn(bg.norm_name("孟德"), keys)
        self.assertNotIn(bg.norm_name("魏王"), keys)
        self.assertNotIn(bg.norm_name("孤"), keys)

    def test_single_char_alias_dropped_but_name_kept(self):
        c = {"name": "曹操", "aliases": ["操"]}  # 单字键会把曹操/曹丕混并，必须剔除
        keys = bg.usable_keys(c)
        self.assertIn(bg.norm_name("曹操"), keys)
        self.assertNotIn(bg.norm_name("操"), keys)


class TestCleanBio(unittest.TestCase):
    def test_scrap_perspective_anywhere(self):
        self.assertEqual(bg.clean_bio("与黛玉情投意合。本片段中过生日"), "与黛玉情投意合。过生日")
        self.assertEqual(bg.clean_bio("本片段中担任押司"), "担任押司")

    def test_punct_runs_collapsed(self):
        self.assertEqual(bg.clean_bio("出场。，、登场"), "出场。登场")

    def test_empty_and_plain(self):
        self.assertEqual(bg.clean_bio(""), "")
        self.assertEqual(bg.clean_bio("梁山泊头领"), "梁山泊头领")


class TestSplitChapters(unittest.TestCase):
    def test_cn_numbered_chapters(self):
        text = "序章\n" + "正文内容" * 300 + "\n第一章 风雪夜归\n" + "第一段" * 300 + "\n第二章 落草\n" + "第二段" * 300 + "\n第三章 聚义\n" + "第三段" * 300
        chs = bg.split_chapters(text)
        titles = [t for t, _ in chs]
        self.assertEqual(len(chs), 3)
        self.assertTrue(any("第一章" in t for t in titles))

    def test_too_few_marks_falls_back_to_full_text(self):
        text = "只有一章\n" + "内容" * 300
        chs = bg.split_chapters(text)
        self.assertEqual(len(chs), 1)
        self.assertEqual(chs[0][0], "全文")

    def test_tiny_chapters_filtered(self):
        text = "第一章 真章\n" + "正文内容" * 300 + "\n第二章 短\n几个字\n第三章 尾章\n" + "结尾内容" * 300
        chs = bg.split_chapters(text)
        self.assertEqual(len(chs), 2)


class TestPackChunks(unittest.TestCase):
    def _chapters(self, n, chars_each=500):
        return [(f"第{i}章", "字" * chars_each) for i in range(1, n + 1)]

    def test_size_limit_respected(self):
        chunks = bg.pack_chunks(self._chapters(50, 2000), max_chars=10000)
        for c in chunks:
            self.assertLessEqual(len(c["text"]), 10000 - 1200 + 2000)  # 单章可超一点，块缓冲留出余量
        # 每块 ≤ max_chars（split_oversize 先硬切，pack 再按 max_chars-1200 打包）
        for c in chunks:
            self.assertLessEqual(len(c["text"]), 10000)

    def test_range_label_single_and_span(self):
        one = bg.pack_chunks([("第三章", "字" * 500)], max_chars=40000)
        self.assertEqual(one[0]["range"], "第三章")
        many = bg.pack_chunks([("第三章", "字" * 10), ("第四章", "字" * 10)], max_chars=40000)
        self.assertEqual(many[0]["range"], "第三章 ~ 第四章")

    def test_oversize_chapter_hard_split(self):
        chs = [("第一章", "字" * 90000)]  # 单章 9 万字 > max_chars
        chunks = bg.pack_chunks(chs, max_chars=40000)
        self.assertGreater(len(chunks), 1)
        for c in chunks:
            self.assertLessEqual(len(c["text"]), 40000)


class TestEstimateCost(unittest.TestCase):
    def test_formula(self):
        prov = {"price_in": 2.0, "price_out": 8.0}
        text = "字" * 62172
        est_in, est_out, cost = bg.estimate_cost(text, 2, prov)
        # 上限口径：大书预留覆盖补抽（+1.2 万输入 / +2500 输出），输出按实测校准（每块 9k）
        self.assertEqual(est_in, 62172 + 2 * 1500 + 21000 + 12000)
        self.assertEqual(est_out, 2 * 9000 + 21000 + 3000 * 2 + 2500)
        self.assertAlmostEqual(cost, est_in / 1e6 * 2.0 + est_out / 1e6 * 8.0)

    def test_small_book_has_no_backfill_reserve(self):
        prov = {"price_in": 2.0, "price_out": 8.0}
        est_in, est_out, _ = bg.estimate_cost("字" * 8000, 1, prov)
        self.assertEqual(est_in, 8000 + 1500 + 21000)
        self.assertEqual(est_out, 9000 + 21000 + 3000)

    def test_calibrated_against_real_full_book(self):
        # 三国全本：60 万字 / 17 块，实际输入 65.7 万、输出 21.2 万、¥3.01
        prov = {"price_in": 2.0, "price_out": 8.0}
        est_in, est_out, cost = bg.estimate_cost("字" * 600000, 17, prov)
        self.assertLess(abs(est_in - 657000) / 657000, 0.05)
        self.assertLess(abs(est_out - 212000) / 212000, 0.15)
        self.assertLess(abs(cost - 3.01) / 3.01, 0.15)

    def test_range_brackets_both_book_types(self):
        prov = {"price_in": 2.0, "price_out": 8.0}
        # 骆驼祥子：13 万字 / 4 块，实际 ¥0.30（人物稀疏）
        lo, hi = bg.estimate_cost_range("字" * 132206, 4, prov)
        self.assertLessEqual(lo[2], 0.30)
        self.assertGreaterEqual(hi[2], 0.30)
        # 三国全本：60 万字 / 17 块，实际 ¥3.01（人物密集）
        lo2, hi2 = bg.estimate_cost_range("字" * 600000, 17, prov)
        self.assertLessEqual(lo2[2], 3.01)
        self.assertGreaterEqual(hi2[2], 3.01)

    def test_range_lower_bound_never_above_upper(self):
        prov = {"price_in": 2.0, "price_out": 8.0}
        for chars, chunks in ((8000, 1), (130000, 4), (600000, 17), (1200000, 30)):
            lo, hi = bg.estimate_cost_range("字" * chars, chunks, prov)
            self.assertLess(lo[2], hi[2])


class TestBareNumberChapters(unittest.TestCase):
    """老式排版：章节标题只有「一」「二」「二十四」（骆驼祥子就是这种）。"""

    @staticmethod
    def _book(nums):
        body = "祥子拉着车在北平的街上走，天很冷，路上没有什么人。" * 12
        return "".join(f"{n}\n\n{body}\n\n" for n in nums)

    def test_detects_bare_numbers(self):
        chapters = bg.split_chapters(self._book(["一", "二", "三", "四", "五", "六"]))
        self.assertEqual(len(chapters), 6)
        self.assertEqual(chapters[0][0], "一")
        self.assertEqual(chapters[-1][0], "六")

    def test_requires_at_least_five_marks(self):
        chapters = bg.split_chapters(self._book(["一", "二", "三"]))
        self.assertEqual(len(chapters), 1)      # 退化成全文

    def test_rejects_short_bodies(self):
        text = "\n".join(f"{n}\n短句。" for n in ["一", "二", "三", "四", "五", "六"])
        self.assertEqual(bg.bare_number_marks(text), [])

    def test_crlf_files_work(self):
        # Windows 记事本保存的 txt 是 CRLF；「一\r」必须也能认出来
        body = "祥子拉着车在北平的街上走，天很冷，路上没有什么人。" * 12
        text = "".join(f"{n}\r\n\r\n{body}\r\n\r\n" for n in ["一", "二", "三", "四", "五", "六"])
        chapters = bg.split_chapters(text)
        self.assertEqual(len(chapters), 6)
        self.assertEqual(chapters[0][0], "一")

    def test_numbered_chapters_still_win(self):
        body = "祥子拉着车在北平的街上走。" * 20
        text = "".join(f"第{i}章\n\n{body}\n\n" for i in range(1, 7))
        chapters = bg.split_chapters(text)
        self.assertEqual(len(chapters), 6)
        self.assertEqual(chapters[0][0], "第1章")


class TestNormalizeTaxonomy(unittest.TestCase):
    def test_dedup_validate_truncate(self):
        tax = bg.normalize_taxonomy([
            {"rel": "family", "label": "亲属", "style": "solid"},
            {"rel": "FAMILY", "label": "亲属2"},          # 重复代码，丢弃
            {"rel": "1bad", "label": "非法代码"},        # 非法代码，丢弃
            {"rel": "", "label": "空代码"},              # 空代码，丢弃
            {"rel": "x" * 25, "label": "超长代码"},       # 超长，丢弃
            {"rel": "rival", "label": "竞争", "style": "DASHED"},
            "garbage",                                    # 非 dict，丢弃
        ])
        self.assertEqual([t["rel"] for t in tax], ["family", "rival"])
        self.assertEqual(tax[1]["style"], "dashed")

    def test_empty_falls_back(self):
        self.assertEqual(bg.normalize_taxonomy(None), [])
        self.assertEqual(bg.normalize_taxonomy([]), [])


class TestParseJsonLoose(unittest.TestCase):
    def test_plain_and_fenced(self):
        self.assertEqual(bg.parse_json_loose('{"a": 1}'), {"a": 1})
        self.assertEqual(bg.parse_json_loose('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(bg.parse_json_loose('前言 {"a": 1} 后记'), {"a": 1})

    def test_garbage_returns_none(self):
        self.assertIsNone(bg.parse_json_loose("不是 JSON"))
        self.assertIsNone(bg.parse_json_loose(""))


class TestStripHtml(unittest.TestCase):
    def test_script_style_removed(self):
        raw = "<p>正文</p><script>var x=1;</script><style>.a{}</style><p>第二段</p>"
        out = bg.strip_html(raw)
        self.assertIn("正文", out)
        self.assertIn("第二段", out)
        self.assertNotIn("var x", out)
        self.assertNotIn(".a{}", out)


class TestClusterCharacters(unittest.TestCase):
    def _c(self, name, aliases=(), rels=()):
        return {"name": name, "aliases": list(aliases), "relations": list(rels),
                "en": "", "importance": 3, "group_hint": "", "bio": ""}

    def test_alias_exact_match_merges(self):
        chars = [self._c("宋江", aliases=["及时雨"]), self._c("及时雨", aliases=[])]
        cl = bg.cluster_characters(chars)
        self.assertEqual(len(cl), 1)
        self.assertEqual(len(cl[0]["chars"]), 2)

    def test_alias_bridge_merges_clusters(self):
        # 张三--别名-->李四，李四--别名-->王五：三个簇应桥接成一个
        chars = [self._c("张三", aliases=["李四"]), self._c("李四", aliases=["王五"]), self._c("王五")]
        cl = bg.cluster_characters(chars)
        self.assertEqual(len(cl), 1)
        self.assertEqual(len(cl[0]["chars"]), 3)

    def test_generic_title_does_not_merge(self):
        # "孤" 是 STOP_KEY：两个都以"孤"为键的人不得并团
        chars = [self._c("曹操", aliases=["孤"]), self._c("刘备", aliases=["孤"])]
        cl = bg.cluster_characters(chars)
        self.assertEqual(len(cl), 2)

    def test_single_char_key_does_not_merge(self):
        # "操" 单字键被剔除：曹操与曹植不得因"操"并团
        chars = [self._c("曹操"), self._c("操之", aliases=["操"])]
        cl = bg.cluster_characters(chars)
        names = [sorted(c["name"] for c in cluster["chars"]) for cluster in cl]
        self.assertEqual(len(cl), 2)


class TestClusterSurnameGuard(unittest.TestCase):
    """同姓守卫：别名桥接不能把同姓且各有独立戏份的两个人并成一人（刘璋≠刘备）。"""

    def _c(self, name, aliases=()):
        return {"name": name, "aliases": list(aliases), "relations": [],
                "en": "", "importance": 3, "group_hint": "", "bio": ""}

    def test_same_surname_alias_bridge_blocked(self):
        # 刘备 和 刘璋 共享「刘季玉」（刘璋字季玉）这条桥键 → 同姓守卫拦下
        chars = []
        for _ in range(4):
            chars.append(self._c("刘备", aliases=["玄德", "刘季玉"]))
        for _ in range(4):
            chars.append(self._c("刘璋", aliases=["刘季玉"]))
        blocked = []
        cl = bg.cluster_characters(chars, blocked=blocked)
        self.assertEqual(len(cl), 2)
        self.assertEqual(len(blocked), 1)
        self.assertEqual({blocked[0]["a"], blocked[0]["b"]}, {"刘备", "刘璋"})

    def test_long_short_form_allowed(self):
        # 如来 / 如来佛祖：桥键就是「如来」自己，属同一人物的长短称呼，不应拦
        chars = []
        for _ in range(4):
            chars.append(self._c("如来", aliases=["如来佛祖"]))
        for _ in range(4):
            chars.append(self._c("如来佛祖", aliases=["如来"]))
        cl = bg.cluster_characters(chars)
        self.assertEqual(len(cl), 1)

    def test_relation_suffix_still_blocked(self):
        # 林之孝 / 林之孝家的：「X家的」= 妻，不是同一个人，仍要拦
        chars = []
        for _ in range(4):
            chars.append(self._c("林之孝", aliases=["林之孝家的"]))
        for _ in range(4):
            chars.append(self._c("林之孝家的"))
        blocked = []
        cl = bg.cluster_characters(chars, blocked=blocked)
        self.assertEqual(len(cl), 2)

    def test_same_surname_low_mentions_still_merges(self):
        # 提及不足 3 次不触发守卫，保持旧别名桥接行为
        chars = [self._c("刘备", aliases=["刘璋"]), self._c("刘璋")]
        cl = bg.cluster_characters(chars)
        self.assertEqual(len(cl), 1)

    def test_nickname_bridge_not_blocked(self):
        # 宝二爷是昵称形态：同姓守卫不应拦（宝玉 / 宝二爷 是同一人）
        chars = []
        for _ in range(4):
            chars.append(self._c("宝玉", aliases=["宝二爷"]))
        for _ in range(4):
            chars.append(self._c("宝二爷"))
        cl = bg.cluster_characters(chars)
        self.assertEqual(len(cl), 1)


class TestMergeCoverage(unittest.TestCase):
    """归并覆盖校验：模型批次输出漏掉的输入簇要能被识别并补回。"""

    def test_uncovered_cluster_detected(self):
        in_keys = [{"刘备", "玄德"}, {"刘璋"}, {"关羽", "云长"}]
        out = [{"name": "刘备", "aliases": ["玄德"]}, {"name": "关羽", "aliases": []}]
        self.assertEqual(bg.uncovered_clusters(in_keys, out), [1])

    def test_all_covered(self):
        in_keys = [{"刘备"}, {"刘璋"}]
        out = [{"name": "刘备", "aliases": []}, {"name": "刘璋", "aliases": ["季玉"]}]
        self.assertEqual(bg.uncovered_clusters(in_keys, out), [])

    def test_output_alias_covers_input_primary(self):
        # 输出条目的别名接住输入簇的主名，也应算覆盖
        in_keys = [{"云长"}]
        out = [{"name": "关羽", "aliases": ["云长"]}]
        self.assertEqual(bg.uncovered_clusters(in_keys, out), [])

    def test_stub_from_cluster_aggregates(self):
        cl = {"chars": [
            {"name": "刘璋", "aliases": ["季玉"], "importance": 3, "group_hint": "益州"},
            {"name": "刘璋", "aliases": ["季玉"], "importance": 4, "group_hint": "益州"},
        ]}
        stub = bg.stub_from_cluster(cl)
        self.assertEqual(stub["name"], "刘璋")
        self.assertIn("季玉", stub["aliases"])
        self.assertEqual(stub["importance"], 4)
        self.assertEqual(stub["group_hint"], "益州")


class TestMatchMergedToClusters(unittest.TestCase):
    """回联原始簇：同字不同人（徐晃/管辂都字公明）被并成一簇、模型拆成两人时，别名不能张冠李戴。"""

    def _c(self, name, aliases=()):
        return {"name": name, "aliases": list(aliases), "relations": [], "en": "",
                "importance": 3, "group_hint": "", "bio": ""}

    def test_shared_courtesy_name_not_cross_attached(self):
        chars = [self._c("徐晃", ["公明", "徐公明"]), self._c("徐晃", []),
                 self._c("管辂", ["公明"])]
        clusters = bg.cluster_characters(chars)
        self.assertEqual(len(clusters), 1)        # 共享别名「公明」→ 并成一簇
        xu = {"name": "徐晃", "aliases": ["公明", "徐公明"]}
        guan = {"name": "管辂", "aliases": ["公明"]}
        xm, _xb, xa = bg.match_merged_to_clusters(xu, clusters)
        gm, _gb, ga = bg.match_merged_to_clusters(guan, clusters)
        self.assertIn("徐公明", xa)               # 徐晃保留自己的
        self.assertIn("公明", ga)                  # 管辂自己字公明可以留
        self.assertNotIn("徐公明", ga)             # 不能拿到徐晃的别名
        self.assertEqual(xm + gm, 3)               # 不重复计数（整簇 3 个字符）

    def test_single_name_cluster_whole_attached(self):
        chars = [self._c("关羽", ["云长"]), self._c("关羽", [])]
        clusters = bg.cluster_characters(chars)
        gm, _gb, ga = bg.match_merged_to_clusters({"name": "关羽", "aliases": ["云长"]}, clusters)
        self.assertEqual(gm, 2)
        self.assertIn("云长", ga)


class TestDeriveTimeline(unittest.TestCase):
    def test_first_appearance(self):
        merged = [
            {"name": "宋江", "aliases": ["及时雨"], "en": "", "importance": 5,
             "group_hint": "", "bio": "", "mentions": 10},
            {"name": "李逵", "aliases": [], "en": "", "importance": 3,
             "group_hint": "", "bio": "", "mentions": 5},
        ]
        chunk_chars = [
            [{"name": "宋江", "relations": [{"target": "李逵", "rel": "family", "note": "主仆"}]}],
            [{"name": "李逵", "aliases": ["黑旋风"], "relations": []}],
        ]
        node_first, edge_first = bg.derive_timeline(chunk_chars, merged)
        self.assertEqual(node_first["宋江"], 0)
        self.assertEqual(node_first["李逵"], 1)  # 块0仅作为关系目标出现，块1才有独立条目
        keys = list(edge_first)
        self.assertEqual(len(keys), 1)

    def test_status_changes(self):
        merged = [{"name": "林冲", "aliases": [], "en": "", "importance": 5,
                   "group_hint": "", "bio": "", "mentions": 10}]
        mapping = {"官军": "朝廷", "土匪": "梁山"}
        groups = ["朝廷", "梁山"]
        chunk_chars = [
            [{"name": "林冲", "relations": [], "group_hint": "官军"}],
            [{"name": "林冲", "relations": [], "group_hint": "官军"}],   # 连续不变，不记变化点
            [{"name": "林冲", "relations": [], "group_hint": "土匪"}],
        ]
        seq = bg.derive_status_timeline(chunk_chars, merged, mapping, groups)
        self.assertEqual(seq["林冲"], [[0, "朝廷"], [2, "梁山"]])


class TestBuildGraph(unittest.TestCase):
    def _finals(self):
        return [
            {"name": "宋江", "aliases": [], "en": "", "group": "梁山", "importance": 5,
             "bio": "首领", "mentions": 10},
            {"name": "李逵", "aliases": [], "en": "", "group": "梁山", "importance": 3,
             "bio": "步军头领", "mentions": 5},
            {"name": "王伦", "aliases": [], "en": "", "group": "梁山", "importance": 1,
             "bio": "前任寨主", "mentions": 1},
        ]

    def test_isolated_removed_and_lead_kept(self):
        edges = [{"from": "宋江", "target": "李逵", "rel": "family", "note": "主仆"}]
        graph, report = bg.build_graph(self._finals(), edges)
        names = [n["name"] for n in graph["nodes"]]
        self.assertIn("宋江", names)
        self.assertIn("李逵", names)
        self.assertNotIn("王伦", names)             # 无关系被剔除
        self.assertEqual(report["剔除无关系人物"], 1)

    def test_lead_kept_even_if_isolated(self):
        # 主角即使无任何边也强制保留（防主角缺失）
        edges = [{"from": "李逵", "target": "王伦", "rel": "rival", "note": "火并"}]
        graph, _ = bg.build_graph(self._finals(), edges)
        names = [n["name"] for n in graph["nodes"]]
        self.assertIn("宋江", names)  # 排序后第一名

    def test_undirected_dedup_keeps_longest_note(self):
        edges = [
            {"from": "宋江", "target": "李逵", "rel": "family", "note": "短"},
            {"from": "李逵", "target": "宋江", "rel": "family", "note": "更长一些的描述"},
        ]
        graph, _ = bg.build_graph(self._finals(), edges)
        self.assertEqual(len(graph["edges"]), 1)
        self.assertEqual(graph["edges"][0]["label"], "更长一些的描述")

    def test_unknown_target_counted_dangling(self):
        edges = [{"from": "宋江", "target": "查无此人", "rel": "family", "note": "x" * 70}]
        graph, report = bg.build_graph(self._finals(), edges)
        self.assertEqual(report["无法归边的关系提及"], 1)

    def test_edge_first_attached(self):
        edges = [{"from": "宋江", "target": "李逵", "rel": "family", "note": "主仆"}]
        node_first = {"宋江": 0, "李逵": 1}
        edge_first = {"\u0001".join(sorted(("宋江", "李逵"))) + "\u0001family": 0}
        graph, _ = bg.build_graph(self._finals(), edges,
                                  node_first=node_first, edge_first=edge_first)
        self.assertEqual(graph["edges"][0]["first"], 0)
        firsts = {n["name"]: n["first"] for n in graph["nodes"]}
        self.assertEqual(firsts["宋江"], 0)


class TestAutoMaxNodes(unittest.TestCase):
    def test_legacy_tiers_when_count_unknown(self):
        self.assertEqual(bg.auto_max_nodes(299_999), 80)
        self.assertEqual(bg.auto_max_nodes(300_000), 120)
        self.assertEqual(bg.auto_max_nodes(799_999), 120)
        self.assertEqual(bg.auto_max_nodes(800_000), 150)

    def test_density_overrides_tier(self):
        # 三国前 20 回：9.9 万字却抽到 231 人，旧规则会裁到 80
        self.assertEqual(bg.auto_max_nodes(99_000, 231), bg.MAX_NODES_HARD)
        self.assertEqual(bg.auto_max_nodes(99_000, 125), 125)

    def test_small_book_shows_everyone(self):
        self.assertEqual(bg.auto_max_nodes(2_000_000, 40), 40)

    def test_hard_cap(self):
        self.assertEqual(bg.auto_max_nodes(2_000_000, 900), bg.MAX_NODES_HARD)

    def test_build_from_data_defaults_to_auto(self):
        names = [f"人{i}" for i in range(30)]
        data = {"merged": [{"name": n, "aliases": [], "en": "", "importance": 3,
                            "group_hint": "组", "bio": "", "mentions": 1} for n in names],
                "groups": ["组"], "mapping": {},
                "raw_edges": [{"from": names[i], "target": names[i + 1], "rel": "family",
                               "note": "", "quote": ""} for i in range(len(names) - 1)],
                "rel_taxonomy": [{"rel": "family", "label": "亲属", "style": "solid"}]}
        graph, report = bg.build_from_data(data, None)
        self.assertEqual(len(graph["nodes"]), 30)      # 30 人全画，不再按 80 分档
        self.assertNotIn("被节点上限裁掉", report)


class TestConfirmSpend(unittest.TestCase):
    """花费确认闸门：取消/超时/非交互一律不能算成功（v1.9）。"""

    def test_assume_yes_wins_even_noninteractive(self):
        ok, why = bg.confirm_spend(0.37, assume_yes=True, stdin_isatty=False)
        self.assertTrue(ok)
        self.assertEqual(why, "assume_yes")

    def test_noninteractive_refused(self):
        ok, why = bg.confirm_spend(0.37, stdin_isatty=False)
        self.assertFalse(ok)
        self.assertEqual(why, "noninteractive")

    def test_typed_yes(self):
        ok, why = bg.confirm_spend(0.37, stdin_isatty=True, reader=lambda p: "yes\n")
        self.assertTrue(ok)
        self.assertEqual(why, "approved")

    def test_typed_y(self):
        ok, _ = bg.confirm_spend(0.37, stdin_isatty=True, reader=lambda p: " Y \n")
        self.assertTrue(ok)

    def test_typed_no(self):
        ok, why = bg.confirm_spend(0.37, stdin_isatty=True, reader=lambda p: "no\n")
        self.assertFalse(ok)
        self.assertEqual(why, "declined")

    def test_blank_line_is_declined(self):
        ok, why = bg.confirm_spend(0.37, stdin_isatty=True, reader=lambda p: "\n")
        self.assertFalse(ok)
        self.assertEqual(why, "declined")

    def test_eof(self):
        ok, why = bg.confirm_spend(0.37, stdin_isatty=True, reader=lambda p: "")
        self.assertFalse(ok)
        self.assertEqual(why, "eof")

    def test_timeout(self):
        ok, why = bg.confirm_spend(0.37, stdin_isatty=True, reader=lambda p: None)
        self.assertFalse(ok)
        self.assertEqual(why, "timeout")

    def test_cancel_exit_code_is_nonzero(self):
        self.assertEqual(bg.EXIT_CANCELLED, 2)
        self.assertNotEqual(bg.EXIT_CANCELLED, 0)


class _FakeStream:
    def __init__(self, ok=True):
        self.calls = []
        self.ok = ok

    def reconfigure(self, **kwargs):
        if not self.ok:
            raise ValueError("不支持")
        self.calls.append(kwargs)


class TestForceUtf8(unittest.TestCase):
    """Windows GBK 兜底：¥ / ✅ 在被捕获的 stdout 上不再抛 UnicodeEncodeError（v1.9）。"""

    def test_reconfigures_both(self):
        a, b = _FakeStream(), _FakeStream()
        self.assertEqual(bg.force_utf8_streams(a, b), 2)
        self.assertEqual(a.calls[0]["encoding"], "utf-8")
        self.assertEqual(a.calls[0]["errors"], "replace")

    def test_skips_streams_without_reconfigure(self):
        self.assertEqual(bg.force_utf8_streams(object(), None), 0)

    def test_swallows_unsupported_error(self):
        self.assertEqual(bg.force_utf8_streams(_FakeStream(ok=False)), 0)


class TestFindPairQuote(unittest.TestCase):
    TEXT = ("林冲回到家中，闷闷不已。高俅设计陷害林冲，要置他于死地。"
            "林冲与鲁智深在野猪林相遇，二人结为兄弟。")

    def test_picks_shortest_cooccurring_sentence(self):
        self.assertEqual(bg.find_pair_quote(self.TEXT, ["林冲"], ["高俅"]),
                         "高俅设计陷害林冲，要置他于死地。")

    def test_alias_counts(self):
        self.assertEqual(bg.find_pair_quote(self.TEXT, ["豹子头", "林冲"], ["高俅"]),
                         "高俅设计陷害林冲，要置他于死地。")

    def test_no_cooccurrence_returns_none(self):
        self.assertIsNone(bg.find_pair_quote(self.TEXT, ["林冲"], ["宋江"]))

    def test_ignores_too_long_sentence(self):
        text = "林冲" + "啊" * 200 + "高俅。"
        self.assertIsNone(bg.find_pair_quote(text, ["林冲"], ["高俅"]))

    def test_attach_quotes_fills_relations(self):
        chars = [{"name": "林冲", "aliases": ["豹子头"],
                  "relations": [{"target": "高俅", "rel": "rival", "note": "", "quote": ""},
                                {"target": "宋江", "rel": "family", "note": "", "quote": ""}]}]
        n = bg.attach_quotes(chars, self.TEXT)
        self.assertEqual(n, 1)
        self.assertIn("高俅", chars[0]["relations"][0]["quote"])
        self.assertEqual(chars[0]["relations"][1]["quote"], "")

    def test_attach_quotes_keeps_existing(self):
        chars = [{"name": "林冲", "aliases": [],
                  "relations": [{"target": "高俅", "rel": "rival", "note": "", "quote": "已存在"}]}]
        self.assertEqual(bg.attach_quotes(chars, self.TEXT), 0)
        self.assertEqual(chars[0]["relations"][0]["quote"], "已存在")


class TestRenderQuotes(unittest.TestCase):
    """端到端（零 token）：同现句从缓存流到页面，缺字段时安静降级。"""

    def _render(self, data, title="测试水浒传"):
        import shutil

        graph, _report = bg.build_from_data(data, 80)
        # 输出目录放在仓库内（tests/.out），不依赖系统临时目录——沙箱/受管环境下
        # mkdtemp 建的目录常被 ACL 拒写，CI 与本地保持一致更省事。
        out_dir = Path(__file__).resolve().parent / ".out"
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / "g.html"
        try:
            bg.render(graph, title, str(out))
            return out.read_text(encoding="utf-8").replace("\n", ""), graph
        finally:
            out.unlink(missing_ok=True)

    def _fake(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import make_fake_cache
        return make_fake_cache.build()

    def test_quote_flows_from_cache_to_page(self):
        data = self._fake()
        html, graph = self._render(data)
        self.assertTrue(any(e.get("quote") for e in graph["edges"]))
        self.assertIn("原文同现句", html)
        self.assertIn("高俅设计陷害林冲", html)

    def test_old_cache_without_quote_still_renders(self):
        data = self._fake()
        for e in data["raw_edges"]:
            e.pop("quote", None)
        data.pop("quote_version", None)
        html, graph = self._render(data)
        self.assertFalse(any(e.get("quote") for e in graph["edges"]))
        self.assertNotIn("__TITLE__", html)   # 占位符没残留
        self.assertIn("人物关系", html)


class TestAliasCandidates(unittest.TestCase):
    """人名消歧的粗筛：只挑「明显可疑」的，宁可漏不可错。"""

    def _m(self, items):
        return [{"name": n, "aliases": [], "mentions": 1, "importance": 2,
                 "group_hint": "", "bio": ""} for n in items]

    def test_containment_is_candidate(self):
        merged = self._m(["宝玉", "宝二爷", "贾政"])
        cands = bg.alias_candidates(merged)
        pairs = {(merged[i]["name"], merged[j]["name"]) for i, j, _ in cands}
        self.assertIn(("宝玉", "宝二爷"), pairs)

    def test_shared_surname_only_is_not_candidate(self):
        merged = self._m(["刘备", "刘表", "孙权", "孙策", "张飞", "张辽"])
        cands = bg.alias_candidates(merged)
        pairs = {(merged[i]["name"], merged[j]["name"]) for i, j, _ in cands}
        for a, b in [("刘备", "刘表"), ("孙权", "孙策"), ("张飞", "张辽")]:
            self.assertNotIn((a, b), pairs)
            self.assertNotIn((b, a), pairs)

    def test_no_duplicate_person_in_two_pairs(self):
        merged = self._m(["宝玉", "宝二爷", "宝二爷儿"])
        cands = bg.alias_candidates(merged)
        used = [k for i, j, _ in cands for k in (i, j)]
        self.assertEqual(len(used), len(set(used)))


class TestApplyAliasMerges(unittest.TestCase):
    def _m(self, name, mentions, imp=2, aliases=()):
        return {"name": name, "aliases": list(aliases), "mentions": mentions,
                "importance": imp, "group_hint": "", "bio": ""}

    def test_merge_picks_most_mentioned_name(self):
        merged = [self._m("宝二爷", 2), self._m("宝玉", 9)]
        out, n = bg.apply_alias_merges(merged, [(0, 1)])
        self.assertEqual(n, 1)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["name"], "宝玉")
        self.assertEqual(out[0]["mentions"], 11)
        self.assertIn("宝二爷", out[0]["aliases"])

    def test_no_pairs_returns_same(self):
        merged = [self._m("甲", 1), self._m("乙", 2)]
        out, n = bg.apply_alias_merges(merged, [])
        self.assertEqual(n, 0)
        self.assertIs(out, merged)

    def test_transitive_chain_merges_into_one(self):
        merged = [self._m("甲", 1), self._m("乙", 5), self._m("丙", 2)]
        out, n = bg.apply_alias_merges(merged, [(0, 1), (1, 2)])
        self.assertEqual(n, 2)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["name"], "乙")
        self.assertEqual(out[0]["mentions"], 8)


class TestVariantFold(unittest.TestCase):
    """异体字折叠：朱儁 / 朱雋 不该在图上变成两个人。"""

    def test_variant_names_share_key(self):
        self.assertEqual(bg.norm_name("朱儁"), bg.norm_name("朱雋"))
        self.assertEqual(bg.norm_name("麴义"), bg.norm_name("曲义"))

    def test_variant_merges_in_clustering(self):
        chars = [{"name": "朱儁", "aliases": [], "importance": 2},
                 {"name": "朱雋", "aliases": [], "importance": 2}]
        clusters = bg.cluster_characters(chars)
        self.assertEqual(len(clusters), 1)

    def test_display_name_is_untouched(self):
        chars = [{"name": "朱儁", "aliases": [], "importance": 2}]
        self.assertEqual(chars[0]["name"], "朱儁")


class TestVerifyQuote(unittest.TestCase):
    """模型摘句必须逐字命中原文，否则丢弃——不让「看起来像原文」的句子进页面。"""

    TEXT = "玄德曰：「吾本汉室宗亲。」关某大怒，拔剑而起。\n飛曰：兄長勿憂。"

    def test_exact_quote_accepted(self):
        self.assertEqual(bg.verify_quote("关某大怒，拔剑而起。", self.TEXT), "关某大怒，拔剑而起。")

    def test_whitespace_difference_tolerated(self):
        self.assertEqual(bg.verify_quote("关某大怒， 拔剑而起。", self.TEXT), "关某大怒， 拔剑而起。")

    def test_newline_difference_tolerated(self):
        self.assertTrue(bg.verify_quote("拔剑而起。飛曰：兄長勿憂。", self.TEXT))

    def test_paraphrase_dropped(self):
        self.assertEqual(bg.verify_quote("关羽大怒拔剑", self.TEXT), "")

    def test_traditional_quote_matches_traditional_text(self):
        self.assertTrue(bg.verify_quote("飛曰：兄長勿憂。", self.TEXT))

    def test_too_short_dropped(self):
        self.assertEqual(bg.verify_quote("玄德", self.TEXT), "")
        self.assertEqual(bg.verify_quote("", self.TEXT), "")


class TestCandidateNames(unittest.TestCase):
    """覆盖补抽的第一步：正文高频、但没收录的名字（纯统计，交模型复核）。"""

    TEXT = ("玄德与关羽、张飞相见。华雄引兵挑战。华雄曰：谁敢与我决战？"
            "华雄连斩数将。关羽请战，温酒斩华雄。刘备闻之，亦率军前来。"
            "刘备曰：今日之势，不可不战。刘备遂与华雄对阵。")

    def test_finds_frequent_unknown_name(self):
        cands = bg.candidate_names(self.TEXT, ["刘备", "关羽", "张飞"], min_count=3)
        self.assertIn("华雄", cands)

    def test_known_names_excluded(self):
        cands = bg.candidate_names(self.TEXT, ["刘备", "关羽", "张飞", "华雄"], min_count=3)
        self.assertNotIn("华雄", cands)
        self.assertNotIn("刘备", cands)

    def test_function_words_not_proposed(self):
        cands = bg.candidate_names(self.TEXT * 3, ["刘备"], min_count=3)
        for bad in ("今日", "不可", "之势", "刘备"):
            self.assertFalse(any(bad in c for c in cands), bad)

    def test_empty_when_nothing_frequent(self):
        self.assertEqual(bg.candidate_names("一句话。", [], min_count=4), [])


class TestPickSnippets(unittest.TestCase):
    def test_windows_contain_names_and_respect_cap(self):
        text = ("甲" * 500) + "华雄" + ("乙" * 500) + "华雄" + ("丙" * 400)
        out = bg.pick_snippets(text, ["华雄"], window=50, cap=400)
        self.assertIn("华雄", out)
        self.assertLessEqual(len(out), 400 + 10)

    def test_overlapping_windows_merged(self):
        text = "甲" * 100 + "华雄" + "乙" * 100 + "华雄" + "丙" * 100
        out = bg.pick_snippets(text, ["华雄"], window=200, cap=9000)
        self.assertEqual(out.count("……"), 0)     # 两段重叠，应当合成一段

    def test_missing_name_returns_empty(self):
        self.assertEqual(bg.pick_snippets("无关文本", ["查无此人"]), "")


class TestAttachBackfill(unittest.TestCase):
    def test_attaches_to_first_chunk_mentioning_form(self):
        chunks = [{"text": "曹操在许都。"}, {"text": "华雄引兵来战。"}]
        chunk_chars = [[], []]
        new = [{"name": "华雄", "form": "華雄", "aliases": [], "relations": []}]
        chunks[1]["text"] = "華雄引兵来战。"
        touched = bg.attach_backfill(chunks, chunk_chars, new)
        self.assertEqual(list(touched), [1])
        self.assertEqual(chunk_chars[1][0]["name"], "华雄")

    def test_no_duplicate_when_already_present(self):
        chunks = [{"text": "华雄在此。"}]
        chunk_chars = [[{"name": "华雄", "aliases": [], "relations": []}]]
        new = [{"name": "华雄", "form": "华雄", "aliases": [], "relations": []}]
        touched = bg.attach_backfill(chunks, chunk_chars, new)
        self.assertEqual(touched, {})
        self.assertEqual(len(chunk_chars[0]), 1)


class TestNormalizeCharsPayload(unittest.TestCase):
    TAX = [{"rel": "family", "label": "亲属", "style": "solid"},
           {"rel": "rival", "label": "仇怨", "style": "dashed"}]
    TEXT = "华雄挑战，关羽应战，斩华雄于马下。"

    def test_filters_unknown_rel_and_bad_chars(self):
        data = {"characters": [
            {"name": "关羽", "aliases": ["云长"], "importance": 9,
             "relations": [
                 {"target": "华雄", "rel": "rival", "note": "斩之",
                  "quote": "关羽应战，斩华雄于马下。"},
                 {"target": "刘备", "rel": "not_a_rel", "note": "x", "quote": ""},
             ]},
            {"name": "", "relations": []},
            "不是字典",
        ]}
        chars, stats = bg.normalize_chars_payload(data, self.TEXT, self.TAX)
        self.assertEqual(len(chars), 1)
        self.assertEqual(chars[0]["importance"], 5)         # 9 被夹到 5
        self.assertEqual(len(chars[0]["relations"]), 1)     # 非法 rel 被丢
        self.assertEqual(stats["dropped_rel"], 1)
        self.assertTrue(chars[0]["relations"][0]["quote"])  # 逐字命中，保留

    def test_unverified_quote_dropped(self):
        data = {"characters": [{"name": "关羽", "relations": [
            {"target": "华雄", "rel": "rival", "note": "编的", "quote": "关羽一刀斩了华雄。"}]}]}
        chars, stats = bg.normalize_chars_payload(data, self.TEXT, self.TAX)
        self.assertEqual(stats["model_quoted"], 0)          # 模型那句没通过逐字校验
        self.assertNotEqual(chars[0]["relations"][0]["quote"], "关羽一刀斩了华雄。")
        self.assertEqual(chars[0]["relations"][0]["quote"], self.TEXT)   # 由兜底匹配补上


class TestFillMissingPeople(unittest.TestCase):
    """引用完整性：关系里出现、总表里没有主人的人，必须补一条记录。"""

    def _m(self, name, aliases=(), mentions=3, importance=5, hint="蜀"):
        return {"name": name, "aliases": list(aliases), "en": "", "importance": importance,
                "group_hint": hint, "bio": "", "mentions": mentions}

    def test_adds_stub_for_orphan_target(self):
        merged = [self._m("刘备")]
        edges = [{"from": "刘备", "target": "刘璋", "rel": "kinship", "note": "同宗", "quote": ""}]
        out, n, names = bg.fill_missing_people(merged, edges)
        self.assertEqual(n, 1)
        self.assertEqual(names, ["刘璋"])
        self.assertEqual(out[-1]["name"], "刘璋")
        self.assertEqual(out[-1]["mentions"], 1)
        self.assertIn("只在他人关系中", out[-1]["bio"])

    def test_counts_both_ends(self):
        merged = [self._m("刘备")]
        edges = [{"from": "刘璋", "target": "刘备", "rel": "kinship", "note": "", "quote": ""}]
        _out, n, names = bg.fill_missing_people(merged, edges)
        self.assertEqual((n, names), (1, ["刘璋"]))

    def test_alias_covered_side_not_added(self):
        merged = [self._m("献帝", aliases=["汉献帝"])]
        edges = [{"from": "汉献帝", "target": "曹操", "rel": "lord_vassal", "note": "", "quote": ""}]
        _out, n, names = bg.fill_missing_people(merged, edges)
        self.assertEqual(names, ["曹操"])
        self.assertEqual(n, 1)

    def test_nothing_added_when_complete(self):
        merged = [self._m("刘备"), self._m("关羽")]
        edges = [{"from": "刘备", "target": "关羽", "rel": "sworn", "note": "", "quote": ""}]
        out, n, _ = bg.fill_missing_people(merged, edges)
        self.assertEqual(n, 0)
        self.assertEqual(len(out), 2)

    def test_build_from_data_reports_filled(self):
        data = {"merged": [self._m("刘备")], "groups": ["蜀"], "mapping": {},
                "raw_edges": [{"from": "刘备", "target": "刘璋", "rel": "kinship",
                               "note": "", "quote": ""}],
                "rel_taxonomy": [{"rel": "kinship", "label": "亲属", "style": "solid"}]}
        graph, report = bg.build_from_data(data, None)
        self.assertIn("补建人物（只在关系里出现）", report)
        self.assertIn("刘璋", [n["name"] for n in graph["nodes"]])


class TestGroupFallback(unittest.TestCase):
    """未映射的阵营线索归「未归属」，不能塞进最大阵营。"""

    def test_unmapped_hint_goes_to_unsorted_not_largest(self):
        merged = [{"name": f"人{i}", "aliases": [], "en": "", "importance": 3,
                   "group_hint": "曹魏" if i else "某个没见过的阵营", "bio": "", "mentions": 2}
                  for i in range(3)]
        data = {"merged": merged, "groups": ["曹魏"], "mapping": {},
                "raw_edges": [{"from": "人0", "target": "人1", "rel": "r", "note": "", "quote": ""},
                              {"from": "人1", "target": "人2", "rel": "r", "note": "", "quote": ""}],
                "rel_taxonomy": [{"rel": "r", "label": "关系", "style": "solid"}]}
        graph, _ = bg.build_from_data(data, None)
        by = {n["name"]: n["group"] for n in graph["nodes"]}
        self.assertEqual(by["人0"], "未归属")
        self.assertEqual(by["人1"], "曹魏")


class TestDecodeBookBytes(unittest.TestCase):
    """入口防线：宁可报错，也不要静默把一本书解成乱码去烧钱。"""

    SAMPLE = "第一章 测试正文，这里是一段中文。" * 20

    def test_utf8(self):
        self.assertEqual(bg.decode_book_bytes(self.SAMPLE.encode("utf-8")), self.SAMPLE)

    def test_gb18030(self):
        self.assertEqual(bg.decode_book_bytes(self.SAMPLE.encode("gb18030")), self.SAMPLE)

    def test_utf16_without_bom(self):
        self.assertEqual(bg.decode_book_bytes(self.SAMPLE.encode("utf-16-le")), self.SAMPLE)

    def test_utf16_with_bom(self):
        self.assertEqual(bg.decode_book_bytes(self.SAMPLE.encode("utf-16")), self.SAMPLE)

    def test_ascii_utf16_guess_path(self):
        s = "chapter one " * 200
        self.assertEqual(bg.decode_book_bytes(s.encode("utf-16-le")), s)

    def test_binary_garbage_rejected(self):
        with self.assertRaises(SystemExit):
            bg.decode_book_bytes(b"\x00\x01\x02\xff\xfe\x7f" * 200)


class TestSafeInt(unittest.TestCase):
    def test_non_numeric_falls_back(self):
        self.assertEqual(bg.safe_int("重要", 3, 1, 5), 3)
        self.assertEqual(bg.safe_int(None, 3, 1, 5), 3)
        self.assertEqual(bg.safe_int("", 3, 1, 5), 3)

    def test_numeric_string_and_float(self):
        self.assertEqual(bg.safe_int("5", 3, 1, 5), 5)
        self.assertEqual(bg.safe_int("2.7", 3, 1, 5), 2)

    def test_clamped(self):
        self.assertEqual(bg.safe_int(9, 3, 1, 5), 5)
        self.assertEqual(bg.safe_int(0, 3, 1, 5), 1)


class TestNoChapterFallback(unittest.TestCase):
    TEXT = "这是一段没有回目的小说明文，用来验证分章退化后的行为。" * 300

    def test_chunks_named_by_block_not_all_same(self):
        chapters = bg.split_chapters(self.TEXT)
        self.assertEqual(len(chapters), 1)
        self.assertEqual(chapters[0][0], "全文")
        chunks = bg.pack_chunks(chapters, max_chars=3000)
        labels = [c["range"] for c in chunks]
        self.assertGreater(len(labels), 1)
        self.assertEqual(labels[0], "第1块")
        self.assertEqual(labels[1], "第2块")
        self.assertEqual(len(set(labels)), len(labels))

    def test_warning_detects_missing_chapters(self):
        self.assertTrue(bg.warn_if_no_chapters([("全文", self.TEXT)]))
        self.assertFalse(bg.warn_if_no_chapters([("第一回 甲", "x"), ("第二回 乙", "y")]))


class TestSplitChaptersEdge(unittest.TestCase):
    def test_all_chapters_too_short_falls_back_to_full_text(self):
        # 诗集/语录：每「回」只有一行，旧逻辑会返回空表，导致 0 个处理块、一个字都不抽
        text = "".join(f"第{i}回 短\n甲乙。\n" for i in range(1, 6))
        chapters = bg.split_chapters(text)
        self.assertEqual(len(chapters), 1)
        self.assertEqual(chapters[0][0], "全文")
        self.assertEqual(chapters[0][1], text)

    def test_normal_chapters_kept(self):
        text = "".join(f"第{i}回 回目{i}\n" + "正文内容。" * 100 + "\n" for i in range(1, 4))
        chapters = bg.split_chapters(text)
        self.assertEqual(len(chapters), 3)


class TestObservability(unittest.TestCase):
    """自检报告要能回答：人是怎么少下来的、钱花了多少、跳过了哪几块。"""

    def _data(self, **extra):
        names = ["刘备", "关羽"]
        d = {"merged": [{"name": n, "aliases": [], "en": "", "importance": 5,
                         "group_hint": "蜀", "bio": "", "mentions": 3} for n in names],
             "groups": ["蜀"], "mapping": {},
             "raw_edges": [{"from": "刘备", "target": "关羽", "rel": "r", "note": "", "quote": ""}],
             "rel_taxonomy": [{"rel": "r", "label": "关系", "style": "solid"}],
             "chunk_ranges": ["第一回"]}
        d.update(extra)
        return d

    def test_funnel_line(self):
        data = self._data(funnel={"抽取人次": 100, "去重人名": 60, "聚类簇": 50, "归并人数": 40})
        _g, report = bg.build_from_data(data, None)
        self.assertIn("漏斗", report)
        self.assertIn("抽取 100 人次", report["漏斗"])
        self.assertIn("绘制", report["漏斗"])

    def test_usage_line_shows_delta(self):
        data = self._data(usage={"est_in": 1, "est_out": 1, "est_cost": 2.0,
                                 "actual_in": 1, "actual_out": 1, "actual_cost": 3.0,
                                 "seconds": 120})
        _g, report = bg.build_from_data(data, None)
        self.assertIn("花费", report)
        self.assertIn("¥2.00", report["花费"])
        self.assertIn("+50%", report["花费"])

    def test_partial_usage_does_not_claim_full_cost(self):
        data = self._data(usage={"partial": True})
        _g, report = bg.build_from_data(data, None)
        self.assertIn("命中缓存", report["花费"])

    def test_funnel_shows_merge_coverage(self):
        data = self._data(funnel={"抽取人次": 100, "去重人名": 60, "聚类簇": 50,
                                  "归并人数": 40, "归并覆盖率": "50/50"})
        _g, report = bg.build_from_data(data, None)
        self.assertIn("覆盖率 50/50", report["漏斗"])

    def test_surname_guard_blocked_in_report(self):
        data = self._data(alias_merge_log={
            "blocked": [{"a": "刘备", "b": "刘璋", "why": "同姓守卫"}], "merged": []})
        _g, report = bg.build_from_data(data, None)
        self.assertIn("别名守卫拦截", report)
        self.assertIn("刘备", report["别名守卫拦截"])


class TestPyCompat(unittest.TestCase):
    """守住「Python 3.10 能导入」这条线。

    血泪教训：`f"{re.sub(r'[\\\\...]')}"` 这种写法在 3.12 之前是 SyntaxError
    （反斜杠不允许出现在 f-string 的表达式里，PEP 701 才放开），CI 的 3.12 因此一直
    绿灯，而真实用户在 3.10/3.11 上连 import 都过不去。这里做一条静态扫描当护栏。
    """

    def test_no_backslash_inside_fstring_expression(self):
        import re as _re
        from pathlib import Path as _Path
        src = _Path(bg.__file__).read_text(encoding="utf-8")
        bad = []
        for lineno, line in enumerate(src.splitlines(), 1):
            for m in _re.finditer(r'f"[^"]*"', line):
                for expr in _re.findall(r"\{([^{}]*)\}", m.group(0)):
                    if "\\" in expr:
                        bad.append(f"{lineno}: {m.group(0)[:60]}")
        self.assertEqual(bad, [], "f-string 表达式里出现反斜杠，3.10/3.11 会语法错误")

    def test_fstring_guard_detects_known_bad_pattern(self):
        # 先确认这条护栏自己有效（否则它就是个摆设）
        import re as _re
        sample = 'out = f"{re.sub(r\'[\\\\s]+\', \'_\', t)}.html"'
        hit = [
            e for m in _re.finditer(r'f"[^"]*"', sample)
            for e in _re.findall(r"\{([^{}]*)\}", m.group(0)) if "\\" in e
        ]
        self.assertTrue(hit)


if __name__ == "__main__":
    unittest.main()
