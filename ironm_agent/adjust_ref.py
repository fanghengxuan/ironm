"""调整的参考数（spec [2026-10-23] §334）：代码按看得到的数据算一个参考，模型拿主意时用。

模型定方向、也可以定幅度，但"减多少、加多少"有代码算的参考：
- 训练负荷：每次 = 感受分 × 分钟（sRPE，Foster 2001）；四周里有一次没记感受或时长，就全部按完成的组数算。
  最近 7 天的总量和前四周的周均比（急慢性负荷比，Gabbett 2016；作为"最近练得比平时多多少"的事实，
  它和受伤的关系有争议，不当成风险判断）。也按部位分（组数）。
- 参考成数：昨晚睡眠、近 3 天静息心率比本人平时、负荷比，几个信号轻重一起看，给一个区间。
- 参考热量调整量：按记录估的实际每周体重变化和目标速度的差，换成每天的千卡。

阈值都是经验（写在常量旁）；模型可以不按参考，但要写原因（系统记下偏离了多少，§334 需求 3）。
只给事实和区间，不替模型决定。
"""

from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from ironm_agent.training import PlanItem, SetDone, WorkoutLog

Point = tuple[date, float]

# ---- 训练负荷（§334 需求 2）----------------------------------------------------------------------

ACUTE_DAYS, CHRONIC_DAYS = 7, 28
MIN_HISTORY_DAYS = 21  # 最早一次训练离今天不到这么多天：前四周的周均不可信，不算比值


def session_load(log: WorkoutLog) -> float | None:
    """一次训练的负荷：感受分 × 分钟（sRPE）；没记的返回 None。"""
    if log.done and log.rpe and log.minutes:
        return float(log.rpe * log.minutes)
    return None


def _sets(log: WorkoutLog) -> int:
    if not log.done:
        return 0
    return sum(it.counted() for it in log.items)


@dataclass(frozen=True)
class Load:
    ratio: float  # 最近 7 天 ÷ 前四周的周均
    acute: float
    chronic_week: float
    unit: str  # "感受分×分钟" 或 "组"

    def line(self) -> str:
        return (f"训练量：最近 7 天 {self.acute:.0f} {self.unit}，前四周平均每周 {self.chronic_week:.0f} {self.unit}，"
                f"是平时的 {self.ratio:.1f} 倍")  # fmt: skip


def load_ratio(logs: Sequence[WorkoutLog], today: date) -> Load | None:
    """最近 7 天的训练量和前四周（含这 7 天）周均的比。记了感受和时长的次数够多就用 sRPE，否则用组数。"""
    done = [x for x in logs if x.done and 0 <= (today - x.day).days < CHRONIC_DAYS]
    if not done or (today - min(x.day for x in done)).days < MIN_HISTORY_DAYS:
        return None
    # 四周里每次都记了感受和时长才按感受分×分钟算；混着算时没记的那几次会按 0 算（12-02 审查）
    use_rpe = all(session_load(x) is not None for x in done)

    def size(x: WorkoutLog) -> float:
        return (session_load(x) or 0.0) if use_rpe else float(_sets(x))

    acute = sum(size(x) for x in done if (today - x.day).days < ACUTE_DAYS)
    chronic = sum(size(x) for x in done) / (CHRONIC_DAYS / ACUTE_DAYS)
    if chronic <= 0:
        return None
    return Load(acute / chronic, acute, chronic, "感受分×分钟" if use_rpe else "组")


def part_lines(logs: Sequence[WorkoutLog], today: date, top: int = 3) -> list[str]:
    """按部位：最近 7 天的组数和前四周周均，只列比平时多出 30% 以上的部位（经验）。"""
    from ironm_agent.protools.movement import find

    def by_part(days: int) -> Counter[str]:
        out: Counter[str] = Counter()
        for log in logs:
            if not log.done or not 0 <= (today - log.day).days < days:
                continue
            for it in log.items:
                m = find(it.exercise)
                if m is not None and m.exercise.part not in ("有氧", "拉伸放松"):
                    out[m.exercise.part] += it.counted()
        return out

    # 只看四周内的：中断很久刚恢复的，四周里只有这几天，不能拿很久以前的第一次当历史够长（12-02 审查）
    done = [x.day for x in logs if x.done and 0 <= (today - x.day).days < CHRONIC_DAYS]
    if not done or (today - min(done)).days < MIN_HISTORY_DAYS:
        return []
    acute, month = by_part(ACUTE_DAYS), by_part(CHRONIC_DAYS)
    rows = []
    for part, n in acute.items():
        week = month[part] / (CHRONIC_DAYS / ACUTE_DAYS)
        if week > 0 and n / week >= PART_HIGH:
            rows.append((n / week, f"{part} 最近 7 天 {n} 组，前四周平均每周 {week:.0f} 组"))
    return [x for _, x in sorted(rows, reverse=True)[:top]]


PART_HIGH = 1.3

# ---- 参考成数（§334 需求 3）--------------------------------------------------------------------

SLEEP_STRONG, SLEEP_MILD = 5.0, 6.0  # 昨晚少于这么多小时（经验；成年人建议 7 小时以上〔K07〕）
HR_STRONG, HR_MILD = 6.0, 3.0  # 近 3 天静息心率比本人平时高这么多次/分（经验）
LOAD_STRONG, LOAD_MILD = 1.5, 1.3  # 最近 7 天训练量是平时的几倍（经验；Gabbett 2016 的"甜区"0.8–1.3）
RANGE_MILD = (0.8, 0.9)
RANGE_STRONG = (0.6, 0.7)


@dataclass(frozen=True)
class Reference:
    low: float
    high: float
    why: tuple[str, ...]
    rest: bool = False

    def line(self) -> str:
        if self.rest:
            return "参考（代码按上面几项算的，经验）：今天休息（" + "；".join(self.why) + "）"
        return (f"参考成数（代码按上面几项算的，经验；不按它要写原因）：今天按 {self.low * 10:.0f}–{self.high * 10:.0f} 成"
                f"（{'；'.join(self.why)}）")  # fmt: skip

    def off(self, ratio: float) -> float:
        """选的成数离参考区间多远（在区间里是 0）。"""
        return 0.0 if self.low - 1e-9 <= ratio <= self.high + 1e-9 else round(
            ratio - (self.high if ratio > self.high else self.low), 2)


def _baseline(points: Sequence[Point], today: date) -> float | None:
    old = [v for d, v in points if 7 <= (today - d).days < 67]  # 和档案的"平时"一样：7 天前往回 60 天，不到 14 天不算
    return statistics.fmean(old) if len(old) >= 14 else None


def reference(
    sleep: Sequence[Point], resting_hr: Sequence[Point], logs: Sequence[WorkoutLog], today: date,
    *, sick: bool = False, said_sleep: float | None = None, ill: tuple[str, str] | None = None,
) -> Reference | None:  # fmt: skip
    """几个信号：昨晚睡眠（他说的优先，手环其次）、近 3 天静息心率比平时、训练负荷比。没有信号返回 None。"""
    if sick:
        return Reference(0, 0, ("正在生病",), rest=True)
    # 病刚好（illness.today_mode，§401）：只写事实，按几成由区间给、管家定（§163）
    back = {"ease": "病刚好、好了以后还没练过"}.get(ill[0], ill[1]) if ill is not None else ""
    if ill is not None and ill[0] == "rest":
        return Reference(0, 0, (back,), rest=True)
    strong: list[str] = [back] if back else []
    mild: list[str] = []
    last = [(d, v) for d, v in sorted(sleep) if 0 <= (today - d).days <= 1]
    hours = said_sleep if said_sleep is not None else (last[-1][1] if last else None)
    if hours is not None:
        (strong if hours < SLEEP_STRONG else mild if hours < SLEEP_MILD else []).append(f"昨晚睡 {hours:g} 小时")
    recent = [v for d, v in resting_hr if 0 <= (today - d).days < 3]
    base = _baseline(resting_hr, today)
    if recent and base is not None:
        up = statistics.fmean(recent) - base
        (strong if up >= HR_STRONG else mild if up >= HR_MILD else []).append(f"近 3 天静息心率比平时高 {up:.0f} 次/分")
    load = load_ratio(logs, today)
    if load is not None:
        (strong if load.ratio > LOAD_STRONG else mild if load.ratio > LOAD_MILD else []).append(
            f"最近 7 天训练量是平时的 {load.ratio:.1f} 倍")
    if strong or len(mild) >= 2:
        return Reference(*RANGE_STRONG, tuple(strong + mild))
    if mild:
        return Reference(*RANGE_MILD, tuple(mild))
    return None


# ---- 参考热量调整量（§334 需求 5）-----------------------------------------------------------------

KCAL_PER_KG = 7700  # 每公斤体重约 7700 千卡，粗算（经验，同 diet_adjust）
RATE = {"fat_loss": -0.005, "muscle": 0.0025}  # 每周体重变化占体重的比例（经验：减脂约 0.5%、增肌约 0.25%）
STEP = 50
MAX_STEP = 300  # 单次最多调多少（同 diet_adjust.MAX_STEP）


def kcal_reference(kg_per_week: float, weight: float, goal: str | None) -> tuple[int, str] | None:
    """按实际每周体重变化和目标速度的差，算每天该多吃（正）或少吃（负）多少；差不到 50 千卡返回 0。
    目标不是减脂、增肌的不算。"""
    rate = RATE.get(goal or "")
    if rate is None or weight <= 0:
        return None
    want = weight * rate
    raw = (want - kg_per_week) * KCAL_PER_KG / 7
    # 差不到 50 千卡就是不用调；以前四舍五入到 50，差 26 千卡也写成少吃 50（12-02 审查）
    delta = 0 if abs(raw) < STEP else int(max(-MAX_STEP, min(MAX_STEP, round(raw / STEP) * STEP)))
    why = (f"目标每周 {want:+.2f} 公斤（体重的 {rate * 100:+.2g}%），按记录实际每周 {kg_per_week:+.2f} 公斤")
    return delta, why


def kcal_line(kg_per_week: float, weight: float, goal: str | None) -> str:
    got = kcal_reference(kg_per_week, weight, goal)
    if got is None:
        return ""
    delta, why = got
    say = "不用调" if delta == 0 else f"每天{'多' if delta > 0 else '少'}吃约 {abs(delta)} 千卡"
    return f"参考调整量（代码按实际掉重算的，经验；不按它要写原因）：{say}（{why}）"


# ---- 下次目标：最近两次做没做满（§334 需求 7）-----------------------------------------------------------


def full_twice(item: PlanItem, logs: Sequence[WorkoutLog], *, once: bool = False) -> bool | None:
    """最近两次每组都做到计划次数的上限：True；有一次没做满：False；不到两次或按时间计的：None。
    标了热身、递减的不算（§519）；没标的，计划外多做的组（多比正式组轻）不算：按重量从重到轻（一样重的照做的先后）取计划组数那几组比次数
    （12-02 审查）。once（停练回来还没到原来的重量，§525）：只看最近一次，每组够到计划次数的下限就算。"""
    from ironm_agent.progression import history, rep_range

    rng = rep_range(item.reps)
    hist = history(item.exercise, logs)[: 1 if once else 2]
    if rng is None or len(hist) < (1 if once else 2):
        return None

    def main(sets: Sequence[SetDone]) -> list[SetDone]:
        return sorted(sets, key=lambda s: -(s.weight_kg or 0))[:item.sets]

    return all(len(sets) >= item.sets and all(s.reps >= rng[0 if once else 1] for s in main(sets)) for _, sets in hist)


def full_word(item: PlanItem, logs: Sequence[WorkoutLog]) -> str:
    got = full_twice(item, logs)
    return "" if got is None else "最近两次每组都做满了" if got else "最近两次没都做满"
