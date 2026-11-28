"""Materialize 15 curated smartphone manufacturing SOP & Engineering Bulletin Markdown docs.

Stored in data/sops/*.md so users can inspect, edit, or append new Markdown SOPs directly.
"""

from __future__ import annotations

from pathlib import Path

from dataagent_ontology.config import PROJECT_ROOT

SOPS_DIR = PROJECT_ROOT / "data" / "sops"

SOP_DOCUMENTS: dict[str, str] = {
    "SOP-RF-001.md": """---
doc_id: SOP-RF-001
title: 回流焊炉温区超温报警（ALM-TEMP-05）与 BGA 虚焊处置规范
doc_type: MAINTENANCE_SOP
version: "2.3"
summary: 针对 Heller 十温区回流焊炉温区 4 超温引发 BGA 虚焊的停机排查、炉温 Profile 复测与首件放行标准。
linked_failure_modes: [FM-BGA-COLD-SOLDER]
linked_machines: [SMT-L01-RF01]
linked_parts: [PCBA-NOVAX-PRO, PCBA-NOVAX-STD]
linked_alarms: [ALM-TEMP-05]
---

# SOP-RF-001：回流焊炉温区超温报警（ALM-TEMP-05）与 BGA 虚焊处置规范

## 1. 适用范围与触发条件
本规范适用于 `SMT-L01` 产线十温区回流焊炉（`SMT-L01-RF01`，Heller 机型）。当温区 4 实测炉温偏离工艺设定值超过 ±8°C 触发 `ALM-TEMP-05` 严重报警时，必须立即暂停进板。

## 2. 工艺参数控制红线
- **温区 4 目标峰值温度**：245°C ± 3°C（无铅 SAC305 工艺）。
- **液相线以上时间（TAL）**：60s – 85s。
- **炉膛氮气氧含量控制**：必须严格低于 **800 ppm**，超出 1000 ppm 会显著加剧 BGA 焊球氧化与枕头效应（Head-in-Pillow, `FM-BGA-COLD-SOLDER`）。

## 3. 标准排查与恢复步骤
1. 立即执行炉内清板，对停留在回流区超过 15 秒的 `PCBA-NOVAX-PRO` / `PCBA-NOVAX-STD` 主板做全数 **X-Ray 复检**，严禁直接流入下游 FATP 组装线。
2. 检查温区 4 的 K 型热电偶接线与固态继电器（SSR）导通状态；若热电偶漂移 > 4°C，更换备件并重新零点标定。
3. 使用 6 通道测温板重测 10 温区实测炉温曲线（Profile），确认温区 4 回落至 245°C ± 3°C。
4. **复产首件放行标准**：连续试跑 **3 片首件主板**，经 X-Ray 抽检 BGA 空洞率 < 15% 且无枕头效应后，由工艺工程师签字放行恢复量产。
""",
    "SOP-RF-002.md": """---
doc_id: SOP-RF-002
title: 回流焊冷却区斜率控制与氮气流量巡检指引
doc_type: PROCESS_SPEC
version: "1.4"
summary: 规定回流焊冷却段降温斜率控制与日常氮气流量巡检要点，预防焊点脆裂（与峰值超温虚焊区分）。
linked_failure_modes: []
linked_machines: [SMT-L01-RF01]
linked_parts: [PCBA-NOVAX-PRO, PCBA-NOVAX-STD]
linked_alarms: []
---

# SOP-RF-002：回流焊冷却区斜率控制与氮气流量巡检指引

## 1. 冷却斜率工艺要求
回流焊冷却区降温斜率应控制在 **-2.5°C/s 至 -4.0°C/s** 之间。若降温斜率陡于 -5.0°C/s，容易造成大尺寸陶瓷电容热冲击微裂纹，但该现象表现为冷裂而非 BGA 枕头效应。

## 2. 日常氮气巡检
每班开班前需点检氮气主管道供气压力（标准 0.45 MPa ± 0.05 MPa）以及助焊剂过滤槽压差。
""",
    "SOP-MNT-001.md": """---
doc_id: SOP-MNT-001
title: ASMPT 高速贴片机吸嘴真空负压异常（ALM-VAC-03）处置 SOP
doc_type: MAINTENANCE_SOP
version: "3.1"
summary: 规定高速贴片机吸嘴负压不足、抛料率飙升的负压阈值校验、CN040 吸嘴滤芯更换与真空电磁阀排查流程。
linked_failure_modes: [FM-PICK-THROW]
linked_machines: [SMT-L01-MNT01]
linked_parts: [PCBA-NOVAX-PRO, PCBA-NOVAX-STD, MAT-CAP-0201]
linked_alarms: [ALM-VAC-03]
---

# SOP-MNT-001：ASMPT 高速贴片机吸嘴真空负压异常（ALM-VAC-03）处置 SOP

## 1. 触发标准
当 `SMT-L01-MNT01`（ASMPT 高速贴片机）任意贴装头触发 `ALM-VAC-03` 或单班抛料率超过 **0.35%** 时，启动本 SOP 排查 `FM-PICK-THROW`。

## 2. 核心检测阈值与耗材规格
- **标准真空负压阈值**：空吸状态下不弱于 **-65 kPa**；若负压弱于 -50 kPa 判定为气路堵塞或漏气。
- **易损吸嘴与滤芯型号**：3 号贴装头对应 **CN040 吸嘴**，内置微型海绵滤芯要求每 **7 天或 50 万次取料** 强制更换。

## 3. 排查步骤
1. 在设备维护界面运行真空自检（Vacuum Self-Test），定位负压跌落的吸嘴编号。
2. 拆卸对应吸嘴并放入超声波清洗机使用异丙醇清洗 **10 分钟**，吹干后更换全新滤芯。
3. 若更换吸嘴后负压仍高于 -50 kPa，检查对应通道真空电磁阀响应时间（标准 ≤ 8 ms），超标则更换阀组模块。
4. 恢复贴片后连续监控 20 片主板，确认抛料率回落至 **0.15% 以下**。
""",
    "SOP-MNT-002.md": """---
doc_id: SOP-MNT-002
title: 贴片机 Feeder 飞达步进偏移与供料卡带处理规程
doc_type: MAINTENANCE_SOP
version: "1.8"
summary: 针对 8mm 纸带/料盘飞达进给步距偏差导致取料偏心的现场校正步骤。
linked_failure_modes: [FM-PICK-THROW]
linked_machines: [SMT-L01-MNT01]
linked_parts: [MAT-CAP-0201]
linked_alarms: []
---

# SOP-MNT-002：贴片机 Feeder 飞达步进偏移与供料卡带处理规程

## 1. 排查要点
当抛料集中发生在单一料站且吸嘴真空负压正常（优于 -65 kPa）时，应优先检查 8mm 电动飞达齿轮磨损与压料盖板松动情况。更换备用已校准飞达后需重新执行视觉取料中心校准（Pick Teaching）。
""",
    "SOP-SPI-001.md": """---
doc_id: SOP-SPI-001
title: 锡膏印刷厚度偏移（ALM-SPI-02）与细间距连锡短路处置 SOP
doc_type: MAINTENANCE_SOP
version: "2.0"
summary: 规定 DEK 锡膏印刷机刮刀压力、钢网清洗周期及锡膏回温时效标准，防止细间距引脚连锡短路。
linked_failure_modes: [FM-SOLDER-BRIDGE]
linked_machines: [SMT-L01-SPI01]
linked_parts: [PCBA-NOVAX-PRO, PCBA-NOVAX-STD]
linked_alarms: [ALM-SPI-02]
---

# SOP-SPI-001：锡膏印刷厚度偏移（ALM-SPI-02）与细间距连锡短路处置 SOP

## 1. 工艺窗口与异常特征
当 `SMT-L01-SPI01` 连续 3 板检测到锡膏体积超过标准值 **135%** 或偏移超限触发 `ALM-SPI-02`，将直接引发细间距 IC 引脚连锡短路（`FM-SOLDER-BRIDGE`）。

## 2. 关键参数与调整动作
- **刮刀压力**：标准设定 **6.5 kg**（允许范围 6.0 – 7.0 kg），印刷速度 35 mm/s。
- **钢网底部自动擦拭频率**：发生连锡预警时，将擦拭周期从每 10 板缩短至 **每 5 板执行一次“干擦+湿擦+真空吸”**。
- **锡膏开封与回温管控**：冷藏锡膏使用前须在室温回温 **4 小时**，开封上机后的有效印刷寿命不得超过 **8 小时**，超时必须强制报废更换新批次锡膏。
""",
    "SOP-AOI-001.md": """---
doc_id: SOP-AOI-001
title: AOI 连续检出 PMIC 焊盘立碑与虚焊（ALM-AOI-09）联合排查指南
doc_type: QUALITY_GUIDE
version: "2.5"
summary: 明确 AOI 检出 PMIC 区域批量焊接不良时，如何快速区分设备工艺故障与来料批次氧化（MaterialLot），并触发隔离与切料。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [SMT-L01-AOI01, SMT-L01-MNT01]
linked_parts: [MAT-IC-PM8550, PCBA-NOVAX-PRO, PCBA-NOVAX-STD]
linked_alarms: [ALM-AOI-09]
---

# SOP-AOI-001：AOI 连续检出 PMIC 焊盘立碑与虚焊（ALM-AOI-09）联合排查指南

## 1. 判定逻辑：区分“设备故障”还是“来料批次不良”
当 `SMT-L01-AOI01` 触发 `ALM-AOI-09`（连续 5 片主板在 PMIC 位号 `U1401/U1402` 检出立碑或焊锡润湿不良）时，严禁盲目调高回流焊温度，须按以下顺序判定：
1. **核对同板其他 BGA/芯片良率**：若主控 SoC（`MAT-IC-SOC9400`）与周边 0201 电容焊接正常、仅 PMIC 位号不良集中爆发，且 `SMT-L01-RF01` 炉温曲线正常，则高度怀疑为 **PMIC 来料引脚氧化或受潮（`FM-PMIC-DEFECT`）**。
2. **立即执行批次反向追溯**：通过 MES 上料防错记录核查 `SMT-L01-MNT01` 当班正在消耗的 `MaterialLot` 批次号，并对比同一料号不同来料批次的量产一次良率（FPY）。
3. **跨批次良率差红线**：一旦某来料批次的 FPY 较正常批次下跌超过 **5 个百分点**，必须立即按 `SOP-LOT-001` 启动来料批次隔离（Quarantine），并评估按 `ECN-2026-088` 切换二供替代料 `MAT-IC-PM8550-ALT`。
""",
    "SOP-PMIC-001.md": """---
doc_id: SOP-PMIC-001
title: 电源管理芯片 PMIC-8550（MAT-IC-PM8550）湿敏管控与引脚氧化烘烤规程
doc_type: PROCESS_SPEC
version: "2.1"
summary: 规定 PMIC-8550 的 MSL-3 湿敏暴露时限、除湿烘烤温度时长，以及引脚氧化后的判定与报废红线。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [SMT-L01-MNT01]
linked_parts: [MAT-IC-PM8550, MAT-IC-PM8550-ALT]
linked_alarms: [ALM-AOI-09, ALM-FCT-11]
---

# SOP-PMIC-001：电源管理芯片 PMIC-8550 湿敏管控与引脚氧化烘烤规程

## 1. 湿敏等级与车间暴露红线
`MAT-IC-PM8550`（含老车间编码 `MES-PM8550-V1`）属于 **MSL-3（湿敏等级 3 级）** 关键器件：
- 真空防潮袋拆封后，在温度 ≤ 30°C、湿度 ≤ 60%RH 车间内的最大暴露寿命为 **168 小时**。
- 若湿度指示卡（HIC）10% 指示点变粉红，或车间暴露超时，上机前必须在防静电烤箱内执行 **125°C × 12 小时** 低温除湿烘烤。

## 2. 引脚氧化不可逆判定
如果来料批次经显微镜（50×）检查发现焊盘引脚发黑氧化或可焊性测试（润湿天平）不达标，**烘烤无法修复氧化层**，该批次（例如异常来料批次）必须判定为 `QUARANTINE` 隔离退供应商，严禁继续投产。
""",
    "SOP-FCT-001.md": """---
doc_id: SOP-FCT-001
title: 整机 FCT 上电过流保护（ALM-FCT-11）故障定位与上游追溯规范
doc_type: MAINTENANCE_SOP
version: "2.2"
summary: 规范 FATP 整机测试台触发上电过流保护时的静态电流特征判定，区分屏幕排线短路与主板 PMIC 击穿并联动上游批次追溯。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [FATP-L01-FCT01]
linked_parts: [PHONE-NOVAX-PRO, PCBA-NOVAX-PRO, MAT-IC-PM8550]
linked_alarms: [ALM-FCT-11]
---

# SOP-FCT-001：整机 FCT 上电过流保护（ALM-FCT-11）故障定位与上游追溯规范

## 1. 故障电流特征快速区分
当 `FATP-L01-FCT01` 整机测试台报 `ALM-FCT-11` 上电过流保护时，根据测试仪抓取的静态电流曲线快速定位：
- **电流 400 mA – 600 mA 波动**：多为 `MOD-OLED-67` 屏幕排线（`MAT-FPC-DISP01`）扣合歪斜导致的局部微短路，拆机重扣排线即可复测。
- **电流瞬间飙升 > 850 mA 并触发硬件锁死保护**：高度指向主板电源管理芯片 `MAT-IC-PM8550` 焊接短路或上电击穿（`FM-PMIC-DEFECT`）。

## 2. 上游联动止损要求
若单班因 > 850 mA 过流导致 `FATP-L01` 良率跌破 **92%**，测试工程师必须立刻查询当前整机工单（如 `WO-202611-108`）消耗的来料批次，并通知 SMT 产线与 SQE 联合冻结同批次芯片，严防不良品继续流出。
""",
    "SOP-DSP-001.md": """---
doc_id: SOP-DSP-001
title: 中框点胶机背压波动（ALM-DSP-04）与 IP68 气密性断胶处置 SOP
doc_type: MAINTENANCE_SOP
version: "1.9"
summary: 规定 Nordson 中框点胶机背压窗口、胶筒脱泡时长与 IP68 气密性抽检保压标准。
linked_failure_modes: [FM-SEAL-GAP]
linked_machines: [FATP-L01-DSP01]
linked_parts: [PHONE-NOVAX-PRO, PHONE-NOVAX-STD]
linked_alarms: [ALM-DSP-04]
---

# SOP-DSP-001：中框点胶机背压波动（ALM-DSP-04）与 IP68 气密性断胶处置 SOP

## 1. 点胶工艺窗口
`FATP-L01-DSP01`（Nordson 点胶贴合机）背压正常控制区间为 **0.32 MPa – 0.38 MPa**。当背压波动超过 ±0.05 MPa 触发 `ALM-DSP-04` 时，极易造成中框胶线断胶（`FM-SEAL-GAP`）。

## 2. 处置与气密性放行标准
1. 更换新胶筒后必须在离心脱泡机脱泡，并静置 **30 分钟** 消除微气泡。
2. 重新标定背压传感器，执行空打排胶 15 秒。
3. 恢复生产后随机抽检 **5 台整机** 执行 IP68 气密性测试：充气压力 **18 kPa**、保压 **30 秒**，压降 ≤ 15 Pa 方可放行。
""",
    "SOP-ECN-088.md": """---
doc_id: SOP-ECN-088
title: 工程变更通知 ECN-2026-088：PMIC-8550 导入二供 PMIC-8550R 切换作业指导
doc_type: ECN_BULLETIN
version: "1.0"
summary: 详细说明 MAT-IC-PM8550 切换至二供替代料 MAT-IC-PM8550-ALT 的产线导入条件、免改项与 50 片首件试跑放行要求。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [SMT-L01-MNT01, SMT-L01-RF01]
linked_parts: [MAT-IC-PM8550, MAT-IC-PM8550-ALT, PCBA-NOVAX-PRO, PCBA-NOVAX-STD]
linked_alarms: []
---

# SOP-ECN-088：PMIC-8550 导入二供 PMIC-8550R（MAT-IC-PM8550-ALT）切换作业指导

## 1. 变更结论与适用机型
经研发与可靠性验证，批准华瑞微电二供芯片 **`MAT-IC-PM8550-ALT`（PMIC-8550R）** 作为 `MAT-IC-PM8550` 的 **1 级优先替代料**，Pin-to-Pin 完全兼容，适用于 `PCBA-NOVAX-PRO`（位号 `U1401`、`U1402`，用量 2 颗）与 `PCBA-NOVAX-STD`（位号 `U1401`，用量 1 颗）。

## 2. 产线快速切料核对清单（应急切料必读）
1. **无需变更钢网，无需调整回流焊（`SMT-L01-RF01`）炉温曲线**，可实现 30 分钟内快速切料。
2. 贴片机（`SMT-L01-MNT01`）需在 MES 上料防错系统切换替代料 BOM 绑定，并核对视觉识别料号模板 `ALT-PM8550R`。
3. **小批首件验证红线**：切换首批二供来料（如 `LOT-PM8550ALT-2611A`）上机后，须先试跑 **50 片主板**，要求 AOI 首检一次良率 **≥ 98.0%** 且抽检 5 片 X-Ray 无空洞超标，即可全面切换恢复量产。
""",
    "SOP-LOT-001.md": """---
doc_id: SOP-LOT-001
title: 来料批次质量异常紧急隔离（Quarantine）与在制工单拦截规程
doc_type: QUALITY_GUIDE
version: "2.0"
summary: 定义发现问题来料批次时的 4 步止损闭环：WMS 锁库、产线清尾、全量在制工单拦截与二供切料评估。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [SMT-L01-MNT01, FATP-L01-FCT01]
linked_parts: [MAT-IC-PM8550, MAT-IC-PM8550-ALT]
linked_alarms: [ALM-AOI-09, ALM-FCT-11]
---

# SOP-LOT-001：来料批次质量异常紧急隔离与在制工单拦截规程

## 1. 四步紧急止损闭环（SLA ≤ 2 小时）
一旦确认某一 `MaterialLot` 为批量不良根因，质量（PQE）与生产计划（PMC）须在 **2 小时内** 完成以下四步闭环：
1. **WMS 冻结锁库**：在仓储系统中将该批次状态更新为 `QUARANTINE`，禁止一切领料出库。
2. **产线清尾撤料**：立即暂停消耗该批次的贴片机台并撤下剩余料盘，贴红色隔离标签移入 MRB 隔离区。
3. **正向追溯拦截在制工单**：调取批次正向血缘，识别所有已消耗该批次且状态为 `IN_PROGRESS` 的 SMT 主板工单与下游 FATP 整机工单，按优先级（先 `P0` 后 `P1`）执行 100% 全检筛选或返工隔离。
4. **二供切料评估**：核查是否存在 `APPROVED` 状态的二供替代料及 `IQC = PASS` 备料库存，优先保障 `P0` 旗舰机型交期。
""",
    "SOP-OLED-001.md": """---
doc_id: SOP-OLED-001
title: 6.7英寸 LTPO OLED 屏幕模组与 FPC 排线防压伤作业指导
doc_type: PROCESS_SPEC
version: "1.5"
summary: 规范 FATP 组装线安装 OLED 屏幕模组（MOD-OLED-67）与屏幕排线（MAT-FPC-DISP01）时的弯折半径与 BTB 扣合力控制。
linked_failure_modes: []
linked_machines: [FATP-L01-DSP01]
linked_parts: [MOD-OLED-67, MAT-FPC-DISP01, PHONE-NOVAX-PRO, PHONE-NOVAX-STD]
linked_alarms: []
---

# SOP-OLED-001：6.7英寸 LTPO OLED 屏幕模组与 FPC 排线防压伤作业指导

## 1. 装配要点
装配 `MOD-OLED-67` 屏幕模组时，柔性排线 `MAT-FPC-DISP01` 最小弯折半径不得小于 **1.2 mm**；严禁使用金属镊子按压 BTB 连接器，必须使用防静电硅胶压棒，扣合下压力控制在 15 N – 20 N。
""",
    "SOP-CAM-001.md": """---
doc_id: SOP-CAM-001
title: 潜望式长焦摄像头模组防尘室装配与光轴校准 SOP
doc_type: PROCESS_SPEC
version: "1.3"
summary: 规定 NovaX-Pro 专属潜望长焦模组（MOD-CAM-PERI）的百级洁净台装配与 FCT 对焦标定标准。
linked_failure_modes: []
linked_machines: [FATP-L01-FCT01]
linked_parts: [MOD-CAM-PERI, PHONE-NOVAX-PRO]
linked_alarms: []
---

# SOP-CAM-001：潜望式长焦摄像头模组防尘室装配与光轴校准 SOP

## 1. 适用机型与校准标准
`MOD-CAM-PERI` 仅用于旗舰机型 `PHONE-NOVAX-PRO`（标准版 `PHONE-NOVAX-STD` 不含此模组）。装配后须在 `FATP-L01-FCT01` 完成 5× 光学变焦 MTF 清晰度与 OIS 防抖中心校准。
""",
    "SOP-QMS-001.md": """---
doc_id: SOP-QMS-001
title: 智能手机工厂经营良率（FPY）与 OEE 指标口径治理规范
doc_type: QUALITY_GUIDE
version: "3.0"
summary: 正式发布全厂经营指标治理红线：FPY 必须仅统计正式量产 MP 且剔除 EVT/DVT/REWORK；OEE 与 MTBF 剔除计划保养和换线。
linked_failure_modes: []
linked_machines: []
linked_parts: []
linked_alarms: []
---

# SOP-QMS-001：智能手机工厂经营良率（FPY）与 OEE 指标口径治理规范

## 1. 一次良率（FPY）统计口径
全厂正式考核的一次良率（First Pass Yield）仅纳入 **正式量产工单（`order_type = 'MP'`）** 且必须排除 **返工单（`is_rework = TRUE`）**。工程验证阶段（`EVT`/`DVT`）因设计未冻结，其良率单独归档，严禁并入产线量产良率报表。

## 2. OEE 与非计划停机口径
计算设备综合效率（OEE）、MTBF 与非计划停机工时时，必须严格剔除周度计划保养（`PLANNED_PM`）和计划换线调机（`PLANNED_CHANGEOVER`），仅将突发异常故障（`UNPLANNED_FAULT`）计入设备停机损失。
""",
    "SOP-PM-001.md": """---
doc_id: SOP-PM-001
title: SMT 产线周度计划保养（PLANNED_PM）与换线作业清单
doc_type: MAINTENANCE_SOP
version: "1.6"
summary: 规范 SMT-L01 周度 60 分钟计划保养与 30 分钟计划换线标准作业，明确该时段不计入非计划停机损失。
linked_failure_modes: []
linked_machines: [SMT-L01-SPI01, SMT-L01-MNT01, SMT-L01-RF01, SMT-L01-AOI01]
linked_parts: []
linked_alarms: []
---

# SOP-PM-001：SMT 产线周度计划保养（PLANNED_PM）与换线作业清单

## 1. 计划停机时间窗口
`SMT-L01` 每 3 天安排一次 **60 分钟** 计划性预防保养（`PLANNED_PM`），每 2 天安排一次 **30 分钟** 机型换线（`PLANNED_CHANGEOVER`）。在 SCADA 报工时必须准确选择对应计划停机类别，避免污染 MTBF 与非计划停机工时指标。
""",
}


def write_sop_corpus(target_dir: Path = SOPS_DIR) -> list[Path]:
    """Write all 15 curated smartphone manufacturing SOP Markdown files to data/sops/."""
    target_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for filename, content in SOP_DOCUMENTS.items():
        path = target_dir / filename
        path.write_text(content.strip() + "\n", encoding="utf-8")
        written.append(path)
    return written
