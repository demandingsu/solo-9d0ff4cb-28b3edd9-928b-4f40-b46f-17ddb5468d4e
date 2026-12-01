"""API 请求 / 响应模型与输入校验。"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, model_validator

MAX_PIPES = 12
MAX_DIAGRAMS = 100  # 软上限，防止滥用；业务上没有硬性要求。
MAX_PATTERN_PIXELS = 128  # 试印周期串每串至多 128 像素。


def _validate_pixel_pattern(value: str) -> str:
    if not value:
        raise ValueError("线型像素周期不能为空串")
    if len(value) > MAX_PATTERN_PIXELS:
        raise ValueError(
            f"线型像素周期长度 {len(value)} 超过上限 {MAX_PATTERN_PIXELS} 像素"
        )
    if any(ch not in "01" for ch in value):
        raise ValueError("线型像素周期只能由 0（白）和 1（黑）组成")
    return value


class LineType(str, Enum):
    solid = "solid"
    dashed = "dashed"
    dotted = "dotted"


class FixedLineType(BaseModel):
    pipe_id: str = Field(..., min_length=1, description="管线编号")
    line_type: LineType = Field(..., description="已印定的线型，必须照用")


class ConfusedPair(BaseModel):
    pipe_a: str = Field(..., min_length=1, description="易混管线 A 的管号")
    pipe_b: str = Field(..., min_length=1, description="易混管线 B 的管号")


class DiagramInput(BaseModel):
    diagram_id: str = Field(..., min_length=1, description="图纸编号")
    label_capacity: int = Field(
        ..., ge=0, description="本图剩余可补标的管号名额（同管号只占一个）"
    )
    confused_pairs: list[ConfusedPair] = Field(
        default_factory=list, description="本图易混线对"
    )


class PlanRequest(BaseModel):
    pipes: list[str] = Field(
        ...,
        min_length=1,
        max_length=MAX_PIPES,
        description=f"全册管线编号，最多 {MAX_PIPES} 条",
    )
    fixed_line_types: list[FixedLineType] = Field(
        default_factory=list, description="已印定线型，求解时不得改动"
    )
    diagrams: list[DiagramInput] = Field(
        ..., min_length=1, max_length=MAX_DIAGRAMS, description="各图信息"
    )

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "pipes": ["P1", "P2", "P3", "P4"],
                    "fixed_line_types": [
                        {"pipe_id": "P1", "line_type": "solid"}
                    ],
                    "diagrams": [
                        {
                            "diagram_id": "图1",
                            "label_capacity": 1,
                            "confused_pairs": [
                                {"pipe_a": "P1", "pipe_b": "P2"},
                                {"pipe_a": "P2", "pipe_b": "P3"},
                                {"pipe_a": "P3", "pipe_b": "P4"},
                            ],
                        },
                        {
                            "diagram_id": "图2",
                            "label_capacity": 2,
                            "confused_pairs": [
                                {"pipe_a": "P1", "pipe_b": "P4"},
                                {"pipe_a": "P3", "pipe_b": "P4"},
                            ],
                        },
                    ],
                }
            ]
        }
    }

    @model_validator(mode="after")
    def _validate(self) -> "PlanRequest":
        # 管线编号唯一
        if len(set(self.pipes)) != len(self.pipes):
            raise ValueError("pipes 中存在重复管线编号")
        pipe_set = set(self.pipes)

        # 已印定线型：引用合法、不重复
        seen_fixed: set[str] = set()
        for item in self.fixed_line_types:
            if item.pipe_id not in pipe_set:
                raise ValueError(
                    f"fixed_line_types 引用了不存在的管线：{item.pipe_id}"
                )
            if item.pipe_id in seen_fixed:
                raise ValueError(
                    f"管线 {item.pipe_id} 的已印定线型重复提交"
                )
            seen_fixed.add(item.pipe_id)

        # 图编号唯一
        diagram_ids = [d.diagram_id for d in self.diagrams]
        if len(set(diagram_ids)) != len(diagram_ids):
            raise ValueError("diagrams 中存在重复的 diagram_id")

        # 线对引用必须落在全册管线内
        for dia in self.diagrams:
            for pair in dia.confused_pairs:
                if pair.pipe_a not in pipe_set:
                    raise ValueError(
                        f"图 {dia.diagram_id} 的线对引用了不存在的管线："
                        f"{pair.pipe_a}"
                    )
                if pair.pipe_b not in pipe_set:
                    raise ValueError(
                        f"图 {dia.diagram_id} 的线对引用了不存在的管线："
                        f"{pair.pipe_b}"
                    )
                if pair.pipe_a == pair.pipe_b:
                    raise ValueError(
                        f"图 {dia.diagram_id} 的线对不能是同一条管线："
                        f"{pair.pipe_a}"
                    )
        return self


# --------------------------------------------------------------------------- #
# 响应
# --------------------------------------------------------------------------- #
class DiagramDiagnostic(BaseModel):
    diagram_id: str
    label_capacity: int
    minimum_required_labels: int
    over_capacity: bool
    forced_monochromatic_pairs: list[list[str]]


class DiagramPlan(BaseModel):
    diagram_id: str = Field(..., description="图纸编号")
    label_capacity: int = Field(..., description="本图标注名额")
    monochromatic_pairs: list[list[str]] = Field(
        ..., description="本图最终同型、需靠管号区分的易混线对"
    )
    label_pipe_ids: list[str] = Field(
        ..., description="本图需要补标管号的管线（去重后，不超名额）"
    )
    used_labels: int = Field(..., description="实际占用标注名额")
    remaining_capacity: int = Field(..., description="剩余标注名额")


class PlanResponse(BaseModel):
    feasible: bool = Field(..., description="是否存在满足全部约束的方案")
    total_labels: Optional[int] = Field(
        None, description="全册补标管号总数（各图计数之和，已最小化）"
    )
    line_types: Optional[dict[str, str]] = Field(
        None, description="全册线型：管号 -> solid/dashed/dotted"
    )
    line_types_zh: Optional[dict[str, str]] = Field(
        None, description="全册线型中文名：管号 -> 实线/虚线/点线"
    )
    legend: dict[str, str] = Field(
        ..., description="线型代码到中文名的对照（整册统一图例）"
    )
    diagrams: Optional[list[DiagramPlan]] = Field(
        None, description="各图补标清单"
    )
    reasons: Optional[list[str]] = Field(
        None, description="排不成时的原因说明"
    )
    diagnostics: Optional[list[DiagramDiagnostic]] = Field(
        None, description="排不成时各图的局部诊断数据"
    )


# --------------------------------------------------------------------------- #
# 缩印裁边核查
# --------------------------------------------------------------------------- #
class LinePatterns(BaseModel):
    """本次试印得到的三种线型黑白像素周期（0=白，1=黑）。"""

    solid: str = Field(..., description="实线试印周期串，如 111100")
    dashed: str = Field(..., description="虚线试印周期串，如 1100")
    dotted: str = Field(..., description="点线试印周期串，如 1000")

    def as_dict(self) -> dict[str, str]:
        return {
            "solid": self.solid,
            "dashed": self.dashed,
            "dotted": self.dotted,
        }

    def pattern_for(self, line_type: str) -> str:
        return self.as_dict()[line_type]


class CropPageInput(BaseModel):
    """单页（单张图）的裁边信息与待核查的原易混线对。"""

    diagram_id: str = Field(..., min_length=1, description="图纸编号")
    max_segment_length: int = Field(
        ...,
        ge=0,
        description="本页裁边后最多能留下多长的线段（像素）",
    )
    surviving_labels: list[str] = Field(
        default_factory=list,
        description="裁边后补标管号仍完整留下的管线编号（含两条即看清）",
    )
    confused_pairs: list[ConfusedPair] = Field(
        default_factory=list,
        description="本页原易混线对（编排前的原始线对）",
    )


class CropCheckRequest(BaseModel):
    pipes: list[str] = Field(
        ...,
        min_length=1,
        max_length=MAX_PIPES,
        description=f"全册管线编号，最多 {MAX_PIPES} 条",
    )
    line_types: dict[str, LineType] = Field(
        ...,
        description="编排结果：管号 -> 线型（solid/dashed/dotted）"
    )
    line_patterns: LinePatterns = Field(
        ..., description="本次试印三种线型的黑白像素周期"
    )
    pages: list[CropPageInput] = Field(
        ..., min_length=1, max_length=MAX_DIAGRAMS, description="各页裁边信息"
    )

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "pipes": ["P1", "P2", "P3", "P4"],
                    "line_types": {
                        "P1": "solid",
                        "P2": "solid",
                        "P3": "dashed",
                        "P4": "dotted",
                    },
                    "line_patterns": {
                        "solid": "111100",
                        "dashed": "1100",
                        "dotted": "1000",
                    },
                    "pages": [
                        {
                            "diagram_id": "图1",
                            "max_segment_length": 12,
                            "surviving_labels": ["P1"],
                            "confused_pairs": [
                                {"pipe_a": "P1", "pipe_b": "P2"},
                                {"pipe_a": "P2", "pipe_b": "P3"},
                            ],
                        }
                    ],
                }
            ]
        }
    }

    @model_validator(mode="after")
    def _validate(self) -> "CropCheckRequest":
        if len(set(self.pipes)) != len(self.pipes):
            raise ValueError("pipes 中存在重复管线编号")
        pipe_set = set(self.pipes)

        # 编排结果必须给每条管线都定线型，且不能引用未知管线
        if set(self.line_types.keys()) != pipe_set:
            missing = sorted(pipe_set - set(self.line_types.keys()))
            unknown = sorted(set(self.line_types.keys()) - pipe_set)
            detail = []
            if missing:
                detail.append(f"缺少线型编排：{missing}")
            if unknown:
                detail.append(f"编排引用了未知管线：{unknown}")
            raise ValueError("；".join(detail))

        for name, pattern in self.line_patterns.as_dict().items():
            _validate_pixel_pattern(pattern)

        page_ids = [p.diagram_id for p in self.pages]
        if len(set(page_ids)) != len(page_ids):
            raise ValueError("pages 中存在重复的 diagram_id")

        for page in self.pages:
            for pid in page.surviving_labels:
                if pid not in pipe_set:
                    raise ValueError(
                        f"图 {page.diagram_id} 的 surviving_labels 引用了不存在的"
                        f"管线：{pid}"
                    )
            if len(set(page.surviving_labels)) != len(page.surviving_labels):
                raise ValueError(
                    f"图 {page.diagram_id} 的 surviving_labels 存在重复管号"
                )
            seen_pairs: set[tuple[str, str]] = set()
            for pair in page.confused_pairs:
                if pair.pipe_a not in pipe_set or pair.pipe_b not in pipe_set:
                    raise ValueError(
                        f"图 {page.diagram_id} 的线对引用了不存在的管线："
                        f"{pair.pipe_a}/{pair.pipe_b}"
                    )
                if pair.pipe_a == pair.pipe_b:
                    raise ValueError(
                        f"图 {page.diagram_id} 的线对不能是同一条管线："
                        f"{pair.pipe_a}"
                    )
                key = tuple(sorted((pair.pipe_a, pair.pipe_b)))
                if key in seen_pairs:
                    raise ValueError(
                        f"图 {page.diagram_id} 中线对 "
                        f"{pair.pipe_a}/{pair.pipe_b} 重复提交"
                    )
                seen_pairs.add(key)  # type: ignore[arg-type]
        return self


class ConfusingStartsOut(BaseModel):
    start_a: int = Field(
        ..., description="管线 A 的线段起点（相对自身周期的 0 基像素下标）"
    )
    start_b: int = Field(
        ..., description="管线 B 的线段起点（相对自身周期的 0 基像素下标）"
    )
    hamming_distance: int = Field(
        ..., description="该起点组合下两段的实际汉明距离（<=2 即可能看混）"
    )


class PairVerdict(BaseModel):
    pipe_a: str = Field(..., description="易混管线 A 的管号")
    pipe_b: str = Field(..., description="易混管线 B 的管号")
    line_type_a: str = Field(..., description="管线 A 的编排线型")
    line_type_b: str = Field(..., description="管线 B 的编排线型")
    basis: str = Field(
        ...,
        description="判定依据：both_labels_survive（双补标都在）/ pattern（像素周期）",
    )
    distinguishable: bool = Field(..., description="本页条件下能否保证分清")
    minimum_required_length: Optional[int] = Field(
        None,
        description=(
            "保证分清所需的最短线段长度（像素）；双补标都在时为 null；"
            "无论留多长都可能看混时也为 null"
        ),
    )
    always_confusable: bool = Field(
        ..., description="是否无论线段留多长都可能看混（两序列互为循环移位）"
    )
    confusing_starts: Optional[ConfusingStartsOut] = Field(
        None, description="本页仍可能看混时，能复现混淆的两个起点"
    )


class CropPageResult(BaseModel):
    diagram_id: str
    max_segment_length: int = Field(..., description="本页最多可留线段长度（像素）")
    surviving_labels: list[str] = Field(
        ..., description="裁后完整留下补标的管号（回显，已去重排序）"
    )
    pairs: list[PairVerdict] = Field(..., description="逐对核查结论")
    confusable_pair_count: int = Field(..., description="本页仍可能看混的线对数")


class CropCheckResponse(BaseModel):
    line_patterns: dict[str, str] = Field(
        ..., description="本次试印采用的三种线型周期（回显）"
    )
    tolerance_per_segment: int = Field(
        ..., description="每段容许读错的像素数（固定为 1）"
    )
    pages: list[CropPageResult] = Field(..., description="各页核查结果")
    total_confusable_pairs: int = Field(
        ..., description="全部页面中仍可能看混的线对总数"
    )
