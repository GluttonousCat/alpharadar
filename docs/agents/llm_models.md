# LLM 模型体系设计

> Alpha Finance Radar 平台 · 模型路由与用途体系
> 更新：2026-12-24

## 一、系统设计

### 1.1 模型约定（现行）

| 类别 | 模型 | 说明 |
|------|------|------|
| **文本模型（统一）** | `DeepSeek-V4.1-Flash-1214` | 思考型模型，六个文本用途一并使用；2026-12-24 起走**自建 vLLM**（OpenAI 兼容，地址与密钥在 `.env` 的 `OPENAI_BASE_URL` / `OPENAI_API_KEY`，仓库不写地址；模型名区分大小写，须与服务的 `/v1/models` 一致），此前是百炼的 `deepseek-v4.1-flash-1214`（2026-12-18 由 `-1017` 换来）；**开启最强思考**（`llm.enable_thinking: true`，2026-09-03 起全局默认）；开思考必须配足 `llm.max_tokens`（32768，思考与正文共用预算）。哪些用途不思考见 1.2 |
| **多模态模型（统一）** | `Qwen4-35B-A3B-FP8` | 视觉输入（图片型 PDF OCR / 图片理解）。2026-12-20 起走**自建 vLLM**（OpenAI 兼容，地址与密钥在 `.env` 的 `LLM_VISION_BASE_URL` / `LLM_VISION_API_KEY`，仓库不写地址），此前是百炼的 `qwen3.8-flash`。视觉用途单独配置；用途级 `enable_thinking: false`（OCR 逐页高频，关思考省时）；开关放在请求的什么位置由全局 `llm.thinking_arg` 给出（见 1.2） |
| embedding（预留） | `text-embedding-v3` | 向量化（未来研报 RAG） |

网关：文本与视觉都走**自建 vLLM**（同一台机器上的两个服务，OpenAI 兼容协议；地址与密钥只在 `.env`——文本 `OPENAI_BASE_URL` / `OPENAI_API_KEY`，
视觉 `LLM_VISION_BASE_URL` / `LLM_VISION_API_KEY`）。2026-12-24 之前文本走阿里云百炼（`https://dashscope.aliyuncs.com/compatible-mode/v1`）。
自建服务不校验密钥，占位值即可，但不能留空：几处入口以「密钥非空」判断模型可用。评测裁判 `evals/judge.py` 默认的 `qwen4-max` 只有百炼提供，
要用裁判时把 `evals.judge.model` 设成自建服务上的模型，或给它单独配 `LLM_JUDGE_BASE_URL` / `LLM_JUDGE_API_KEY`（并给 judge 用途配 `thinking_arg: enable_thinking`）。

### 1.2 思考开关体系（2026-09-03）

思考参数由 **`core/llm.py LLMClient._default_kwargs()` 统一注入**，业务代码一律不传：

```
思考开关: 显式 kwargs > llm.models.<用途>.enable_thinking > llm.enable_thinking(全局) > True
输出预算: 显式 kwargs > llm.models.<用途>.max_tokens > llm.max_tokens(全局, 思考与正文共用预算)
```

- 小预算只能与关思考同时配置：思考模型会先把预算花在推理上，正文为空（见历史表 2026-09-03 一条）。
  当前只有 `nl2sql` 这么做（关思考 + 4096，只出一条 SELECT）；
- 流式 `stream()` 自动跳过思考块（`reasoning_content`），只产出正文 delta；两种流式调用都带
  `stream_options.include_usage`，用量在流结束时计量（不带的话供应商不回 usage，token 记成 0）；
- `analysis` 用途（文件名→机构/标的/行业/地区）2026-11-30 起同样走 LLMClient（`get_analysis_llm()`），
  不再有绕过统一注入的直连调用；
- **开思考的代价**：单篇深度提取 ~10s → ~90s，元数据分析 ~2s → ~15s。若某用途嫌慢，
  config 该用途加 `enable_thinking: false` 即可，无需改代码。
- **开关放在请求的什么位置**：全局 `llm.thinking_arg` 指定，`llm.models.<用途>.thinking_arg` 可单独覆盖（2026-12-24 起有全局一项）。
  都没配时是顶层 `enable_thinking`（百炼的写法）。vLLM / SGLang 会忽略它并保持思考——实测自建 Qwen4 上带这个参数时 64 个 token 的预算全被思考吃掉、正文为空，
  自建 DeepSeek 上关思考的 translate / analysis / nl2sql 会带着思考跑——要写成 `chat_template_kwargs.enable_thinking`。
  现在文本与视觉都在 vLLM 上，全局配的就是这一项。只有换了供应商才需要动它，业务代码照旧不传。
- **哪些用途不思考（2026-12-09，按逐用途实测划分）**：思考、上下文、正文各占文本模型用量约 59%、31%、11%，
  而思考只在需要判断的地方有用。不思考的是 `translate`（正文翻译：译文照着原文写，不是推出来的；实测关思考后
  正文长度相同、数字无缺失，每次输出 token 从约 1.06 万降到 1,874、77 秒降到 11 秒）、`analysis`（文件名元数据：
  思考约 1,100 token 只为输出 55 token，30 个文件名对照字段大同小异）、`nl2sql`、`vision`。
  仍然思考的是 `agent` 和 `extract`（深度分析、结构化、产业链环节抽取）：产业链环节抽取 20 篇对照里，
  关思考后宏观、商品、消费类研报也被抽出环节，而提示词要求这类返回空列表。

### 1.3 用途路由（purpose 体系）

模型选择按「用途」解耦，代码不感知具体模型名，配置见 `config.yaml llm.models`：

```yaml
llm:
  enable_thinking: true          # Default for text models.
  max_tokens: 32768              # Shared reasoning and output budget.
  thinking_arg: chat_template_kwargs.enable_thinking   # Where vLLM reads the switch; llm.models.<purpose>.thinking_arg overrides
  models:
    default:   {model: DeepSeek-V4.1-Flash-1214}
    agent:     {model: DeepSeek-V4.1-Flash-1214}
    extract:   {model: DeepSeek-V4.1-Flash-1214}
    translate: {model: DeepSeek-V4.1-Flash-1214, enable_thinking: false}
    analysis:  {model: DeepSeek-V4.1-Flash-1214, enable_thinking: false}
    nl2sql:    {model: DeepSeek-V4.1-Flash-1214, enable_thinking: false, max_tokens: 4096}
    vision:    {model: Qwen4-35B-A3B-FP8, enable_thinking: false}
    embedding: {model: text-embedding-v3}
# 文本模型的地址与密钥在 .env: OPENAI_BASE_URL / OPENAI_API_KEY（自建 vLLM）
# vision 的地址与密钥在 .env: LLM_VISION_BASE_URL / LLM_VISION_API_KEY（自建 vLLM，不填 key 时会退回 OPENAI_API_KEY）
```

| 用途 | 场景 | 工厂函数 |
|------|------|---------|
| `default` | 兜底，未指定用途的一切 | `LLMClient()` 直构 |
| `agent` | 意图识别 L2、SQL 生成/解读、研报综合解读、扫描件解读 | `get_agent_llm()` |
| `extract` | 研报长文本结构化 JSON 提取（深度分析、结构化、产业链环节抽取） | `get_extract_llm()` |
| `translate` | 研报正文英译中，分片逐片调用 | `get_translate_llm()` |
| `analysis` | 文件名→机构/标的/行业/地区（LLM Analysis） | `get_analysis_llm()` |
| `nl2sql` | 自然语言转 SQL 快速路径 | `get_nl2sql_llm()` |
| `vision` | 图片型 PDF 逐页 OCR、图片理解 | `get_vision_llm()` |

**换模型只改 config.yaml 一处**；但 `.env` 的 `LLM_MODEL` 优先于 `llm.models.default.model`、只管 `default` 用途——
已命名用途在 config 里写了模型就以 config 为准，不会跟着 `LLM_MODEL` 走。所以整批换文本模型要改 config 的各用途**和** `.env`，
然后重启在线服务（2026-11-20、2026-12-18 两次都是这样换的）。换了服务商还要改 `.env` 的 `OPENAI_BASE_URL` / `OPENAI_API_KEY`，
并看一眼开关该放在请求的什么位置（`llm.thinking_arg`）——2026-12-24 换到自建 vLLM 时三样都变了（地址、模型名大小写、开关位置）。
每个用途还可单独覆盖 `api_key`/`base_url`（不同厂商混布，如 agent 用 Claude、extract 用 deepseek）：
- 配置项 `llm.models.<用途>.api_key / base_url`
- 或环境变量 `LLM_<用途>_API_KEY / LLM_<用途>_BASE_URL`

### 1.3 实现链路

```
调用方 (skill / api / tool)
   │ get_agent_llm() / get_vision_llm() ...
   ▼
core/llm.py LLMClient(purpose=...)
   │ core/config.py llm_model_for(purpose)   ← 用途→模型名
   │ core/config.py llm_model_override(purpose) ← 用途→key/base_url 覆盖
   ▼
OpenAI SDK (OpenAI-compatible: self-hosted vLLM)
```

## 二、历史问题与处理记录

| 问题 | 根因 | 处理方案 | 状态 |
|------|------|---------|------|
| 文本模型从百炼的 `deepseek-v4.1-flash-1214` 换到自建 vLLM 的 `DeepSeek-V4.1-Flash-1214`（用户指定内网地址） | 地址与模型名改在 `.env` 和 config 的六个文本用途；vLLM 忽略顶层 `enable_thinking`，关思考的 translate / analysis / nl2sql 会带着思考跑、小预算下正文为空 | 新增全局 `llm.thinking_arg`（用途级仍可覆盖），删掉 vision 上重复的一行；`evals/judge.py` 的开关改由客户端决定位置；流式记录同时数 `reasoning` 与 `reasoning_content`（vLLM 用前一个字段名，否则思考字数记成 0）。切换前与云端对读：8 道投研题关键数字逐题一致（本地共 95.6 秒，云端 151.5 秒）；16 个真实文件名各两轮，元数据六个字段两边都有共同取值；SQL、翻译、结构化三个用途正常。速度（流式实测）：开思考单路 1.6–3.5 秒完成 500–880 token（云端约 6 秒），关思考翻译 640–650 tok/s（云端 310–330），8 路并发合计 1091 tok/s（云端 894），1.35 万 token 输入 0.6 秒出首字（与云端相同） | 2026-12-24 配置已切换，在线服务下次启动生效 |
| 视觉用途改走自建 vLLM 的 `Qwen4-35B-A3B-FP8`（用户指定内网地址），此前是百炼 `qwen3.8-flash` | 按用途覆盖 `base_url`/`api_key`（地址在 `.env`，仓库不写）；vLLM 忽略顶层 `enable_thinking`，照原样发会带着思考跑、小预算下正文为空 | 新增 `llm.models.<用途>.thinking_arg` 决定开关放哪（默认不变），vision 配 `chat_template_kwargs.enable_thinking`；生产读图函数对带文字层的研报读 3 页：平均 9.7 秒，数字对文字层召回 100% / 98.8% / 100% | 2026-12-20 已上线 |
| 文本模型从 `deepseek-v4.1-flash-1017` 换到 `deepseek-v4.1-flash-1214` | 同系列新版本；六个文本用途在 config 里各写了一行模型名，`.env` 的 `LLM_MODEL` 只管 default | `config.yaml` 六处与 `.env` 的 `LLM_MODEL` 一起改，重启在线服务；服务商 `/models` 列表里有该名字 | 2026-12-18 已上线 |
| `.env` 设为 `-1017` 后，百炼仍收到旧模型调用 | 用途级模型配置优先用于已命名用途，在线实例也从独立发布目录读取配置 | 同步文本、视觉的用途配置和发布目录，重启在线服务 | 2026-11-20 已验证文本及读图调用 |
| deepseek-v4-flash 视觉调用返回"我没有收到图片" | 该模型在 dashscope 网关不接收图片输入（三种消息格式实测均失败） | 视觉用途独立路由到 qwen 多模态（purpose 体系由此建立） | ✅ 已修复 |
| deepseek 提取整批"解析失败"、content 为空 | 思考模型默认开思考，`max_tokens=200` 被思考过程耗尽，`finish_reason=length` | 当时方案=全局关思考；**2026-09-03 反转**：开最强思考 + `llm.max_tokens=16384` + client 统一注入（根因本就是预算太小，不是思考本身） | ✅ 已修复 (2026-09-03 重新定性) |
| qwen-flash 小模型元数据提取质量差（标的硬凑） | 模型能力 + prompt 规则弱 | 换回 deepseek-v4-flash + 规范化 prompt（词表约束），见 frontend/reports.md | ✅ 已修复 |
| 模型名散落各处硬编码 | 初版直接写死 | purpose 路由体系（本档 1.3），代码零模型名 | ✅ 本轮 |
| 英文原版研报提取出英文 core_view/key_points | prompt 未约束输出语言 | REPORT_EXTRACT_PROMPT / META prompt 显式「所有文本字段一律简体中文，英文必须翻译」 | ✅ 已修复 (2026-09-03) |
| 用途级 `max_tokens` 不生效（config 里 nl2sql 的 4096 是死键，实际按 32768 发） | `_default_kwargs()` 只读全局 `llm.max_tokens` | 先读 `llm.models.<用途>.max_tokens`，再退回全局 | ✅ 已修复 (2026-11-30) |
| 流式文本调用的 token 用量记成 0（研报抽取是用量大头） | `stream()` 没带 `stream_options.include_usage`，供应商不回 usage | 与 `stream_with_tools` 一致，默认带上 | ✅ 已修复 (2026-11-30) |
| 文件名元数据分析直连 SDK、自带 `_thinking_kwargs()` | 绕过 LLMClient 的统一注入，用途配置改了它不跟 | 改走 `get_analysis_llm()` | ✅ 已修复 (2026-11-30) |
| 翻译与文件名元数据一直开着最强思考：文本模型用量里思考占约六成，翻译一片 6,000 字符平均思考 1 万 token、耗时 77 秒 | 2026-09-03 全局开思考后没有按用途区分；翻译与深度提取共用 `extract` 用途，想单独关也关不了 | 新增 `translate` 用途并关思考，`analysis` 用途关思考（config 两行，工厂一处）；翻译对照 22 片：正文长度相同、数字无缺失（只是单位写法不同）；产业链环节抽取对照 20 篇后保持开思考 | 已实现（2026-12-09）；`tests/core/test_llm_client.py` 读真实 config 守住这两个开关 |

## 三、调用规范（新代码必读）

1. **不要在业务代码里写模型名**——用 `get_*_llm()` 工厂，用途路由自动解析
2. **不要在业务代码里传 `enable_thinking`/`max_tokens`**——LLMClient 按 config 统一注入
   （优先级见 1.2）；调用途嫌慢/要静音在 config 里按用途覆盖
3. 新增用途：config.yaml 加 `llm.models.<新用途>` + `core/llm.py` 加工厂函数，两处各一行
4. 视觉调用成本敏感（每页一次）：单册页数上限护栏（默认 10 页）
5. 面向用户的输出（提取结果/解读）：prompt 里显式要求简体中文


### 2026-11-12 历史问题与处理记录补充

| 根因 | 处理方案 | 验证 |
|---|---|---|
| 用途级 api_key/base_url 优先取 YAML，违背 env > YAML | 恢复环境变量优先，支持仅环境变量覆盖 | 配置读取检查与全目录回归通过 |

模型工厂示例 max_tokens 与项目约定统一为 32768。
