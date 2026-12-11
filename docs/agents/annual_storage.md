# 年报与半年报存储

> 状态 **阶段二已实现**（2026-12-11）。新增指数批量解析进程池、A 股全文优选与历史公告归属补全。解析快照由 Agent 读取目录、小节、表格与关键词命中。上游产物见 [披露项提取交接文档](profile_extraction_handoff.md)。

## 一、系统设计

PostgreSQL 的 `fin` schema 保存 `ndbg`（年报）和 `bndbg`（半年报）的解析结果。DDL 由 `storage/schema/annual.py` 在首次写入前通过独立连接部署，索引使用 B-tree。

| 表 | 粒度与约束 |
| --- | --- |
| `annual_doc` | 一行一份公告，或一个公告归属待核的旧文件登记位。报告期内按 `source_key` 唯一，至多一份公告标记 `is_latest`。 |
| `annual_parse` | 一行一份解析快照，记录相对路径、原文件 SHA-256、解析器版本、机检缺项、修复轨迹与章标题。同一公告内文件指纹唯一，至多一份快照标记 `is_current`。 |
| `annual_section` | 一行一个披露项或 L1 小节，保存标题、正文、原表数组、内容指纹与字数。披露项 `kpi3y`、`nonrecurring` 使用 `sub_idx=0`，章内小节从 1 编号，例如 `mdna#3`。 |

`canonical_json` 使用 UTF-8、`sort_keys=True`、`separators=(',', ':')` 和 `ensure_ascii=False`，保留数组顺序与空字符串。相同标题、正文和表格在同一 `section_key` 下重复出现时，`duplicate_no` 从 1 顺序计数。

```text
content_sha256 = SHA256(canonical_json([title, body_text, tables]))
section_id = SHA256(canonical_json([
    "annual-section-v1", ts_code, report_year, category, source_key,
    section_key, content_sha256, duplicate_no
]))[:16]
```

调序只影响展示号，修改标题、正文、表格或来源键会改变锚点。精确引用时同时记录 `parse_id` 和 `section_id`。表格坐标的 `table_no` 从 1 起，`row_no=0` 指表头 `header`，`row_no>=1` 对应 `rows[row_no-1]`，`col_no` 从 1 起。原表允许空单元格和不齐的行宽。

## 二、需求优化

- `get_annual_document` 接受股票名或代码，指定年度和类别。默认返回公告来源、机检缺项与章目录。带 `section_id` 返回正文页和表格清单，`text_limit` 默认 4,000，上限 8,000 个字符，`next_offset` 指下一页。再带 `table_no` 返回表头和绝对行号。以 `row_offset` 跳过数据行，默认读 50 行，`next_row_offset` 指下一页。
- 两个工具按同一顺序选版本。优先服务 `is_latest` 公告的当前快照，其次服务公告日最近且拥有当前快照的公告（日期相同以 `doc_id` 倒序，日期缺失排在最后），最后服务 `legacy`。目录工具通过 `served_source` 和 `fallback_reason` 说明实际来源和回退原因。
- `search_annual_sections` 对各报告期选中的当前快照搜索小节标题和正文，返回股票、年度、类别、小节锚点、标题、展示号和命中处前后各约 80 字的摘要。可按股票、年度、类别、章键过滤，默认 20 条、上限 50 条，查询超时为 5 秒。字面关键词经转义后绑定给 `ILIKE`，库内无数据或无命中时会给出提示。
- 目录和关键词搜索从 MCP 或全工具 Agent 调用。`fetch_annual_report` 负责从巨潮下载公告 PDF，`extract_document` 负责从本地文件提取文本。

## 三、问题

| 问题 | 历史处理与根因 |
| --- | --- |
| 同期 A 股、HK 股全文共存时选错 PDF。 | 下载器原来按公告时间选全文。建设银行、中国银行、中芯国际的本地下载记录指向 HK 版。兖矿能源的本地记录已指向 A 股全文。 |
| 存量 `legacy` 缺少公告归属。 | 阶段一只查本地 meta，54 份旧产物有 53 份归为 `legacy`。历史公告表可能还保留同一期的全文记录。 |
| 数百份原生 PDF 需要长时间串行解析。 | PDF 转 Markdown 受 CPU 限制，批量原来逐股执行并固定等待一秒。 |
| 全文过滤规则也会过滤带更正、更新或修订字样的全文。 | 归属沿用现有 `is_full_periodic_report`，现阶段确认的公告按 `original` 登记。 |
| 600050 半年报的 `bonds` 混入财务报表附注。 | 保留解析产物分类，机检结果随快照返回，章边界修复留给上游。 |
| 600028、601398 的年报 `sections` 为空。 | 保留可读披露项和机检缺项，目录仅显示实际产出的内容。 |

## 四、处理方案

在项目根目录可按年度、类别分别解析指数成分股，再离线预检入库行。

```powershell
python -m tools.cninfo.parse --index 000300.SH --year 2025 --category ndbg --workers 8
python -m tools.cninfo.parse --index 000300.SH --year 2026 --category bndbg --workers 8
python -m workflows.annual.ingest --all --dry-run
```

指数成分沿用 Tushare 的最新成分股快照，PDF 由本地进程解析。批量默认跳过比对应 PDF 更新的 `items.json`，`--force` 重新解析，省略 `--category` 时同年度年报优先、半年报兜底。入库可用 `--stock 688008` 或 `--all`，省略范围时扫描全部。

1. 扫描 `output/cninfo/md/<ts_code>/<year>_<cat>_items.json`。每份文件读一次字节，核对目录、文件名与 JSON 身份，再以 `contracts.check_data` 计算结果。零披露项且零小节为 `empty`，有内容且机检无缺项为 `pass`，其余为 `partial`。旧产物没有解析器版本时保留空值。
2. 按股票、年度和类别先查本地 meta，未能确定归属时只读查询 `fin.cninfo_announcement`。两处都过滤摘要、英文版和更正版等，优先取 A 股全文，只有 HK 股全文时才取 HK 版。同一版本类型取最新披露时间。无法按时间区分的同名全文按最大公告 ID 归属并记录日志，标题冲突或缺有效 ID 时继续核对下一来源。确定归属后绑定 `aid:<公告ID>`，写入标题、披露日，标记为最新并登记 `original`。仍无法确定时记 `legacy`。若本地下载记录显示旧产物来自 HK 版，待 A 股全文实际下载并生成更新的解析产物后再绑定 A 股公告。
3. 写库时按报告期取得 PostgreSQL 事务级 advisory lock，在同一事务里发布公告、快照及小节。当前指纹相同记 `unchanged`，旧指纹再次启用记 `reactivated`，新指纹记 `inserted`。保留当前及上一次服务的快照。发布 `aid` 快照时，与该期 `legacy` 当前快照的 `items_sha256` 完全一致才删除 `legacy` 文档，数据库级联删除其快照与小节，计入 `retired_legacy`。指纹不同或没有当前快照时保留旧文档，计入 `legacy_kept`。
4. 汇总 `source_meta`、`source_db` 和 `legacy`。单文件失败计入 `failed`，继续处理后续文件，最后返回非零退出码。`--dry-run` 只读文件和本地 meta，报告 `prepared` 及本地可确定的归属。预检中的 `legacy` 可在正式入库时由历史表补全，预检的写入相关计数与 `source_db` 均为 0。

阶段三另行处理原子事实与表格单元格核验。阶段四保留 Milvus 的 `annual_chunks` 设计。Milvus 按 `title + text` 构建 HNSW/COSINE 语义索引，超长小节可切片，向量按小节锚点回 PostgreSQL 取原文和表格。向量索引可由已发布快照重建，关键词与语义结果沿同一小节锚点对照。向量写入、语义召回和模型选型留待该阶段落实。

## 五、验证记录

2026-12-10。分层检查通过。隔离与本次用例无关的 PDF、PG 和 MCP 底层依赖后，36 项新增回归通过，6 项独立分层用例也通过。以隔离 PDF 依赖的方式执行 dry-run，54 份文件预检成功，53 份归为 `legacy`，失败 0。标准测试入口受本机原生 DLL 初始化错误阻断。真实 PostgreSQL 部署、并发写入及查询尚待审核环境验证。

2026-12-11。CNINFO、年报入库、仓储及 MCP 离线回归 232 项通过，12 项集成用例按默认标记跳过。系统 Python 从项目虚拟环境补读本地 `chinese_calendar`，pytest 使用工作区独立临时目录。分层检查与 6 项分层回归通过。`--all --dry-run` 预检 55 份，其中 53 份由 meta 归属，2 份暂记 `legacy`，失败 0。中国银行旧产物的 HK 版冲突有日志。历史表回退和退役事务通过仓储打桩验证，真实写库与批量解析耗时待实测。
