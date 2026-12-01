"""/api/crop/check 接口层测试（TestClient 走完整校验与判定链路）。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _post(payload):
    return client.post("/api/crop/check", json=payload)


PATTERNS = {
    "solid": "111100",
    "dashed": "1100",
    "dotted": "1000",
}


def _base_payload(**page_overrides):
    page = {
        "diagram_id": "图1",
        "max_segment_length": 12,
        "surviving_labels": [],
        "confused_pairs": [],
    }
    page.update(page_overrides)
    return {
        "pipes": ["P1", "P2", "P3", "P4"],
        "line_types": {
            "P1": "solid",
            "P2": "solid",
            "P3": "dashed",
            "P4": "dotted",
        },
        "line_patterns": dict(PATTERNS),
        "pages": [page],
    }


def test_crop_endpoint_health_and_docs():
    assert client.get("/docs").status_code == 200
    schema = client.get("/openapi.json").json()
    assert "/api/crop/check" in schema["paths"]


def test_both_supplementary_labels_survive():
    """双补标都完整留下：无论像素如何，直接分清。"""
    payload = _base_payload(
        surviving_labels=["P1", "P2"],
        confused_pairs=[{"pipe_a": "P1", "pipe_b": "P2"}],
        max_segment_length=1,  # 线段再短也不影响看号
    )
    body = _post(payload).json()
    verdict = body["pages"][0]["pairs"][0]
    assert verdict["basis"] == "both_labels_survive"
    assert verdict["distinguishable"] is True
    assert verdict["minimum_required_length"] is None
    assert verdict["confusing_starts"] is None
    assert body["pages"][0]["confusable_pair_count"] == 0
    assert body["total_confusable_pairs"] == 0
    assert body["tolerance_per_segment"] == 1


def test_one_supplementary_label_cropped_same_line_type_confusable():
    """裁掉一处补标：同型同周期的两管退回像素判断，永远混淆。"""
    payload = _base_payload(
        surviving_labels=["P1"],  # P2 的补标被裁掉
        confused_pairs=[{"pipe_a": "P1", "pipe_b": "P2"}],
    )
    body = _post(payload).json()
    verdict = body["pages"][0]["pairs"][0]
    assert verdict["basis"] == "pattern"
    assert verdict["always_confusable"] is True
    assert verdict["distinguishable"] is False
    assert verdict["minimum_required_length"] is None
    cs = verdict["confusing_starts"]
    assert cs is not None and cs["hamming_distance"] == 0
    assert body["pages"][0]["confusable_pair_count"] == 1
    assert body["total_confusable_pairs"] == 1


def test_offset_starts_reproduce_confusion():
    """错开起点场景：互为循环移位的两串在错位起点下完全对上。

    "10" 与 "01" 是同一点线型周期的两种相位，起点错开 1 像素即逐位相同。
    """
    payload = {
        "pipes": ["A", "B"],
        "line_types": {"A": "dotted", "B": "dotted"},
        "line_patterns": {**PATTERNS, "dotted": "10"},
        "pages": [
            {
                "diagram_id": "页X",
                "max_segment_length": 10,
                "surviving_labels": [],
                "confused_pairs": [{"pipe_a": "A", "pipe_b": "B"}],
            }
        ],
    }
    body = _post(payload).json()
    verdict = body["pages"][0]["pairs"][0]
    assert verdict["always_confusable"] is True
    cs = verdict["confusing_starts"]
    # 用返回的两个起点实算：截 10 像素汉明距离必须为 0
    pat = "10"
    seg_a = "".join(pat[(cs["start_a"] + k) % 2] for k in range(10))
    seg_b = "".join(pat[(cs["start_b"] + k) % 2] for k in range(10))
    assert seg_a == seg_b


def test_misread_one_pixel_still_judged_distinguishable_at_L_star():
    """读错像素场景：距离 2 可混、距离 3 必分清，L* 是出现 3 处差异的长度。

    pa=0000（全白）、pb=1110，长度 2 时最多 2 处差异（可混），
    L*=3 起任何判定按 L* 与页面长度比较给出。
    """
    payload = {
        "pipes": ["A", "B"],
        "line_types": {"A": "solid", "B": "dashed"},
        "line_patterns": {
            "solid": "0000",
            "dashed": "1110",
            "dotted": "1000",
        },
        "pages": [
            {
                "diagram_id": "页Y",
                "max_segment_length": 2,  # 短于 L*=3 => 仍可能看混
                "surviving_labels": [],
                "confused_pairs": [{"pipe_a": "A", "pipe_b": "B"}],
            },
            {
                "diagram_id": "页Z",
                "max_segment_length": 3,  # 达到 L* => 可分清
                "surviving_labels": [],
                "confused_pairs": [{"pipe_a": "A", "pipe_b": "B"}],
            },
        ],
    }
    body = _post(payload).json()
    short_page, long_page = body["pages"]
    v_short = short_page["pairs"][0]
    v_long = long_page["pairs"][0]
    assert v_short["minimum_required_length"] == 3
    assert v_short["distinguishable"] is False
    assert v_short["confusing_starts"] is not None
    assert v_short["confusing_starts"]["hamming_distance"] <= 2
    assert v_long["distinguishable"] is True
    assert v_long["confusing_starts"] is None
    assert body["total_confusable_pairs"] == 1


def test_different_line_types_pattern_path():
    """不同线型且无补标：走像素周期判断，页面够长即可分清。"""
    payload = _base_payload(
        max_segment_length=12,
        confused_pairs=[{"pipe_a": "P2", "pipe_b": "P3"}],
    )
    body = _post(payload).json()
    verdict = body["pages"][0]["pairs"][0]
    assert verdict["basis"] == "pattern"
    assert verdict["line_type_a"] == "solid"
    assert verdict["line_type_b"] == "dashed"
    assert verdict["always_confusable"] is False
    assert isinstance(verdict["minimum_required_length"], int)
    assert verdict["minimum_required_length"] <= 12
    assert verdict["distinguishable"] is True


def test_validation_rejects_bad_pattern_and_refs():
    # 周期串含非法字符
    bad_char = _base_payload()
    bad_char["line_patterns"]["solid"] = "10x1"
    assert _post(bad_char).status_code == 422

    # 周期串超过 128 像素
    too_long = _base_payload()
    too_long["line_patterns"]["solid"] = "1" * 129
    assert _post(too_long).status_code == 422

    # 空周期串
    empty = _base_payload()
    empty["line_patterns"]["solid"] = ""
    assert _post(empty).status_code == 422

    # 编排结果缺少管线线型
    missing_type = _base_payload()
    del missing_type["line_types"]["P1"]
    assert _post(missing_type).status_code == 422

    # surviving_labels 引用未知管线
    bad_ref = _base_payload(surviving_labels=["PX"])
    assert _post(bad_ref).status_code == 422

    # 负的最大线段长度
    bad_len = _base_payload(max_segment_length=-1)
    assert _post(bad_len).status_code == 422

    # 重复线对
    dup = _base_payload(
        confused_pairs=[
            {"pipe_a": "P1", "pipe_b": "P2"},
            {"pipe_a": "P2", "pipe_b": "P1"},
        ]
    )
    assert _post(dup).status_code == 422


def test_surviving_labels_echoed_dedup_sorted_and_counts():
    payload = _base_payload(
        surviving_labels=["P3", "P1", "P2"],
        confused_pairs=[
            {"pipe_a": "P1", "pipe_b": "P2"},
            {"pipe_a": "P3", "pipe_b": "P4"},
        ],
    )
    body = _post(payload).json()
    page = body["pages"][0]
    # 回显去重排序
    assert page["surviving_labels"] == ["P1", "P2", "P3"]
    # 第一对双补标都在 => 分清；第二对无补标走像素判断
    assert page["pairs"][0]["basis"] == "both_labels_survive"
    assert page["pairs"][1]["basis"] == "pattern"
    assert page["confusable_pair_count"] == sum(
        1 for v in page["pairs"] if not v["distinguishable"]
    )
