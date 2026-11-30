# auditspread — 字段与裁决规则说明

为虚构内部检查事项挑选第二线复查组合。仅 Python 3.12 标准库，内存合成数据，
单进程同步执行。规模上限：**6 事项 / 7 人 / 8 时段候选**（`solve()` 超限即 `ValueError`）。

## 字段

| 结构 | 字段 | 含义 |
|---|---|---|
| `Person` | `pid, name, expertise, group, received, delivered` | `group=(组名, 地点)`；`received`=已完成培训，`delivered`=本人执行（讲授）的培训 |
| `Training` | `tid, grants` | 完成该培训可补足的一个专业 |
| `Item` | `iid, grade, requires, stage, lead, slots` | `grade`∈{`high`,`normal`}；`lead`=上一轮主查员；`slots`=候选检查时段 |
| `Problem` | `people, trainings, items, observe_stages` | `observe_stages`=直属组同事可观察的阶段 |
| 安排 | `{iid: ((pid,…), slot)}` | 复核人元组 + 所选时段；未安排的事项不出现在字典里 |

## 裁决规则

1. **专业资格**：复核人直接具备 `requires`，或凭一个已完成且**非本人执行**的培训补足
   （不得复核自己执行的培训）。同一安排中，一人的培训补足**至多计用于一个事项**。
2. **回避**：上一轮主查员不得复查同事项。
3. **观察权**：主查员直属组（**组名与地点都相同**）同事仅具 `observe_stages` 内阶段的观察权；
   培训不改变此身份（培训与观察权重合时仍只能观察）。**同组名异地点**不算同一直属组，
   可正常复核并构成独立来源。
4. **高等级事项**：须 **2 名来自不同直属组**的复核人（独立来源组合）；普通事项 1 名。
5. **席位**：共享同一时段的事项不得双重指派同一人（席位碰撞）；不同时段可复用同一人。

## 目标序（`solve()`）

1. 最大可办**高等级**数 `high_count`；
2. 再最大可办**总数** `total_count`；
3. 再按事项顺序取**最小安排向量** `vector`（逐项比较，任何安排 < 未安排 `None`；
   安排间按复核人元组、再按时段升序）。

未安排事项在 `reasons` 中给出真正缺少的触发条件或资源，按序判定：

- 无合格人选 → 「缺少具备专业「X」的合格复核人」（附每人被排除的原因）；
- 高等级合格人全在同一直属组 → 「缺少独立来源组合」；
- 无候选时段 → 「缺少检查时段」；
- 人选/时段被已安排事项占用 → 「检查时段席位冲突」或「培训补足额度冲突」，
  并点名占用者与被占用的事项。

## 核对函数与反例

`check(problem, arrangement)` 返回违规说明列表（空 = 合法），覆盖：主查员复查同事项、
直属组同事越权复核（含培训与观察权重合）、自己执行的培训、培训双计、高等级非独立来源、
复核人数不符、候选外时段、席位碰撞、未知事项/人员。反例夹具见
`build_counterexample_problem()` 及 `test_auditspread.py::CounterexampleTest`。

## 运行

```
python auditspread.py            # 小 oracle 演示（3 事项）
python -m unittest test_auditspread -v
```
