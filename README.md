# 管网手册图例编排 / 裁图核查 API

为管网维修手册编排全册统一图例：在 **实线 / 虚线 / 点线** 三种线型下，给每条管线
分配一个全册一致的线型，并对每张图里线型撞车（同型）的易混线对生成最小化的
管号补标清单；并提供缩印裁边后相邻管线能否分清的核查接口。

## 业务规则（与需求逐条对应）

### 图例编排（`/api/legend/arrange`）

1. 整册只用三种线型：`solid`（实线）、`dashed`（虚线）、`dotted`（点线）。
2. 同一管线跨所有图使用同一种线型；已印定的线型（`fixed_line_types`）照用、不可改。
3. 每张图提交若干“易混线对”。若某对线最终线型相同，本图必须给这 **两条管线都补标管号**。
4. 同一管号在一张图只占一个标注名额（集合去重，多条同型边共享端点不重复计数）。
5. 每张图补标数不得超过该图剩余名额 `label_capacity`。
6. 所有图都不超额的前提下，**全册补标管号总数最少**。
7. 排不成就返回 `feasible=false` 并给出可操作的原因，而不是抛 500。

### 裁图核查（`/api/crop/check`）

1. 输入原易混线对、线型编排结果、每页裁边后**最多能留下的线段长度（像素）**、
   裁后**补标管号仍完整留下的管号**，以及本次试印三种线型的**黑白像素周期**
   （仅含 `0`/`1`，每串至多 128 像素）。
2. 一对线的两条管补标都完整留下 => 直接看号分清（`basis=both_labels_survive`），
   与像素串无关。
3. 否则按等长线段的像素周期判断：两段各可从**自身周期的任意像素处开始**，
   且**各容许读错 1 个像素**（两段汉明距离 `<= 2` 即可能看混）。
4. 逐对给出**保证分清所需的最短长度** `minimum_required_length`；两序列互为
   循环移位、无论留多长都可能看混的，单独标 `always_confusable=true`。
5. 本页可留长度仍可能看混时，给出**能复现混淆的两个起点**（0 基像素下标，
   各自相对自己的周期）及该窗口的实际汉明距离。

## 目录结构

```
app/
  main.py       FastAPI 入口，/health、/api/legend/arrange、/api/crop/check
  models.py     Pydantic 请求/响应模型与输入校验（含 12 管 / 128 像素上限）
  solver.py     图例编排回溯求解器、单图局部诊断、不可行原因生成
  crop.py       裁图核查：周期归并、L* 计算、混淆窗口查找、页面级判定
tests/
  test_solver.py     编排求解器单元测试
  test_api.py        编排接口层测试
  test_crop.py       核查算法测试（含随机暴力对拍）
  test_crop_api.py   核查接口层测试（错开起点 / 读错像素 / 裁掉补标）
Dockerfile
docker-compose.yml
requirements.txt / requirements-dev.txt
```

## 启动方式（Docker Compose）

```bash
docker compose up --build
# 打开交互式文档试排
#   Swagger UI : http://localhost:8000/docs
#   ReDoc      : http://localhost:8000/redoc
#   健康检查    : http://localhost:8000/health
```

`/docs` 页面里 `POST /api/legend/arrange` 自带示例请求体，可直接 “Try it out” 试排。

本地非容器方式（开发用）：

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
uvicorn app.main:app --reload
pytest
```

## 请求 / 响应示例

请求：

```json
{
  "pipes": ["P1", "P2", "P3", "P4"],
  "fixed_line_types": [{"pipe_id": "P1", "line_type": "solid"}],
  "diagrams": [
    {
      "diagram_id": "图1",
      "label_capacity": 2,
      "confused_pairs": [
        {"pipe_a": "P1", "pipe_b": "P2"},
        {"pipe_a": "P2", "pipe_b": "P3"},
        {"pipe_a": "P3", "pipe_b": "P4"}
      ]
    }
  ]
}
```

可行响应（节选）：

```json
{
  "feasible": true,
  "total_labels": 0,
  "line_types": {"P1": "solid", "P2": "dashed", "P3": "solid", "P4": "dashed"},
  "line_types_zh": {"P1": "实线", "P2": "虚线", "P3": "实线", "P4": "虚线"},
  "legend": {"solid": "实线", "dashed": "虚线", "dotted": "点线"},
  "diagrams": [
    {
      "diagram_id": "图1",
      "label_capacity": 2,
      "monochromatic_pairs": [],
      "label_pipe_ids": [],
      "used_labels": 0,
      "remaining_capacity": 2
    }
  ]
}
```

不可行响应（节选）：

```json
{
  "feasible": false,
  "reasons": ["图「图3」在现有线型约束下最少需要 2 个管号标注，而标注名额只有 1 个。"],
  "diagnostics": [
    {
      "diagram_id": "图3",
      "label_capacity": 1,
      "minimum_required_labels": 2,
      "over_capacity": true,
      "forced_monochromatic_pairs": []
    }
  ]
}
```

## 裁图核查请求 / 响应示例（`POST /api/crop/check`）

请求：

```json
{
  "pipes": ["P1", "P2", "P3"],
  "line_types": {"P1": "solid", "P2": "solid", "P3": "dashed"},
  "line_patterns": {"solid": "111100", "dashed": "1100", "dotted": "1000"},
  "pages": [
    {
      "diagram_id": "图1",
      "max_segment_length": 12,
      "surviving_labels": ["P1"],
      "confused_pairs": [
        {"pipe_a": "P1", "pipe_b": "P2"},
        {"pipe_a": "P2", "pipe_b": "P3"}
      ]
    }
  ]
}
```

响应（节选）：

```json
{
  "line_patterns": {"solid": "111100", "dashed": "1100", "dotted": "1000"},
  "tolerance_per_segment": 1,
  "pages": [
    {
      "diagram_id": "图1",
      "max_segment_length": 12,
      "surviving_labels": ["P1"],
      "confusable_pair_count": 1,
      "pairs": [
        {
          "pipe_a": "P1",
          "pipe_b": "P2",
          "line_type_a": "solid",
          "line_type_b": "solid",
          "basis": "pattern",
          "distinguishable": false,
          "minimum_required_length": null,
          "always_confusable": true,
          "confusing_starts": {"start_a": 0, "start_b": 0, "hamming_distance": 0}
        },
        {
          "pipe_a": "P2",
          "pipe_b": "P3",
          "line_type_a": "solid",
          "line_type_b": "dashed",
          "basis": "pattern",
          "distinguishable": true,
          "minimum_required_length": 3,
          "always_confusable": false,
          "confusing_starts": null
        }
      ]
    }
  ],
  "total_confusable_pairs": 1
}
```

上例中：P1/P2 同是实线、周期完全相同（互为循环移位），且 P2 的补标被裁掉，
故无论留多长都可能看混；P2/P3 线型不同，留 3 像素即可保证看到 3 处差异而分清。

## 实现说明

### 建模

- 三种线型映射为整数 `0/1/2`；全册线型分配就是给最多 12 条管线各选一个值。
- 每张图的易混线对构成一个无向图，边两端颜色相同即“同型”，同型边的两个端点
  都进入该图的必标集合。
- 问题本质：在固定变量（已印定线型）和每图标注容量约束下，求使
  `Σ |各图必标集合|` 最小的三色赋值。

### 求解（`app/solver.py`）

- **带剪枝的回溯搜索**：自由变量按跨图易混边数降序排列（约束强的先赋值），
  固定变量直接预置、不参与分支。
- **增量状态**：每赋一条管线，增量更新涉及图的必标管号集合与全册总数；
  撤销时按“本次实际新增的管号”回滚（集合去重，不能按边数回滚，否则会多减）。
- **剪枝**：任一图超容量即剪；当前总数已不优于已知最优即剪；拿到 0 标注立即收工。
- **贪心初解**：先按局部最小增量贪心跑出一个可行上界，让最优性剪枝尽早生效。
- 规模上限 12 管，理论最坏 3^12 ≈ 53 万分支，配合剪枝实测远小于此。

### 不可行诊断

1. 对每张图单独做一次小规模回溯，求该图在自身约束下的 **最少标注数**；
   超过名额即定位为瓶颈，并标出“两端都已印定且同型”的强制线对。
2. 若各图单独都不超额，则冲突只能来自跨图统一线型约束，
   返回跨图共用管线关系说明。

### 输入校验（Pydantic，422）

- 管线 1–12 条且编号唯一；图编号唯一；线型枚举仅三种。
- 线对 / 固定线型引用的管号必须存在；禁止自环线对、重复线对、重复固定声明。
- 标注名额为非负整数。

### 裁图核查算法（`app/crop.py`）

- 两串按各自周期无限重复。起点组合 `(i, j)` 的逐位比较只由
  `(j-i) mod gcd(la,lb)` 决定，因此 `la*lb` 个起点组合归并成
  `g = gcd(la,lb)` 个本质不同的**错位周期**，每个长度 `T = lcm(la,lb)`。
- 某错位一个 T 块内 0 处不一致 => 两无限序列互为循环移位
  => `always_confusable=true`，任何长度都可能完全对上。
- 否则把环形不一致位置展开成线性序列。维修员每段最多读错 1 像素，
  汉明距离达到 3 即超出容错；单错位的保证分清长度
  `Lc = min_t(c[t+2] - c[t] + 1)`（含 3 处不一致的最短窗口），
  全局 `L*` 取所有错位 `Lc` 的**最小值**——存在能看清的错位即可分清。
- 页面可留长度 `Lmax < L*` 时，枚举候选窗口起点并用二分计数真实窗口内
  的不一致数，返回第一个汉明距离 `<= 2` 的窗口及其两个起点。
- 双补标都在的线对直接判分清，跳过像素分析。

## 实测结果

测试环境：Python 3.11（容器镜像为 python:3.12-slim）、FastAPI 0.115、Pydantic 2.10。

- **全部测试 74/74 通过**（`pytest`，约 2.7s）：编排求解器 / 接口 16 个，
  裁图核查算法 50 个（含 400 组随机实例与穷举暴力实现的对拍），
  核查接口 8 个。
- **独立暴力对拍**：暴力参考实现枚举全部起点组合、逐长度求最坏汉明距离，
  与周期归并实现在 `always_confusable`、`L*`、混淆窗口三处逐例比对，
  单元层 400 组 + 经真实 uvicorn HTTP 链路的 120 个随机请求，**0 例不一致**。
- **HTTP 端到端实测**（uvicorn 实起服务，`/docs` 与 `/openapi.json` 返回 200）：
  - 双补标都在：线段只留 1–4 像素仍判 `both_labels_survive` 可分清；
  - 裁掉一处补标：同型同周期两管退回像素判断，正确标 `always_confusable`，
    返回起点 (0,0)、汉明距离 0；
  - 错开起点：周期 `10` 的两条点线返回的起点截 16 像素逐位相同，混淆可复现；
  - 读错 1 像素：`solid=0000` 对 `dashed=1110`，L*=3；页面留 2 像素判可混
    （返回起点实算距离 ≤2），留 3 像素临界判分清；
  - 所有返回的混淆起点均在服务外部独立重算汉明距离，与服务自报值一致且 ≤2；
  - 两串均 128 像素上限的请求端到端约 **18ms** 返回；
  - 非法周期字符 / 129 像素 / 缺线型编排 / 未知管号 / 负长度 / 重复线对
    统一返回 422；原 `/api/legend/arrange` 行为不变。

## 未完成项 / 已知限制

- **当前环境无 Docker 守护进程**，未能实际执行 `docker compose up --build`；
  `Dockerfile` 与 `docker-compose.yml` 沿用原配置（新代码只依赖标准库，
  无需新增依赖），容器化启动需在有 Docker 的环境复验：
  `docker compose up --build` 后访问 http://localhost:8000/docs ，
  在 `POST /api/crop/check` 点 “Try it out”（请求体已内置示例）。
- 核查接口为无状态纯计算：不校验“补标清单是否真由编排接口产生”，调用方需
  自行保证 `line_types` 与 `surviving_labels` 来自同一份编排 / 裁边结果。
- 像素串按“黑白二值、逐像素对齐比较”建模；若实际缩印存在亚像素错位或
  灰度噪声，需要更贴近图像的相似度模型，当前未覆盖。
- 图数量软上限 100（`MAX_DIAGRAMS`）、周期串上限 128 像素（`MAX_PATTERN_PIXELS`），
  需求未规定其他取值，可按需调整。
- 求解器为确定性回溯：相同输入稳定输出同一方案（线型优先序 实→虚→点），
  未提供“返回全部最优方案”的接口；当前只返回一个最优解。
- 暂未做鉴权 / 限流 / 持久化，定位为内网编排工具的无状态计算服务。
