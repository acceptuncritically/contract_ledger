# 推进顺序

代码是按**职责**分层的（parse / extract / rules / …），不是按完成顺序排的。
这份文档补上两条顺序：一条给"我要用它"，一条给"我要重写/扩展它"。

---

## 一、只是要用它：30 分钟

| 步 | 做什么 | 命令 | 通过标准 |
| --- | --- | --- | --- |
| 1 | 确认环境 | `python cli.py doctor` | 六个依赖"已安装"，模型配置"可用" |
| 2 | 验证能读文件 | `python cli.py ingest samples --dry-run` | 4 个文件都列出字数，没有"失败" |
| 3 | 跑一遍样例 | `python cli.py ingest samples` | 4 条 ✓，多数带风险标记 |
| 4 | 看台账 | `python cli.py list` | 表格里能看到金额、到期日、剩余天数 |
| 5 | 人工确认 | `python cli.py accept` | 逐条 y/n，状态变 accepted |
| 6 | 导出 | `python cli.py export` | `data/` 下出现 xlsx 和 md |
| 7 | 换自己的合同 | `python cli.py ingest "D:/合同"` | 同上 |

第 2 步不要跳过。`--dry-run` 不调模型、不花钱，能提前发现扫描件、
加密 PDF、乱码这些解析问题——这些问题留到第 3 步才发现，会白烧一轮 token。

---

## 二、要重写一遍：七个里程碑

每一步都有可验证的产出。**验收不过就不要往下走**，否则后面调 bug 时
你分不清是抽取错了、规则错了，还是编排错了。

### M1 环境与数据模型
- 动：`config.py`、`models.py`
- 做：路径与 .env 加载；定义 `Extracted`（模型输出）和 `Contract`（落库对象）。
  这两个类要分开——一个是"模型读到了什么"，一个是"我们认定的事实"。
- 验收：`python cli.py doctor` 能打印依赖状态。
- 常见错：把两者合成一个类，后面想加"人工修正过的字段"就没地方放。

### M2 能读文件
- 动：`parse.py`
- 做：docx（**段落 + 表格**，金额常在表格里）、pdf、txt（GBK 兜底）。
- 验收：`python cli.py ingest samples --dry-run`，4 份合同字数正常。
- 常见错：只读 docx 段落，漏掉表格里的金额；PDF 断行不合并，
  "甲方"被切成"甲\n方"。

### M3 能判断
- 动：`rules.py`
- 做：中文大写金额解析、日期逻辑、到期计算、条款完整性。
- 验收：`python -m unittest tests.test_rules -v`，14 项全过。
- 为什么排在这里：这一步完全不依赖模型，可以先跑通、先稳定。
  等模型接进来出问题时，你能确定问题不在规则层。

### M4 能抽取
- 动：`llm.py`、`extract.py`
- 做：模型工厂 + 结构化输出 + 强制给原文依据。
- 验收：拿一份样例单跑，打印出的 `Extracted` 里金额、甲乙方、日期都对得上。
- 常见错：prompt 里不写"不确定就填 null"，模型会给一个看起来合理但错的数字。

### M5 能编排
- 动：`pipeline.py`
- 做：LangGraph 图，重点是 `validate → extract` 这条重抽回边。
- 验收：`python -m unittest tests.test_pipeline -v`，6 项全过（用桩替换模型，
  不烧 token，能验证重抽逻辑确实被触发）。
- 常见错：把所有分支都塞进一个节点里，图退化成一条线。

### M6 能存能导出
- 动：`store.py`、`export.py`
- 做：SQLite 落库、增量哈希、Excel 三个 sheet、Markdown 报告。
- 验收：`list` 表格对齐、`export` 出的 xlsx 能打开且能筛选。
- 常见错：日期存字符串但格式不统一，后面排序就乱。

### M7 能批量用
- 动：`cli.py`
- 做：子命令、并发、失败隔离、增量跳过、空态提示。
- 验收：`ingest samples` 全流程跑通；删掉一个源文件再跑，台账同步清理。
- 常见错：一个文件报错整个批次中断。这里每个文件独立 try，失败汇总到最后打印。

---

## 三、模块依赖（决定你改一个地方会波及哪里）

```
config ──> models ──> rules ──┐
   │           │              │
   └──> parse ─┴──> extract ───┼──> pipeline ──> cli
                    review ────┘        │
                                       └──> store ──> export
```

改动影响面：
- 只改 `rules.py` 的阈值（比如到期窗口）→ 影响全库判断，不改数据结构，安全。
- 改 `models.py` 的字段 → `store.py` 的建表语句、`export.py` 的表头、
  `extract.py` 的 schema 三处都要动。这是最贵的一类改动，动手前想清楚。
- 改 `parse.py` → 只影响抽取的输入质量，其他不动。

---

## 四、扩展方向（按性价比排序）

1. **扫描件 OCR**：目前图片型 PDF 会直接报错。这是最大的可用性缺口，
   接 PaddleOCR 或云 OCR 即可，`parse.py` 加一个分支。
2. **长合同分段抽取**：现在超过 1.6 万字截断。正确做法是按条款切段、
   分段抽取再合并，`extract.py` 改造成 map-reduce。
3. **合同版本比对**：同一份合同的两个版本 diff，标出被改动和删除的条款。
   采购谈判场景里比台账更刚需。
4. **到期提醒**：接企业微信/邮件，每天扫一次 `store.expiring(60)`。
5. **多法域模板**：不同合同类型用不同的抽取 schema 和规则集。

---

## 五、当前完成度

| 部分 | 状态 |
| --- | --- |
| 解析（txt/md/docx/pdf） | 已验证，4 份样例实跑 |
| 规则层 | 已验证，14 项单测 |
| LangGraph 编排（含重抽） | 已验证，6 项集成测试（桩替换模型） |
| 落库 / 导出 / CLI | 已验证，表格、xlsx、md 实际生成 |
| **模型抽取（真实调用）** | **未验证**——本机没有 API Key |
| 条款风险审阅（真实调用） | 未验证，同上 |

填好 `.env` 后跑 `python cli.py ingest samples`，如果抽取结果有偏差，
优先看 `UNVERIFIED` 字段——那是模型编造依据的地方，也是调 prompt 的入口。
