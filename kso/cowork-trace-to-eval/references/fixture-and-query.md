# Phase 1–2：脱敏样张构造与复现 Query 规范

## 1. 交付包目录约定（绝不触碰正式测评集）

所有产出只写进用户指定的 `<output_dir>/`：

```text
<output_dir>/
├── runner_files/                  # 纯复现输入，严禁出现任何 Scoring* 文件
│   ├── <样张名>.docx              # 脱敏最小复现样张（= baseline）
│   ├── ExamRequirements.txt       # 复现 Query（UTF-8 无 BOM）
│   ├── Selections.json            # 可选：局部润色/改写选区
│   └── <附件文件>                 # 可选：多文件协作附加材料
├── scorer_files/                  # 本地评分标准
│   ├── Scoring.xml                # OpenXML PathValue 百分制规则（总分 100）
│   └── Scoring.json               # 可选：case-checks / rewrite-v2 引擎配置
├── calibration/                   # 构造脚本与校准证据
│   ├── _spec.json                 # Phase 0 抽取结果与根因链
│   ├── build_fixtures.py          # 确定性生成 baseline / negative / golden 的脚本
│   ├── negative.docx              # 复刻原 trace 终态的故障反例
│   ├── golden.docx                # 满足全部要求的黄金标答
│   └── calibration_report.json    # word_score 实测得分明细
├── case_meta.json                 # 必填：source_session_id / kind / app_type / scenario / file_to_open / expected_files；有附件时必填 input_attachments
└── README.md                      # 一页人工审阅卡
```

- **附件契约**：`runner_files/` 下包含除主样张外的附加输入材料时，必须在 `case_meta.json` 声明 `input_attachments: [{"file": "<文件名>", "before_turn": 1, "status": "ready"}]`。
- **`Selections.json` 契约**：存在时必须是长度等于指令轮数的 JSON 数组，每项为 `null` 或 `{"kind": "all" | "paragraphs" | "cell", ...}`。

## 2. 脱敏样张构造（Phase 1）

### 2.1 结构保真清单
先从 `_spec.json` 与边界坐实结论列出**必须保留的触发结构**，例如：
- 多表格定位陷阱（报错在表 2 而非表 1）；
- 合并单元格行（触发 `tbl.Cell(r, c)` 异常）；
- 精确越界行数（如 700 行数据 `I3:I702` 踩中 600 行号上限）；
- Word 复杂域（`w:fldChar begin / w:instrText / separate / w:t / end`）、书签、目录域、分节页脚、千分位/小数混合格式等。

### 2.2 彻底脱敏红线
- 替换真实项目名、公司/学校/机构名、人名、手机号、身份证号、真实文件路径与合同金额；
- 替换为中性虚构业务实体（如「星河市育才实验学校」「星辰科技有限公司」）；
- 文件名改为简洁语义名（如 `分项报价表.docx`），不得保留线上原始编号或客户简称。

### 2.3 用 `build_fixtures.py` 确定性生成三态文档
编写 `<output_dir>/calibration/build_fixtures.py`（基于 `python-docx` + `lxml` 直接生成精确 OOXML，数值总和用 `decimal.Decimal` 精确计算），一次产出至少 3 份文档：
1. **`runner_files/<样张名>.docx`（baseline）**：触发故障的初始态；
2. **`calibration/negative.docx`（故障反例）**：精确复刻原 trace 失败终态（如域被删空、残留报错文本、样式被破坏）；
3. **`calibration/golden.docx`（黄金标答）**：严格满足 Query 所有要求的正确终态。
4. **按需增加作弊反例**（如 `negative_static.docx`：删掉公式域改写静态数字），专门验证评分标准不放水。

## 3. 复现 Query 构造（Phase 2）

### 3.1 `ExamRequirements.txt` 写作原则
- **保留核心触发路径**：忠实还原原 trace 引发问题的任务意图；
- **客观可判分**：把线上模糊口语（如“帮我修一下”“排得好看点”）补齐为可核验的验收口径（如“保留两位小数”“保留公式域、不破坏原表结构”）；
- **绝不泄题**：禁止在 Query 中暗示具体解法（例如不要提示“改用 `SUM(ABOVE)`”或“用 `jsrunner`”）。

### 3.2 多轮切分规范（对齐 `cowork_runner/runner/exam_cowork/operation_prompts.py`）
- 顶层轮次用连续编号 `（1）...`、`（2）...` 开头（行首或句末标点后生效，首轮编号必须为 `1`）；
- 单轮题也**必须**以行首 `（1）` 开头（与 `operation_prompts.py` 切分器一致）；
- 编号后的细项用 `①`、`②` 或分号连接，不要拆出不连续的 `（N）`；引号内的编号（如 `“附件（1）”`）会被保留为字面文本。

### 3.3 校验命令
```powershell
python -X utf8 $EK check-query "<out_dir>/runner_files/ExamRequirements.txt" --expected-turns 1 --forbid-terms "原始单位名,原始人名"
```
确认切分轮数与预期一致、编码为 UTF-8 无 BOM、且无敏感词或凭据残留。
