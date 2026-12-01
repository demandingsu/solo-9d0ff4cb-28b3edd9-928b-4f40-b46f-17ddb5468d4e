"""裁图核查算法测试：手算场景 + 随机暴力对拍。

暴力参考实现完全按题意模拟：枚举两个周期的全部起点组合，逐像素算汉明
距离，直接求“任何起点下距离都 >= 3”的最小长度；与 app/crop.py 的周期
归并实现逐例对拍。
"""

from __future__ import annotations

import random

import pytest

from app.crop import (
    SAFE_DISTANCE,
    TOLERANCE,
    analyze_pair,
    check_page,
)


# --------------------------------------------------------------------------- #
# 暴力参考实现
# --------------------------------------------------------------------------- #
def _segment(pattern: str, start: int, length: int) -> str:
    n = len(pattern)
    return "".join(pattern[(start + k) % n] for k in range(length))


def _hamming(a: str, b: str) -> int:
    return sum(x != y for x, y in zip(a, b))


def brute_analyze(pa: str, pb: str) -> tuple[bool, int | None]:
    """返回 (是否永远混淆, 保证分清的最短长度)。"""
    from math import gcd

    la, lb = len(pa), len(pb)
    period = la // gcd(la, lb) * lb
    # 一个完整联合周期内若某错位 0 不一致 => 无限序列完全重合 => 永远混淆。
    for i in range(la):
        for j in range(lb):
            if _hamming(_segment(pa, i, period), _segment(pb, j, period)) == 0:
                return True, None

    # 非永远混淆：长度从 1 起逐个试，直到所有起点组合距离都 >= 3。
    length = 1
    while True:
        worst = 0
        for i in range(la):
            sa = _segment(pa, i, length)
            for j in range(lb):
                worst = max(worst, _hamming(sa, _segment(pb, j, length)))
        if worst >= SAFE_DISTANCE:
            return False, length
        length += 1


def brute_confusing_starts(
    pa: str, pb: str, length_limit: int
) -> tuple[int, int, int] | None:
    """暴力找一组在 length_limit 内汉明距离 <= 2 的起点。"""
    for i in range(len(pa)):
        sa = _segment(pa, i, length_limit)
        for j in range(len(pb)):
            d = _hamming(sa, _segment(pb, j, length_limit))
            if d <= TOLERANCE:
                return i, j, d
    return None


# --------------------------------------------------------------------------- #
# 手算场景
# --------------------------------------------------------------------------- #
def test_identical_period_is_always_confusable():
    r = analyze_pair("1100", "1100", length_limit=50)
    assert r.always_confusable is True
    assert r.minimum_length is None
    # 同起点整串完全一致，距离 0
    assert r.confusing_starts is not None
    assert r.confusing_starts.hamming_distance == 0


def test_cyclic_shift_is_always_confusable_with_offset_starts():
    # "10" 与 "01" 互为循环移位：错开一个起点即可完全对上。
    r = analyze_pair("10", "01", length_limit=6)
    assert r.always_confusable is True
    cs = r.confusing_starts
    assert cs is not None
    # 复现：按给出的起点截 6 像素，两串必须逐位相同
    assert _segment("10", cs.start_a, 6) == _segment("01", cs.start_b, 6)


def test_single_mismatch_per_block_needs_three_blocks():
    # 错位 r=0 下每 2 像素 1 处不一致 => 第 3 处不一致落在第 5 个像素 => L*=5
    r = analyze_pair("11", "10")
    assert r.always_confusable is False
    assert r.minimum_length == 5
    # L=4 仍可看混，且能给出起点
    r4 = analyze_pair("11", "10", length_limit=4)
    assert r4.confusing_starts is not None
    cs = r4.confusing_starts
    assert (
        _hamming(
            _segment("11", cs.start_a, 4),
            _segment("10", cs.start_b, 4),
        )
        <= TOLERANCE
    )
    # L=5 已保证分清，不再给混淆起点
    r5 = analyze_pair("11", "10", length_limit=5)
    assert r5.confusing_starts is None


def test_two_mismatches_inside_block():
    # 1100 vs 1000：g=4 共 4 个错位，暴力对拍 L*=3
    r = analyze_pair("1100", "1000", length_limit=2)
    assert r.always_confusable is False
    assert r.minimum_length == 3
    cs = r.confusing_starts
    assert cs is not None
    assert (
        _hamming(
            _segment("1100", cs.start_a, 2),
            _segment("1000", cs.start_b, 2),
        )
        <= TOLERANCE
    )


def test_one_pixel_misread_tolerance_boundary():
    # 两段各容许读错 1 像素 => 距离 2 可混、距离 3 必分清。
    # 构造 pa=0000、pb=1110（g=1，T=4）：块内 3 处不一致。
    r = analyze_pair("0000", "1110")
    assert r.always_confusable is False
    # 起点 0 下长度 3 时距离恰为 3；验证 L* 与暴力一致
    always, brute_l = brute_analyze("0000", "1110")
    assert always is False
    assert r.minimum_length == brute_l
    limited = analyze_pair("0000", "1110", length_limit=2)
    assert limited.confusing_starts is not None
    cs = limited.confusing_starts
    assert (
        _hamming(
            _segment("0000", cs.start_a, 2),
            _segment("1110", cs.start_b, 2),
        )
        <= TOLERANCE
    )


def test_confusing_starts_actually_reproduce_confusion():
    # 任意返回的混淆起点，按 Lmax 截段后汉明距离必须 <= 2。
    rng = random.Random(20261201)
    for _ in range(60):
        la = rng.randint(1, 12)
        lb = rng.randint(1, 12)
        pa = "".join(rng.choice("01") for _ in range(la))
        pb = "".join(rng.choice("01") for _ in range(lb))
        lmax = rng.randint(1, 20)
        r = analyze_pair(pa, pb, length_limit=lmax)
        if r.confusing_starts is None:
            continue
        cs = r.confusing_starts
        d = _hamming(
            _segment(pa, cs.start_a, lmax),
            _segment(pb, cs.start_b, lmax),
        )
        assert d <= TOLERANCE, (pa, pb, lmax, cs)
        assert 0 <= cs.start_a < la and 0 <= cs.start_b < lb


# --------------------------------------------------------------------------- #
# 随机暴力对拍
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("seed", range(40))
def test_random_pairs_match_brute_force(seed):
    rng = random.Random(1000 + seed)
    for _ in range(10):
        la = rng.randint(1, 10)
        lb = rng.randint(1, 10)
        pa = "".join(rng.choice("01") for _ in range(la))
        pb = "".join(rng.choice("01") for _ in range(lb))

        expected_always, expected_l = brute_analyze(pa, pb)
        r = analyze_pair(pa, pb)
        assert r.always_confusable is expected_always
        assert r.minimum_length == expected_l

        for lmax in (1, 3, 7, 25):
            limited = analyze_pair(pa, pb, length_limit=lmax)
            if expected_always or expected_l > lmax:  # type: ignore[operator]
                # 该长度够不到 L*：必须给出可复现混淆的起点，
                # 且按该起点截段的汉明距离确实 <= 2；暴力也必然能找到。
                brute_window = brute_confusing_starts(pa, pb, lmax)
                assert brute_window is not None
                assert limited.confusing_starts is not None
                cs = limited.confusing_starts
                d = _hamming(
                    _segment(pa, cs.start_a, lmax),
                    _segment(pb, cs.start_b, lmax),
                )
                assert d <= TOLERANCE
            else:
                # 长度已达 L*：本页判定可分清，不返回混淆起点。
                # （注意 L* 只保证“存在能看清的起点”，不代表所有起点
                # 都安全，因此这里不要求暴力也找不到窗口。）
                assert limited.confusing_starts is None


def test_max_pattern_length_runs_fast():
    # 两串都顶到 128 像素上限：联合周期最大 128（同长），必须秒回。
    import time

    pa = "10" * 64
    pb = ("1100" * 32)[:128]
    start = time.perf_counter()
    r = analyze_pair(pa, pb, length_limit=300)
    assert time.perf_counter() - start < 2.0
    assert r.always_confusable is False
    assert isinstance(r.minimum_length, int)


# --------------------------------------------------------------------------- #
# 页面级 check_page：补标规则
# --------------------------------------------------------------------------- #
PATTERNS = {"solid": "111100", "dashed": "1100", "dotted": "1000"}
LINE_TYPES = {"P1": "solid", "P2": "solid", "P3": "dashed"}


def test_both_surviving_labels_short_circuits_pattern():
    verdicts = check_page(
        pairs=[("P1", "P2")],
        line_types=LINE_TYPES,
        patterns=PATTERNS,
        surviving_labels={"P1", "P2"},
        max_segment_length=1,
    )
    v = verdicts[0]
    assert v["basis"] == "both_labels_survive"
    assert v["distinguishable"] is True
    assert v["minimum_required_length"] is None
    assert v["always_confusable"] is False


def test_one_label_cropped_falls_back_to_pattern():
    # 同是 solid、周期完全相同 => 像素层面永远混淆；只剩一个补标救不回来。
    verdicts = check_page(
        pairs=[("P1", "P2")],
        line_types=LINE_TYPES,
        patterns=PATTERNS,
        surviving_labels={"P1"},  # P2 的补标被裁掉
        max_segment_length=12,
    )
    v = verdicts[0]
    assert v["basis"] == "pattern"
    assert v["distinguishable"] is False
    assert v["always_confusable"] is True
    assert v["minimum_required_length"] is None
    assert v["confusing_starts"] is not None


def test_no_labels_different_line_types_judged_by_pattern():
    verdicts = check_page(
        pairs=[("P2", "P3")],
        line_types=LINE_TYPES,
        patterns=PATTERNS,
        surviving_labels=set(),
        max_segment_length=12,
    )
    v = verdicts[0]
    assert v["basis"] == "pattern"
    assert v["line_type_a"] == "solid"
    assert v["line_type_b"] == "dashed"
    # solid/dashed 非循环移位，暴力对拍 L*=3；页面可留 12 => 能分清
    assert v["always_confusable"] is False
    assert v["minimum_required_length"] == 3
    assert v["distinguishable"] is True
    assert v["confusing_starts"] is None
