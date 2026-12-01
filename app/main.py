"""FastAPI 图例编排服务入口。"""

from __future__ import annotations

from fastapi import FastAPI

from .crop import check_page
from .models import (
    CropCheckRequest,
    CropCheckResponse,
    CropPageResult,
    PairVerdict,
    PlanRequest,
    PlanResponse,
)
from .solver import (
    CODE_TO_INT,
    LINE_TYPE_CODES,
    LINE_TYPE_ZH,
    LegendSolver,
    build_diagrams,
    diagnose,
)

app = FastAPI(
    title="管网手册图例编排 API",
    version="1.1.0",
    description=(
        "在实线 / 虚线 / 点线三种线型下，为整册管线统一分配线型，"
        "并给出各图最小化的管号补标清单；并提供缩印裁边后的可辨识性核查。\n\n"
        "编排规则：\n"
        "- 同一管线跨图线型一致；已印定线型照用；\n"
        "- 同图内同型的易混线对，两条管线都要补标管号；\n"
        "- 同一管号在一张图只占一个标注名额；\n"
        "- 各图不得超标注名额，全册补标总数最少。\n\n"
        "裁图核查规则：\n"
        "- 两条管的补标管号裁后都完整留下即能分清；\n"
        "- 否则按等长线段的黑白像素周期判断，两段各可从自身周期任意像素"
        "处开始，且各容许读错 1 个像素（汉明距离 ≤2 即可能看混）；\n"
        "- 逐对给出保证分清所需的最短长度；互为循环移位、无论留多长都"
        "可能看混的单独标明，并给出复现混淆的两个起点。"
    ),
)


@app.get("/health", tags=["系统"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post(
    "/api/legend/arrange",
    response_model=PlanResponse,
    tags=["图例编排"],
    summary="编排全册线型并生成各图补标清单",
)
def arrange(req: PlanRequest) -> PlanResponse:
    n = len(req.pipes)
    pipe_index = {pid: i for i, pid in enumerate(req.pipes)}

    fixed: dict[int, int] = {
        pipe_index[item.pipe_id]: CODE_TO_INT[item.line_type.value]
        for item in req.fixed_line_types
    }

    raw_diagrams = [d.model_dump() for d in req.diagrams]
    diagrams = build_diagrams(n, pipe_index, raw_diagrams)

    legend = {code: LINE_TYPE_ZH[color] for color, code in LINE_TYPE_CODES.items()}

    solver = LegendSolver(n, fixed, diagrams)
    solved = solver.solve()

    if solved is None:
        reasons, diagnostics = diagnose(diagrams, fixed, req.pipes)
        return PlanResponse(
            feasible=False,
            legend=legend,
            reasons=reasons,
            diagnostics=diagnostics,
        )

    assignment, label_sets = solved

    line_types = {
        pid: LINE_TYPE_CODES[assignment[i]]
        for i, pid in enumerate(req.pipes)
    }
    line_types_zh = {
        pid: LINE_TYPE_ZH[assignment[i]]
        for i, pid in enumerate(req.pipes)
    }

    diagram_plans = []
    total = 0
    for d, dia in enumerate(diagrams):
        mono = [
            [req.pipes[a], req.pipes[b]]
            for a, b in dia.edges
            if assignment[a] == assignment[b]
        ]
        labels = sorted(label_sets[d], key=lambda i: req.pipes[i])
        label_ids = [req.pipes[i] for i in labels]
        assert len(label_ids) <= dia.capacity, "求解结果超额，逻辑错误"
        total += len(label_ids)
        diagram_plans.append(
            {
                "diagram_id": dia.diagram_id,
                "label_capacity": dia.capacity,
                "monochromatic_pairs": mono,
                "label_pipe_ids": label_ids,
                "used_labels": len(label_ids),
                "remaining_capacity": dia.capacity - len(label_ids),
            }
        )

    assert total == sum(p["used_labels"] for p in diagram_plans)
    return PlanResponse(
        feasible=True,
        total_labels=total,
        line_types=line_types,
        line_types_zh=line_types_zh,
        legend=legend,
        diagrams=diagram_plans,
    )


@app.post(
    "/api/crop/check",
    response_model=CropCheckResponse,
    tags=["裁图核查"],
    summary="缩印裁边后逐对核查相邻管线能否分清",
)
def crop_check(req: CropCheckRequest) -> CropCheckResponse:
    line_types = {pid: lt.value for pid, lt in req.line_types.items()}
    patterns = req.line_patterns.as_dict()

    page_results: list[CropPageResult] = []
    total_confusable = 0
    for page in req.pages:
        surviving = set(page.surviving_labels)
        raw_pairs = [(p.pipe_a, p.pipe_b) for p in page.confused_pairs]
        verdicts = check_page(
            pairs=raw_pairs,
            line_types=line_types,
            patterns=patterns,
            surviving_labels=surviving,
            max_segment_length=page.max_segment_length,
        )
        pair_verdicts = [PairVerdict(**v) for v in verdicts]
        confusable = sum(1 for v in pair_verdicts if not v.distinguishable)
        total_confusable += confusable
        page_results.append(
            CropPageResult(
                diagram_id=page.diagram_id,
                max_segment_length=page.max_segment_length,
                surviving_labels=sorted(surviving),
                pairs=pair_verdicts,
                confusable_pair_count=confusable,
            )
        )

    return CropCheckResponse(
        line_patterns=patterns,
        tolerance_per_segment=1,
        pages=page_results,
        total_confusable_pairs=total_confusable,
    )
