# LIBERO 公开评测代码中，69/130 个任务的空间目标谓词跳过物理接触检查，且评测循环单帧锁存成功

对具身操作基准 LIBERO 公开代码（`Lifelong-Robot-Learning/LIBERO`，提交 [`8f1084e`](https://github.com/Lifelong-Robot-Learning/LIBERO/tree/8f1084e3132a39270c3a13ebe37270a43ece2a01)）及其全部 130 个标准任务 `.bddl` 文件的静态代码审计显示：**69/130 个任务（53.1%，涉及 72/151 条目标谓词）包含完全跳过物理接触检查的空间目标谓词**，其中 **60/130 个任务（46.2%）的全部目标谓词均跳过物理接触检查**。结合公开评测循环对首次 `True` 的单帧锁存，物体仅需质心经过区域包围盒或在目标桌面区域上方最高约 10 cm 处悬停一帧，即可触发成功判定并结束回合，而无需与容器/桌面接触、静止驻留或松开夹爪。

## 论文具体说了什么

核查对象为 [*LIBERO: Benchmarking Knowledge Transfer for Lifelong Robot Learning*](https://arxiv.org/abs/2306.03310v2)（NeurIPS 2023 Datasets and Benchmarks Track，arXiv:2306.03310v2，2023-10-14）。

- 第 5 页 Section 4.1 *Goal Specifications (g)* 写明：任务目标由谓词合取定义，包括描述物体属性的一元谓词（如 `Open(X)`、`TurnOff(X)`）和描述物体间空间关系的二元谓词（如 `On(A, B)`、`In(A, B)`），并明确指出 *"The simulation terminates when all predicates are verified true."*
- 第 6 页 Section 5.1 *Evaluation Metrics* 与附录 D（*Experimental Setup*）写明：全部核心指标（FWT、NBT、AUC）均基于任务成功率计算，每 5 个 epoch 在测试轨迹上评估平均成功率。
- 论文正文及附录未说明公开实现中 `SiteObjectState.check_contact` 无条件返回 `True`、桌面 `TargetZone` 因 `parent_name=None` 跳过接触检查，以及 `On` 谓词不检查物体姿态/速度/松爪与驻留步数。

## 核心发现与代码定位

以下全部核对基于上游 `master` 最新提交 [`8f1084e3132a39270c3a13ebe37270a43ece2a01`](https://github.com/Lifelong-Robot-Learning/LIBERO/tree/8f1084e3132a39270c3a13ebe37270a43ece2a01)：

### 1. 路径 A：`In(obj, site_region)` 无条件跳过物理接触检查（60/130 任务，63 条谓词）

- [`base_predicates.py` L57–59](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/8f1084e3132a39270c3a13ebe37270a43ece2a01/libero/libero/envs/predicates/base_predicates.py#L57-L59) 定义 `In(arg1, arg2)` 为 `arg2.check_contact(arg1) and arg2.check_contain(arg1)`。
- 当 `arg2` 为区域站点（`SiteObjectState`，如 `basket_1_contain_region`、`wooden_cabinet_1_top_region`、`microwave_1_heating_region` 等）时，[`base_object_states.py` L172–176](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/8f1084e3132a39270c3a13ebe37270a43ece2a01/libero/libero/envs/object_states/base_object_states.py#L172-L176) 的 `SiteObjectState.check_contact` 直接写明 *"There is no dynamics for site objects, so we return true all the time."* 并**恒返回 `True`**（未像同类 `check_ontop` 那样查询 `self.parent_name` 对应父物体的接触）。
- 因此，`In(obj, site_region)` 退化为仅检查 `SiteObject.in_box`（[`site_object.py` L35–56](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/8f1084e3132a39270c3a13ebe37270a43ece2a01/libero/libero/envs/objects/site_object.py#L35-L56)）——只要目标物体质心单点落入包围盒，即便仍在空中移动或被夹爪抓持，也立刻返回 `True`。**全部 130 个标准任务中的 63 条 `In(...)` 谓词全部指向 `SiteObjectState`（无一例外）**。

### 2. 路径 B：`On(obj, TargetZone)` 因 `parent_name=None` 跳过接触检查（9/130 任务，9 条谓词）

- 6 个任务环境类（如 [`libero_living_room_tabletop_manipulation.py` L69–83](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/8f1084e3132a39270c3a13ebe37270a43ece2a01/libero/libero/envs/problems/libero_living_room_tabletop_manipulation.py#L69-L83) 及同目录其余 5 个 `libero_*_manipulation.py`）将桌面/地面目标区域实例化为 `TargetZone`（[`target_zones.py` L29–56](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/8f1084e3132a39270c3a13ebe37270a43ece2a01/libero/libero/envs/objects/target_zones.py#L29-L56)），未传入 `parent_name`，故基类 `SiteObject.__init__`（[`site_object.py` L13–26](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/8f1084e3132a39270c3a13ebe37270a43ece2a01/libero/libero/envs/objects/site_object.py#L13-L26)）使其 `parent_name` 默认为 `None`，并由 [`bddl_base_domain.py` L245–249](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/8f1084e3132a39270c3a13ebe37270a43ece2a01/libero/libero/envs/bddl_base_domain.py#L245-L249) 传给 `SiteObjectState`。
- 在 [`base_object_states.py` L190–198](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/8f1084e3132a39270c3a13ebe37270a43ece2a01/libero/libero/envs/object_states/base_object_states.py#L190-L198) 的 `SiteObjectState.check_ontop` 中，`self.env.get_object(None)` 返回 `None`（[`bddl_base_domain.py` L844–851](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/8f1084e3132a39270c3a13ebe37270a43ece2a01/libero/libero/envs/bddl_base_domain.py#L844-L851)），从而跳过 `self.env.check_contact(parent_object, other_object)`，仅调用 `SiteObject.under(..., other_height=0.10)`（[`site_object.py` L63–80](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/8f1084e3132a39270c3a13ebe37270a43ece2a01/libero/libero/envs/objects/site_object.py#L63-L80)）。
- 这意味着在这 9 个任务中，物体质心只要悬停在桌面目标区域表面上方最高约 **10 cm**（`other_height=0.10`）范围内，即便尚未触碰桌面即可满足 `On(...)`。

### 3. 单帧锁存与无姿态/速度/松爪检查（130/130 任务通用）

- [`bddl_base_domain.py` L807](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/8f1084e3132a39270c3a13ebe37270a43ece2a01/libero/libero/envs/bddl_base_domain.py#L807) 在单步 `step()` 内直接设置 `done = self._check_success()`；[`metric.py` L146–155](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/8f1084e3132a39270c3a13ebe37270a43ece2a01/libero/lifelong/metric.py#L146-L155) 以 `dones[k] = dones[k] or done[k]` 在首次为 `True` 时即永久锁存并计入 `num_success`，无驻留步数（dwell）、无速度阈值、无夹爪脱手判定。
- 对物理物体之间的 `On(obj, physical_obj)`（[`base_object_states.py` L78–94](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/8f1084e3132a39270c3a13ebe37270a43ece2a01/libero/libero/envs/object_states/base_object_states.py#L78-L94)，覆盖 30 个任务、31 条谓词），仅判断高度序 `z_this <= z_other`、物理接触与水平中心距 `< 0.03 m`，未检查物体姿态四元数（`quat`）。

## 全部 130 个任务的分布统计

运行离线审计脚本 [`audit_libero_predicates.py`](evidence/audit_libero_predicates.py) 解析 5 个标准任务集全部 130 个 `.bddl` 文件（完整逐条结果见 [`predicate_audit_130_tasks.csv`](evidence/predicate_audit_130_tasks.csv)，共 151 条目标谓词），按任务集汇总如下：

| 任务集 | 总任务数 | 含 `In(obj, site)` 跳过接触 | 含 `On(obj, TargetZone)` 跳过接触 | 至少 1 条谓词跳过接触（并集） | 全部目标谓词均跳过接触 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `libero_spatial` | 10 | 0 | 0 | 0 | 0 |
| `libero_object` | 10 | 10 | 0 | 10 (100.0%) | 10 (100.0%) |
| `libero_goal` | 10 | 1 | 1 | 2 (20.0%) | 2 (20.0%) |
| `libero_90` | 90 | 43 | 7 | 50 (55.6%) | 44 (48.9%) |
| `libero_10` | 10 | 6 | 1 | 7 (70.0%) | 4 (40.0%) |
| **合计** | **130** | **60 (46.2%)** | **9 (6.9%)** | **69 (53.1%)** | **60 (46.2%)** |

## 复核方法与附件清单

在本投稿目录下，使用 Python 3 标准库即可离线复跑全部统计（无需安装 MuJoCo 或 GPU 环境）：

```bash
git clone https://github.com/Lifelong-Robot-Learning/LIBERO.git libero-src
git -C libero-src checkout 8f1084e3132a39270c3a13ebe37270a43ece2a01
python3 evidence/audit_libero_predicates.py libero-src --out-csv replay_audit.csv
```

| 附件 | 来源、用途与可公开范围 |
| --- | --- |
| [`evidence/audit_libero_predicates.py`](evidence/audit_libero_predicates.py) | 本次编写的离线静态审计脚本，校验 6 个关键上游源文件的 SHA-256 并用 S 表达式解析全部 130 个 `.bddl` 目标谓词。不附上游代码或数据集，按 [MITNC-1.0（No Claude）](https://github.com/stlin256/paper-broadside/blob/main/LICENSE) 公开。 |
| [`evidence/predicate_audit_130_tasks.csv`](evidence/predicate_audit_130_tasks.csv) | 本次在提交 `8f1084e` 上运行上述脚本生成的 151 行逐谓词明细表。原创整理数据按 [CC BY 4.0](https://github.com/stlin256/paper-broadside/blob/main/DATA-LICENSE.md) 公开。 |

## 证据边界、未做实验与替代解释

- **已核对材料**：亲自核对了 arXiv:2306.03310v2 原文、上游提交 `8f1084e` 的上述 6 个核心 Python 文件、6 个环境类文件及全部 130 个 `.bddl` 文件，并核对了上游公开 Issue 讨论。
- **未做实验**：本次未运行 MuJoCo 物理仿真或重跑策略 rollout，因此仅证明“公开代码与 BDDL 定义在静态路径上跳过物理接触与驻留/松爪/姿态检查及其受影响任务比例”，不能直接推算原论文或下游 VLA 榜单的成功率会因此虚高多少个百分点。
- **已有社区观察与替代解释**：
  - 上游 [Issue #149](https://github.com/Lifelong-Robot-Learning/LIBERO/issues/149)（2026-08-19）已独立报告 LIBERO-10 Task 6 中巧克力布丁在触桌前即可通过 `On(..., living_room_table_plate_right_region)`；[Issue #157](https://github.com/Lifelong-Robot-Learning/LIBERO/issues/157)（2026-09-26）已报告站点 `In()` 跳过接触、无姿态检查、无驻留步数，并指出在部分模仿学习策略（如 π0.5、SmolVLA）的 LIBERO-Spatial rollout 上，尽管 70%（232/331）成功在夹爪仍抓持碗时即被记分，但放手后至多损失约 2.7%（9/331）；主要风险在于该指标实际认证的物理语义改变以及强化学习微调（RL fine-tuning）中可能存在的奖励利用（reward hacking）。
  - 若基准设计初衷本就将“物体质心进入指定区域即视为完成”（例如为模仿学习降低接触抖动带来的假阴性），则需与论文中将谓词表述为物理空间关系并在满足时立即终止仿真的说明一并审视。截至核查日（2026-12-30），上游 `master` 仍停留在 `8f1084e`，上述 Issue 均处于开放状态且未见代码修复或论文勘误。

## 查重、AI 参与与许可披露

- **查重结果**：已于 2026-12-30 核查 `stlin256/paper-broadside` 登记库与全部 135 条历史及开放 PR。登记库中已有 `PIR-2026-000035`（针对 LIBERO-Plus），开放 PR 中有 `#1`（针对 LIBERO-Safety），均不涉及原始 LIBERO（`arXiv:2306.03310`）及其 BDDL 谓词接触检查实现。
- **AI 参与说明**：Google Gemini 协助完成选题查重、论文与上游源码检索及初稿整理；Antigravity（Google Gemini）独立复核提交 `8f1084e` 全部源码行号、SHA-256、上游 Issue `#149`/`#157`，并独立编写运行 `audit_libero_predicates.py` 交叉校验全部 130 个任务与 151 条目标谓词。本次未运行 MuJoCo 仿真。
- **利益关系与许可**：投稿人与原论文及上游维护者无利益关系，已核对并同意公开。原创文档与脚本按 [MITNC-1.0（No Claude）](https://github.com/stlin256/paper-broadside/blob/main/LICENSE) 授权，原创统计数据按 [CC BY 4.0](https://github.com/stlin256/paper-broadside/blob/main/DATA-LICENSE.md) 授权，第三方材料保留原许可。
