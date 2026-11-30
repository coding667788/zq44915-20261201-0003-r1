"""auditspread — 检查清单二线复核覆盖排程.

为虚构内部检查事项挑选第二线复查组合。仅用 Python 3.12 标准库,
全部数据为内存合成数据, 单进程同步执行。

裁决规则概要(详见 RULES.md):
  1. 复核人须具备事项所需专业, 或凭一个已完成且非本人执行的培训补足。
  2. 上一轮主查员不得复查同事项。
  3. 主查员直属组(组名与地点都相同)同事仅具特定阶段观察权, 培训不改变此身份。
  4. 同组名异地点不算同一直属组, 可正常复核并构成独立来源。
  5. 培训补足在同一安排中至多计用于一个事项。
  6. 高等级事项须两名来自不同直属组的复核人(独立来源组合)。
  7. 共享同一检查时段的事项不得双重指派同一人(席位碰撞)。

目标序: 最大可办高等级数 -> 最大可办总数 -> 按事项顺序最小的安排向量。
规模上限: 6 事项 / 7 人 / 8 时段候选。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations

MAX_ITEMS = 6
MAX_PEOPLE = 7
MAX_SLOTS = 8

HIGH = "high"
NORMAL = "normal"


# ---------------------------------------------------------------- 数据模型

@dataclass(frozen=True)
class Person:
    pid: str
    name: str
    expertise: frozenset          # 直接具备的专业
    group: tuple                  # (组名, 地点); 两者皆同才算同一直属组
    received: frozenset = frozenset()   # 已完成的培训 id
    delivered: frozenset = frozenset()  # 本人执行(讲授)的培训 id


@dataclass(frozen=True)
class Training:
    tid: str
    grants: str                   # 完成该培训可补足的专业


@dataclass(frozen=True)
class Item:
    iid: str
    grade: str                    # "high" | "normal"
    requires: str                 # 所需专业
    stage: str                    # 当前阶段
    lead: str                     # 上一轮主查员 pid
    slots: tuple                  # 候选检查时段


@dataclass(frozen=True)
class Problem:
    people: tuple
    trainings: tuple
    items: tuple
    observe_stages: frozenset     # 主查员直属组同事可观察的阶段


@dataclass
class SolveResult:
    problem: Problem
    vector: tuple                 # 按事项顺序; 元素为 (复核人元组, 时段) 或 None
    high_count: int               # 最大可办高等级数
    total_count: int              # 最大可办总数
    reasons: dict                 # 未安排事项 iid -> 缺失的触发条件/资源
    observers: dict               # 事项 iid -> 观察权人名单(信息性)

    def arrangement(self):
        """转 {iid: (复核人元组, 时段)} 形式, 供 check() 核对。"""
        return {it.iid: self.vector[k]
                for k, it in enumerate(self.problem.items)
                if self.vector[k] is not None}


# ---------------------------------------------------------------- 基础判定

def _people_by_id(problem):
    return {p.pid: p for p in problem.people}


def _items_by_id(problem):
    return {i.iid: i for i in problem.items}


def _granting(problem, skill):
    return {t.tid for t in problem.trainings if t.grants == skill}


def qualification(problem, item, person):
    """专业资格: 'direct' | 'training' | None (不看主查员/同组限制)。

    培训补足要求: 已完成该培训, 且该培训不是本人执行的
    (不得复核自己执行的培训)。
    """
    if item.requires in person.expertise:
        return "direct"
    usable = (person.received - person.delivered) & _granting(problem, item.requires)
    return "training" if usable else None


def reviewer_status(problem, item, person, people=None):
    """返回 (可否复核, 资格方式, 排除原因)。"""
    people = people or _people_by_id(problem)
    if person.pid == item.lead:
        return False, None, "上一轮主查员不得复查同事项"
    lead = people.get(item.lead)
    if lead is not None and person.group == lead.group:
        return False, None, "主查员直属组同事(同组名且同地点)仅具特定阶段观察权"
    mode = qualification(problem, item, person)
    if mode is None:
        return False, None, f"不具备专业「{item.requires}」且无可计培训"
    return True, mode, None


def observers(problem, item):
    """观察权人: 主查员直属组同事, 且事项阶段在可观察阶段内。"""
    if item.stage not in problem.observe_stages:
        return ()
    people = _people_by_id(problem)
    lead = people.get(item.lead)
    if lead is None:
        return ()
    return tuple(p.pid for p in problem.people
                 if p.pid != item.lead and p.group == lead.group)


# ---------------------------------------------------------------- 求解

def _validate(problem):
    if len(problem.items) > MAX_ITEMS:
        raise ValueError(f"事项数 {len(problem.items)} 超过上限 {MAX_ITEMS}")
    if len(problem.people) > MAX_PEOPLE:
        raise ValueError(f"人数 {len(problem.people)} 超过上限 {MAX_PEOPLE}")
    slots = {s for it in problem.items for s in it.slots}
    if len(slots) > MAX_SLOTS:
        raise ValueError(f"时段候选数 {len(slots)} 超过上限 {MAX_SLOTS}")
    pids = [p.pid for p in problem.people]
    if len(set(pids)) != len(pids):
        raise ValueError("人员 pid 重复")
    iids = [i.iid for i in problem.items]
    if len(set(iids)) != len(iids):
        raise ValueError("事项 iid 重复")
    for it in problem.items:
        if it.grade not in (HIGH, NORMAL):
            raise ValueError(f"事项 {it.iid} 等级非法: {it.grade}")
        if it.lead not in set(pids):
            raise ValueError(f"事项 {it.iid} 的主查员 {it.lead} 不存在")


def _eligible_combos(problem, item, elig, people):
    """由合格人选 (pid, mode) 列表生成复核组合 (reviewers, trainers)。"""
    if item.grade == HIGH:
        out = []
        for (a, ma), (b, mb) in combinations(elig, 2):
            if people[a].group == people[b].group:
                continue                      # 高等级须独立来源组合
            reviewers = tuple(sorted((a, b)))
            mode_of = {a: ma, b: mb}
            trainers = tuple(r for r in reviewers if mode_of[r] == "training")
            out.append((reviewers, trainers))
        return out
    return [((a,), (a,) if ma == "training" else ()) for a, ma in elig]


def _item_options(problem, item, people):
    """该事项的全部安排选项 (复核人元组, 时段, 计培训人元组), 升序。"""
    elig = []
    for p in problem.people:
        ok, mode, _ = reviewer_status(problem, item, p, people)
        if ok:
            elig.append((p.pid, mode))
    options = []
    for reviewers, trainers in _eligible_combos(problem, item, elig, people):
        for slot in item.slots:
            options.append((reviewers, slot, trainers))
    options.sort(key=lambda o: (o[0], o[1]))
    return options


def solve(problem):
    """目标序: 最大高等级数 -> 最大总数 -> 按序最小安排向量。"""
    _validate(problem)
    items = list(problem.items)
    n = len(items)
    people = _people_by_id(problem)
    opts = [_item_options(problem, it, people) for it in items]
    is_high = [1 if it.grade == HIGH else 0 for it in items]
    rem_high = [0] * (n + 1)
    for i in range(n - 1, -1, -1):
        rem_high[i] = rem_high[i + 1] + is_high[i]

    used = {p.pid: set() for p in problem.people}   # pid -> 已占用时段
    trained = set()                                  # 已计培训补足的 pid

    def fits(opt):
        reviewers, slot, trainers = opt
        return (all(slot not in used[r] for r in reviewers)
                and all(t not in trained for t in trainers))

    def apply(opt):
        reviewers, slot, trainers = opt
        for r in reviewers:
            used[r].add(slot)
        trained.update(trainers)

    def undo(opt):
        reviewers, slot, trainers = opt
        for r in reviewers:
            used[r].discard(slot)
        for t in trainers:
            trained.discard(t)

    # 第一遍: 求最大 (高等级数, 总数)
    best = [-1, -1]

    def dfs(i, hi, tot):
        if hi + rem_high[i] < best[0]:
            return
        if hi + rem_high[i] == best[0] and tot + (n - i) <= best[1]:
            return
        if i == n:
            best[0], best[1] = hi, tot
            return
        dfs(i + 1, hi, tot)
        for opt in opts[i]:
            if fits(opt):
                apply(opt)
                dfs(i + 1, hi + is_high[i], tot + 1)
                undo(opt)

    dfs(0, 0, 0)
    H, T = best

    # 第二遍: 在 (H, T) 约束下逐项取最小可行选项, 得按序最小向量
    def completable(i, hi, tot):
        if hi + rem_high[i] < H or tot + (n - i) < T:
            return False
        if i == n:
            return True
        if completable(i + 1, hi, tot):
            return True
        for opt in opts[i]:
            if fits(opt):
                apply(opt)
                ok = completable(i + 1, hi + is_high[i], tot + 1)
                undo(opt)
                if ok:
                    return True
        return False

    vector = []
    hi = tot = 0
    for i in range(n):
        chosen = None
        for opt in opts[i]:                 # 选项升序; 都不成就留 None(最大)
            if not fits(opt):
                continue
            apply(opt)
            if completable(i + 1, hi + is_high[i], tot + 1):
                chosen = opt
                hi += is_high[i]
                tot += 1
                break
            undo(opt)
        vector.append(None if chosen is None else (chosen[0], chosen[1]))

    arrangement = {items[i].iid: vector[i]
                   for i in range(n) if vector[i] is not None}
    reasons = {items[i].iid: explain_unscheduled(problem, items[i], arrangement)
               for i in range(n) if vector[i] is None}
    obs = {it.iid: observers(problem, it) for it in items}
    return SolveResult(problem, tuple(vector), H, T, reasons, obs)


# ---------------------------------------------------------------- 未安排理由

def explain_unscheduled(problem, item, arrangement):
    """说明未安排事项真正缺少哪种触发条件或资源。"""
    people = _people_by_id(problem)
    elig, excluded = [], []
    for p in problem.people:
        ok, mode, why = reviewer_status(problem, item, p, people)
        if ok:
            elig.append((p.pid, mode))
        else:
            excluded.append((p.pid, why))

    if not elig:
        detail = "；".join(f"{pid}: {why}" for pid, why in excluded)
        return f"缺少具备专业「{item.requires}」的合格复核人（{detail}）"
    if item.grade == HIGH:
        groups = {}
        for pid, _ in elig:
            groups.setdefault(people[pid].group, []).append(pid)
        if len(groups) < 2:
            g, pids = next(iter(groups.items()))
            return (f"缺少独立来源组合: 合格复核人 {pids} 均来自同一直属组 "
                    f"{g}, 高等级事项要求两名来自不同直属组的复核人")
    if not item.slots:
        return "缺少检查时段: 该事项没有任何候选时段"

    items_by_id = _items_by_id(problem)
    occupied = {}     # (pid, slot) -> 占用它的 iid
    busy_train = {}   # pid -> 已计用其培训的 iid
    for iid, (reviewers, slot) in arrangement.items():
        it2 = items_by_id[iid]
        for r in reviewers:
            occupied[(r, slot)] = iid
            if qualification(problem, it2, people[r]) == "training":
                busy_train[r] = iid

    seat_blocks, train_blocks = {}, {}
    for slot in item.slots:
        for reviewers, trainers in _eligible_combos(problem, item, elig, people):
            ok = True
            for r in reviewers:
                if (r, slot) in occupied:
                    seat_blocks[(r, slot)] = occupied[(r, slot)]
                    ok = False
            for t in trainers:
                if t in busy_train:
                    train_blocks[t] = busy_train[t]
                    ok = False
            if ok:
                return "存在可行人选与时段却未安排（与最优解矛盾, 请复核输入）"
    parts = []
    if seat_blocks:
        detail = "；".join(f"{pid} 在时段 {slot} 已复核 {iid}"
                           for (pid, slot), iid in sorted(seat_blocks.items()))
        parts.append(f"检查时段席位冲突（{detail}）")
    if train_blocks:
        detail = "；".join(f"{pid} 的培训补足已计用于 {iid}"
                           for pid, iid in sorted(train_blocks.items()))
        parts.append(f"培训补足额度冲突（{detail}）")
    return "；".join(parts) if parts else "缺少未知资源"


# ---------------------------------------------------------------- 核对函数

def check(problem, arrangement):
    """核对 {iid: (复核人元组, 时段)}, 返回违规说明列表; 空列表为合法。"""
    people = _people_by_id(problem)
    items = _items_by_id(problem)
    bad = []

    for iid, asn in arrangement.items():
        if iid not in items:
            bad.append(f"未知事项 {iid}")
            continue
        reviewers, slot = asn
        it = items[iid]
        if slot not in it.slots:
            bad.append(f"事项 {iid} 被指到候选外时段 {slot}")
        need = 2 if it.grade == HIGH else 1
        if len(reviewers) != need:
            bad.append(f"事项 {iid}（{it.grade}）需 {need} 名复核人, 实际 "
                       f"{len(reviewers)} 名")
        if len(set(reviewers)) != len(reviewers):
            bad.append(f"事项 {iid} 复核人重复")
        lead = people.get(it.lead)
        for pid in reviewers:
            p = people.get(pid)
            if p is None:
                bad.append(f"事项 {iid} 的复核人 {pid} 不存在")
                continue
            if pid == it.lead:
                bad.append(f"{pid} 是事项 {iid} 的上一轮主查员, 不得复查同事项")
            elif lead is not None and p.group == lead.group:
                note = ("；其培训只能支撑观察, 不能折算为复核资格"
                        if qualification(problem, it, p) else "")
                bad.append(f"{pid} 与事项 {iid} 主查员 {it.lead} 同一直属组 "
                           f"{p.group}, 仅具观察权{note}")
            q = qualification(problem, it, p)
            if q is None:
                grants = _granting(problem, it.requires)
                if p.received & p.delivered & grants:
                    bad.append(f"{pid} 不得复核自己执行的培训（事项 {iid}）")
                else:
                    bad.append(f"{pid} 不具备事项 {iid} 所需专业"
                               f"「{it.requires}」且无可计培训")
        if (it.grade == HIGH and len(reviewers) == 2
                and all(r in people for r in reviewers)):
            if people[reviewers[0]].group == people[reviewers[1]].group:
                bad.append(f"高等级事项 {iid} 要求独立来源组合, 两名复核人同组 "
                           f"{people[reviewers[0]].group}")

    seat = {}
    for iid, asn in arrangement.items():
        if iid not in items:
            continue
        reviewers, slot = asn
        for pid in reviewers:
            key = (pid, slot)
            if key in seat:
                bad.append(f"席位碰撞: {pid} 在时段 {slot} 同时被指派到事项 "
                           f"{seat[key]} 与 {iid}")
            else:
                seat[key] = iid

    train_use = {}
    for iid, asn in arrangement.items():
        if iid not in items:
            continue
        reviewers, _ = asn
        it = items[iid]
        for pid in reviewers:
            p = people.get(pid)
            if p and qualification(problem, it, p) == "training":
                train_use.setdefault(pid, []).append(iid)
    for pid, iids in train_use.items():
        if len(iids) > 1:
            bad.append(f"{pid} 的培训补足不得同时在两个事项计用"
                       f"（{', '.join(iids)}）")
    return bad


# ---------------------------------------------------------------- 内存 fixture

def build_oracle():
    """小 oracle: 3 事项, 手工可推算的最优解。

    A1(高, acct, 主查 P1) 只能由 P4(一组/上海, 同组名异地点) 与 P5 组成
    独立来源组合; A2(it, 主查 P2) 由 P3 凭培训 T1 补足; A3(acct, 主查 P4)
    由 P1 复核。最优: 高等级 1, 总数 3。
    """
    people = (
        Person("P1", "甲", frozenset({"acct"}), ("一组", "北京")),
        Person("P2", "乙", frozenset({"it"}), ("一组", "北京")),
        Person("P3", "丙", frozenset(), ("二组", "北京"),
               received=frozenset({"T1"})),
        Person("P4", "丁", frozenset({"acct"}), ("一组", "上海")),
        Person("P5", "戊", frozenset({"acct", "it"}), ("三组", "北京")),
    )
    trainings = (Training("T1", "it"),)
    items = (
        Item("A1", HIGH, "acct", "fieldwork", "P1", (1, 2)),
        Item("A2", NORMAL, "it", "fieldwork", "P2", (1,)),
        Item("A3", NORMAL, "acct", "fieldwork", "P4", (2,)),
    )
    return Problem(people, trainings, items, frozenset({"fieldwork"}))


def build_full_house():
    """上限规模: 6 事项 / 7 人, 全部可办。"""
    people = (
        Person("P1", "甲", frozenset({"acct"}), ("一组", "北京")),
        Person("P2", "乙", frozenset({"it"}), ("一组", "北京")),
        Person("P3", "丙", frozenset(), ("二组", "北京"),
               received=frozenset({"T1"})),
        Person("P4", "丁", frozenset({"acct"}), ("一组", "上海")),
        Person("P5", "戊", frozenset({"acct", "it"}), ("三组", "北京")),
        Person("P6", "己", frozenset({"acct"}), ("四组", "北京")),
        Person("P7", "庚", frozenset({"it"}), ("五组", "北京")),
    )
    trainings = (Training("T1", "it"),)
    items = (
        Item("B1", HIGH, "acct", "fieldwork", "P1", (1, 2)),
        Item("B2", NORMAL, "it", "fieldwork", "P2", (1,)),
        Item("B3", NORMAL, "acct", "fieldwork", "P4", (2,)),
        Item("B4", NORMAL, "it", "fieldwork", "P3", (3,)),
        Item("B5", NORMAL, "acct", "fieldwork", "P5", (3,)),
        Item("B6", NORMAL, "it", "fieldwork", "P7", (2,)),
    )
    return Problem(people, trainings, items, frozenset({"fieldwork"}))


def build_seat_reason():
    """3 事项争 1 个时段、仅 2 名合格人 -> 1 件因席位冲突办不了。"""
    people = (
        Person("P1", "甲", frozenset({"acct"}), ("一组", "北京")),
        Person("P2", "乙", frozenset({"acct"}), ("二组", "北京")),
        Person("P3", "丙", frozenset({"acct"}), ("三组", "北京")),
    )
    items = tuple(Item(f"X{k}", NORMAL, "acct", "fieldwork", "P1", (1,))
                  for k in (1, 2, 3))
    return Problem(people, (), items, frozenset())


def build_training_reason():
    """唯一合格人仅凭培训补足, 培训只能计一个事项。"""
    people = (
        Person("P1", "甲", frozenset({"acct"}), ("一组", "北京")),
        Person("P4", "丁", frozenset(), ("四组", "北京"),
               received=frozenset({"TA"})),
    )
    trainings = (Training("TA", "acct"),)
    items = (
        Item("Y1", NORMAL, "acct", "fieldwork", "P1", (1,)),
        Item("Y2", NORMAL, "acct", "fieldwork", "P1", (2,)),
    )
    return Problem(people, trainings, items, frozenset())


def build_expertise_reason():
    """无人具备所需专业 -> 缺合格复核人。"""
    people = (
        Person("P1", "甲", frozenset({"acct"}), ("一组", "北京")),
        Person("P2", "乙", frozenset({"it"}), ("一组", "北京")),
        Person("P3", "丙", frozenset({"acct"}), ("三组", "北京")),
    )
    items = (Item("Z1", NORMAL, "tax", "fieldwork", "P1", (1,)),)
    return Problem(people, (), items, frozenset())


def build_independence_reason():
    """合格人全在同一直属组 -> 高等级缺独立来源组合。"""
    people = (
        Person("P1", "甲", frozenset({"acct"}), ("一组", "北京")),
        Person("P2", "乙", frozenset({"acct"}), ("二组", "北京")),
        Person("P3", "丙", frozenset({"acct"}), ("二组", "北京")),
    )
    items = (Item("W1", HIGH, "acct", "fieldwork", "P1", (1, 2)),)
    return Problem(people, (), items, frozenset())


def build_counterexample_problem():
    """反例共用场景: 覆盖培训与观察权重合、席位碰撞、同组名异地点等。"""
    people = (
        Person("P1", "甲", frozenset({"it"}), ("一组", "北京")),
        Person("P2", "乙", frozenset(), ("一组", "北京"),
               received=frozenset({"TIT"})),                 # 同组+培训
        Person("P3", "丙", frozenset({"it"}), ("二组", "北京")),
        Person("P4", "丁", frozenset({"it"}), ("一组", "上海")),  # 同组名异地点
        Person("P5", "戊", frozenset(), ("三组", "北京"),
               received=frozenset({"TIT"}), delivered=frozenset({"TIT"})),
        Person("P6", "己", frozenset(), ("四组", "北京"),
               received=frozenset({"TIT"})),
        Person("P7", "庚", frozenset({"it"}), ("二组", "北京")),
    )
    trainings = (Training("TIT", "it"),)
    items = (
        Item("C1", NORMAL, "it", "fieldwork", "P1", (1,)),
        Item("C2", NORMAL, "it", "fieldwork", "P1", (1, 2)),
        Item("C3", HIGH, "it", "fieldwork", "P1", (3,)),
    )
    return Problem(people, trainings, items, frozenset({"fieldwork"}))


# ---------------------------------------------------------------- 演示

if __name__ == "__main__":
    prob = build_oracle()
    res = solve(prob)
    print("最大可办高等级:", res.high_count)
    print("最大可办总数:", res.total_count)
    for it, asn in zip(prob.items, res.vector):
        if asn is None:
            print(f"  {it.iid}: 未安排 — {res.reasons[it.iid]}")
        else:
            print(f"  {it.iid}: 复核人 {asn[0]} @ 时段 {asn[1]}"
                  f"（观察权人 {res.observers[it.iid] or '无'}）")
    print("核对:", check(prob, res.arrangement()) or "合法")
