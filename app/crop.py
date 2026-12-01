"""缩印裁边核查的核心算法。

业务背景
--------
管线图缩印并裁边后，维修员要分清两条挨着的管线有两种依据：

1. **补标管号**：裁边后若两条管的补标管号都完整留下，直接看号即可分清；
   只要有一条的补标被裁掉，就只能回到线型像素串判断。
2. **黑白像素周期**：试印时三种线型（实线 / 虚线 / 点线）各得到一串黑白
   像素周期，长度不超过 128 像素。两条管各截一段等长线段对比，维修员
   每段最多读错 1 个像素（两段合计最多 2 处不一致），两串汉明距离
   ``<= 2`` 即可能看混。两条管的线段都可从自身周期的任意像素处开始。

核心问题
--------
对一对周期 ``pa``、``pb``（按各自周期无限重复的 0/1 序列），求：

- 保证分清所需的最短长度 ``L*``：存在某组起点，使长度为 ``L*`` 的两段
  汉明距离达到 3（超出“每段读错 1 像素”的容错）的最小长度。维修员
  实际只面对一组固定起点，只要该长度下**存在**能看出 3 处差异的错位
  即可，因此不要求所有错位都安全；
- 若 ``L*`` 不存在（两段无限序列在某个错位下完全相同，即互为循环
  移位），标记为“无论留多长都可能看混”；
- 在页面实际可留长度 ``Lmax < L*`` 时仍可能看混，给出能复现混淆的
  两个起点（该长度下汉明距离 <= 2）。

周期归并化简
------------
设 ``g = gcd(len(pa), len(pb))``。起点组合 ``(i, j)`` 的逐位比较序列只由
``(j - i) mod g`` 决定（两个周期分别按自身长度取模，步长同时 +1），
因此 ``pa*pb`` 个起点组合只有 ``g`` 种本质不同的错位周期，每个错位周期
长度为 ``T = lcm(len(pa), len(pb))``。

对某个错位 r：

- 一个 T 块内 0 处不一致 => 两条无限序列是彼此的循环移位 => 永远混淆；
- 否则把环形不一致位置展开成线性序列，求“任意等长窗口都至少含 3 处
  不一致”的最短长度 ``Lc``（取相邻第 1/第 3 个不一致窗口长度的最小值）。

全局 ``L*`` 取所有错位 ``Lc`` 的最小值：最容易看清的那个错位决定了
保证分清所需的最短线段。
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from math import gcd

# 两段各容许读错 1 个像素 => 可容忍的汉明距离上限。
TOLERANCE = 2
# 达到该汉明距离即保证超出容错、必然分清。
SAFE_DISTANCE = TOLERANCE + 1


@dataclass(frozen=True)
class ConfusingStarts:
    """一组可复现混淆的起点（0 基像素下标，各自相对自己的周期）。"""

    start_a: int
    start_b: int
    hamming_distance: int


@dataclass(frozen=True)
class PairAnalysis:
    """一对周期串的分析结果。"""

    always_confusable: bool
    minimum_length: int | None
    confusing_starts: ConfusingStarts | None


def _mismatch_cycle(
    pa: str,
    pb: str,
    shift: int,
    period: int,
) -> list[int]:
    """错位 ``shift`` 下、长度为 ``period`` 的一个完整块内的不一致位置。

    起点规范为 A 从 0 开始、B 从 ``shift`` 开始（二者同相位的错位等价
    于任意起点组合，因为两个序列同步推进）。
    """
    la, lb = len(pa), len(pb)
    return [
        k
        for k in range(period)
        if pa[k % la] != pb[(k + shift) % lb]
    ]


def _guaranteed_length(cycle: list[int], period: int) -> int:
    """求一个错位周期下保证遇到 ``SAFE_DISTANCE`` 处不一致的最短长度。

    把环形错位数组展开成线性扩展序列 ``c[t]``（每块加 ``period``）。
    任意长度为 L 的窗口都至少含 ``SAFE_DISTANCE`` 处不一致时才必然分清。
    恰好只含 3 处不一致的窗口由相邻的第 1 与第 3 个不一致界定，其长度为
    ``c[t+2] - c[t] + 1``（端点都计入）。让**所有**窗口都达标的最短长度
    取这些窗口长度的**最小值**：

        L* = min_t ( c[t+SAFE_DISTANCE-1] - c[t] + 1 )
    """
    q = len(cycle)
    # 复制 4 份：t 最大到 q-1，t+2 最多落在第 3 份。
    ext = [v + t * period for t in range(4) for v in cycle]
    best: int | None = None
    for t in range(q):
        window_len = ext[t + SAFE_DISTANCE - 1] - ext[t] + 1
        if best is None or window_len < best:
            best = window_len
    return best  # type: ignore[return-value]


def _find_confusing_window(
    pa: str,
    pb: str,
    shift: int,
    period: int,
    cycle: list[int],
    length_limit: int,
) -> ConfusingStarts | None:
    """在错位 ``shift`` 下找一段长度不超过 ``length_limit``、汉明距离 <= 2 的窗口。

    返回规范起点 (A 起点 = 窗口起点, B 起点 = 窗口起点 + shift)。
    枚举窗口的起始像素 s（取每个不一致位置之后的位置即可覆盖所有候选），
    用二分在扩展错位数组上数窗口 ``[s, s+length_limit-1]`` 内的不一致数，
    O(q log q)。直接按真实窗口计数，避免滑动窗口指针跳过不一致时漏算。
    """
    q = len(cycle)
    if q == 0:
        # 整条无限序列在该错位下完全相同，取最靠前的规范起点。
        return ConfusingStarts(0, shift % len(pb), 0)

    # 覆盖最多 4 个联合周期块；本函数只在 L* > length_limit 时调用，
    # 而 L* 上界为 3*T（每块至少 1 处不一致），4 块足够容纳候选窗口。
    ext = [v + t * period for t in range(4) for v in cycle]
    limit = ext[-1]

    # 候选起点：0，以及每个不一致位置的下一个像素（窗口内不一致数只在
    # 越过不一致位置时变化，枚举这些点即可找到最优）。
    candidates = [0] + [m + 1 for m in ext if m + 1 <= limit]
    for start in candidates:
        end = start + length_limit - 1
        mismatches = bisect_right(ext, end) - bisect_left(ext, start)
        if mismatches <= TOLERANCE:
            return ConfusingStarts(
                start_a=start % len(pa),
                start_b=(start + shift) % len(pb),
                hamming_distance=mismatches,
            )
    return None


def analyze_pair(
    pa: str,
    pb: str,
    length_limit: int | None = None,
) -> PairAnalysis:
    """分析两个周期串的可区分性。

    参数
    ----
    pa, pb:
        仅含 ``"0"`` / ``"1"`` 的周期串（0=白，1=黑，约定保持一致即可）。
    length_limit:
        页面裁边后最多能留下的线段长度（像素）。给出时，若该长度下仍
        可能看混，顺带返回一组可复现混淆的起点；为 ``None`` 时不查找。
    """
    la, lb = len(pa), len(pb)
    g = gcd(la, lb)
    period = la // g * lb

    # 每个错位各自的“保证分清长度” Lc：该错位下任何窗口都至少含 3 处
    # 不一致的最短长度。维修员实际遇到的起点组合落在某个错位上，只要
    # 存在一个错位在长度 L 内就能看到 3 处差异即可分清，因此全局
    # L* = 所有错位 Lc 的最小值。
    per_shift_cycles: list[list[int]] = []
    best_length: int | None = None
    for shift in range(g):
        cycle = _mismatch_cycle(pa, pb, shift, period)
        if not cycle:
            # 两条无限序列互为循环移位：任何长度都可能完全对上。
            starts = None
            if length_limit is not None:
                starts = ConfusingStarts(0, shift % lb, 0)
            return PairAnalysis(
                always_confusable=True,
                minimum_length=None,
                confusing_starts=starts,
            )
        per_shift_cycles.append(cycle)
        shift_length = _guaranteed_length(cycle, period)
        if best_length is None or shift_length < best_length:
            best_length = shift_length

    confusing: ConfusingStarts | None = None
    if length_limit is not None and best_length > length_limit:
        # 页面可留长度够不到 L*：至少有一个错位仍存在汉明距离 <= 2 的
        # 窗口，按错位顺序找第一个并返回（输出确定）。
        for shift, cycle in enumerate(per_shift_cycles):
            confusing = _find_confusing_window(
                pa, pb, shift, period, cycle, length_limit
            )
            if confusing is not None:
                break

    return PairAnalysis(
        always_confusable=False,
        minimum_length=best_length,
        confusing_starts=confusing,
    )


# --------------------------------------------------------------------------- #
# 页面级核查：把编排结果、裁边信息与周期分析拼起来
# --------------------------------------------------------------------------- #
def check_page(
    pairs: list[tuple[str, str]],
    line_types: dict[str, str],
    patterns: dict[str, str],
    surviving_labels: set[str],
    max_segment_length: int,
) -> list[dict]:
    """逐对给出本页裁边后的核查结论。

    ``pairs`` 中的管号顺序按请求原样保留；返回结构与 ``PairVerdict`` 对齐。
    """
    verdicts: list[dict] = []
    for pipe_a, pipe_b in pairs:
        type_a = line_types[pipe_a]
        type_b = line_types[pipe_b]
        common = {
            "pipe_a": pipe_a,
            "pipe_b": pipe_b,
            "line_type_a": type_a,
            "line_type_b": type_b,
        }

        # 规则一：两条管的补标都完整留下 -> 直接看号分清，与像素无关。
        if pipe_a in surviving_labels and pipe_b in surviving_labels:
            verdicts.append(
                {
                    **common,
                    "basis": "both_labels_survive",
                    "distinguishable": True,
                    "minimum_required_length": None,
                    "always_confusable": False,
                    "confusing_starts": None,
                }
            )
            continue

        # 规则二：至少一条补标被裁（或本就没有补标），回到像素周期判断。
        analysis = analyze_pair(
            patterns[type_a],
            patterns[type_b],
            length_limit=max_segment_length,
        )
        if analysis.always_confusable:
            distinguishable = False
        else:
            # minimum_length 必为整数（非永远混淆分支）
            distinguishable = (
                analysis.minimum_length <= max_segment_length  # type: ignore[operator]
            )

        starts = None
        if analysis.confusing_starts is not None:
            cs = analysis.confusing_starts
            starts = {
                "start_a": cs.start_a,
                "start_b": cs.start_b,
                "hamming_distance": cs.hamming_distance,
            }

        verdicts.append(
            {
                **common,
                "basis": "pattern",
                "distinguishable": distinguishable,
                "minimum_required_length": analysis.minimum_length,
                "always_confusable": analysis.always_confusable,
                "confusing_starts": starts,
            }
        )
    return verdicts

