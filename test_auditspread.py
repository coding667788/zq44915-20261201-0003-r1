"""auditspread 的单元测试: 小 oracle、理由、核对函数与反例。"""
import unittest

import auditspread as A


class OracleTest(unittest.TestCase):
    """3 事项小 oracle, 最优解手工可推算。"""

    @classmethod
    def setUpClass(cls):
        cls.prob = A.build_oracle()
        cls.res = A.solve(cls.prob)

    def test_max_high_then_total(self):
        self.assertEqual(self.res.high_count, 1)
        self.assertEqual(self.res.total_count, 3)

    def test_lexicographically_smallest_vector(self):
        # A1 高等级: P4(一组/上海, 同组名异地点) 与 P5 构成独立来源组合, 取小槽 1
        # A2: P3 凭培训 T1 补足 it (P5 在槽 1 已占, 且 P3 字典序更小)
        # A3: P1 复核 (与主查 P4 同组名但异地点, 合法)
        self.assertEqual(
            self.res.vector,
            ((("P4", "P5"), 1), (("P3",), 1), (("P1",), 2)))

    def test_solved_arrangement_passes_check(self):
        self.assertEqual(A.check(self.prob, self.res.arrangement()), [])

    def test_all_scheduled_so_no_reasons(self):
        self.assertEqual(self.res.reasons, {})

    def test_observers(self):
        self.assertEqual(self.res.observers["A1"], ("P2",))  # 主查 P1 的同组同事
        self.assertEqual(self.res.observers["A2"], ("P1",))
        self.assertEqual(self.res.observers["A3"], ())

    def test_deterministic(self):
        again = A.solve(self.prob)
        self.assertEqual(again.vector, self.res.vector)


class FullHouseTest(unittest.TestCase):
    """上限规模 6 事项 / 7 人, 全部可办。"""

    def test_all_six_scheduled(self):
        prob = A.build_full_house()
        res = A.solve(prob)
        self.assertEqual(res.high_count, 1)
        self.assertEqual(res.total_count, 6)
        self.assertEqual(res.reasons, {})
        self.assertEqual(A.check(prob, res.arrangement()), [])


class ReasonTest(unittest.TestCase):
    """未安排时须指出真正缺少的触发条件或资源。"""

    def test_seat_collision_reason(self):
        prob = A.build_seat_reason()
        res = A.solve(prob)
        self.assertEqual(res.total_count, 2)
        self.assertEqual(list(res.reasons), ["X3"])
        self.assertIn("席位冲突", res.reasons["X3"])
        self.assertIn("P2", res.reasons["X3"])
        self.assertIn("P3", res.reasons["X3"])
        self.assertEqual(A.check(prob, res.arrangement()), [])

    def test_training_budget_reason(self):
        prob = A.build_training_reason()
        res = A.solve(prob)
        self.assertEqual(res.total_count, 1)
        self.assertEqual(list(res.reasons), ["Y2"])
        self.assertIn("培训补足额度冲突", res.reasons["Y2"])
        self.assertIn("Y1", res.reasons["Y2"])

    def test_missing_expertise_reason(self):
        prob = A.build_expertise_reason()
        res = A.solve(prob)
        self.assertEqual(res.total_count, 0)
        self.assertIn("缺少具备专业「tax」的合格复核人", res.reasons["Z1"])
        self.assertIn("观察权", res.reasons["Z1"])  # P2 的排除原因被列出

    def test_missing_independent_source_reason(self):
        prob = A.build_independence_reason()
        res = A.solve(prob)
        self.assertEqual(res.high_count, 0)
        self.assertIn("缺少独立来源组合", res.reasons["W1"])
        self.assertIn("二组", res.reasons["W1"])


class CounterexampleTest(unittest.TestCase):
    """check() 的反例: 培训与观察权重合、席位碰撞、同组名异地点等。"""

    @classmethod
    def setUpClass(cls):
        cls.prob = A.build_counterexample_problem()

    def test_training_does_not_beat_observation_right(self):
        # P2 与主查 P1 同组(同组名且同地点), 虽有培训 TIT 仍只有观察权
        bad = A.check(self.prob, {"C1": (("P2",), 1)})
        self.assertTrue(any("仅具观察权" in m and "培训" in m for m in bad))
        # 但观察权名单里确实有 P2 —— 培训与观察权重合
        self.assertIn("P2", A.observers(self.prob, self.prob.items[0]))

    def test_seat_collision(self):
        bad = A.check(self.prob, {"C1": (("P3",), 1), "C2": (("P3",), 1)})
        self.assertTrue(any("席位碰撞" in m for m in bad))

    def test_same_group_name_different_location_is_allowed(self):
        # P4 与主查 P1 同组名「一组」但地点上海 != 北京: 合法
        self.assertEqual(A.check(self.prob, {"C1": (("P4",), 1)}), [])
        # 对照: 同组名且同地点的 P2 非法
        self.assertNotEqual(A.check(self.prob, {"C1": (("P2",), 1)}), [])

    def test_cannot_review_training_you_delivered(self):
        bad = A.check(self.prob, {"C2": (("P5",), 2)})
        self.assertTrue(any("自己执行的培训" in m for m in bad))

    def test_training_counted_on_two_items(self):
        bad = A.check(self.prob, {"C1": (("P6",), 1), "C2": (("P6",), 2)})
        self.assertTrue(any("不得同时在两个事项计用" in m for m in bad))

    def test_high_grade_needs_independent_sources(self):
        bad = A.check(self.prob, {"C3": (("P3", "P7"), 3)})  # 同为二组/北京
        self.assertTrue(any("独立来源组合" in m for m in bad))
        # 不同直属组则合法
        self.assertEqual(A.check(self.prob, {"C3": (("P3", "P4"), 3)}), [])

    def test_lead_cannot_review_own_item(self):
        bad = A.check(self.prob, {"C1": (("P1",), 1)})
        self.assertTrue(any("主查员" in m for m in bad))

    def test_wrong_reviewer_count_and_foreign_slot(self):
        bad = A.check(self.prob, {"C3": (("P3",), 3)})
        self.assertTrue(any("需 2 名复核人" in m for m in bad))
        bad = A.check(self.prob, {"C1": (("P3",), 9)})
        self.assertTrue(any("候选外时段" in m for m in bad))

    def test_counterexample_problem_itself_solves(self):
        res = A.solve(self.prob)
        self.assertEqual(res.high_count, 1)
        self.assertEqual(res.total_count, 3)
        self.assertEqual(A.check(self.prob, res.arrangement()), [])


class LimitTest(unittest.TestCase):
    """夹具上限: 6 事项 / 7 人 / 8 时段候选。"""

    def _problem(self, n_items=1, n_people=1, n_slots=1):
        people = tuple(
            A.Person(f"P{k}", f"人{k}", frozenset({"acct"}), ("G", f"L{k}"))
            for k in range(n_people))
        items = tuple(
            A.Item(f"I{k}", A.NORMAL, "acct", "s", "P0",
                   tuple(range(1, n_slots + 1)))
            for k in range(n_items))
        return A.Problem(people, (), items, frozenset())

    def test_too_many_items(self):
        with self.assertRaises(ValueError):
            A.solve(self._problem(n_items=7))

    def test_too_many_people(self):
        with self.assertRaises(ValueError):
            A.solve(self._problem(n_people=8))

    def test_too_many_slots(self):
        with self.assertRaises(ValueError):
            A.solve(self._problem(n_slots=9))

    def test_at_limits_accepted(self):
        prob = self._problem(n_items=6, n_people=7, n_slots=8)
        res = A.solve(prob)  # 不抛异常即可
        self.assertLessEqual(res.total_count, 6)


if __name__ == "__main__":
    unittest.main()
