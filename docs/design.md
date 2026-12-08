# MOSS 桌宠：AI 科技情报员（设计方案）

> 项目目录：`D:\MyPet`　|　平台：Windows　|　技术栈：Python + PySide6 + Gemini + ChromaDB

## 1. 已确认的决策

| # | 主题 | 决策 |
|---|------|------|
| 1 | 形态 | 桌面软件桌宠（透明、无边框、置顶的动画角色） |
| 2 | 触发 | 随开机自启 → 当天还没有报告就自动生成；点击可以手动刷新 |
| 3 | 信息源 | RSS / 官方 API（HN、arXiv、GitHub Trending、HuggingFace、各大厂博客、量子位/机器之心等）+ LLM 筛选 |
| 4 | LLM | Google Gemini（总结、对话、Embedding、Google Search Grounding 联网搜索） |
| 5 | 输出 | 按日期生成 Markdown 和 HTML，存到 `D:\MyPet\data\reports\`，桌宠弹出气泡提醒，点击即可打开 |
| 6 | 报告结构 | 今日头条 Top5 → 模型发布 → 产品/应用 → 开源项目 → 论文 → 行业/融资；全中文，每条带一句话摘要和原文链接 |
| 7 | 技术栈 | Python 全栈，PySide6 和采集/总结模块跑在同一个进程（耗时任务放到 QThread） |
| 8 | 交互 | 状态驱动动画 + 屏幕上走动/睡觉/随机动作 + 右键菜单 + 对话 |
| 9 | 外观 | AI 生成的原创角色 PNG 序列帧；**皮肤包可替换** |
| 10 | 对话能力 | 当日报告问答 + 联网搜索 + 历史库检索 + 日常闲聊，人设带记忆 |
| 11 | 向量库 | ChromaDB（本地）+ Gemini Embedding；入库单位是资讯条目和报告段落；元数据包含日期/板块/来源；可以导入 MD/HTML/TXT/PDF 文件夹 |
| 12 | 记忆 | 三层：短期对话原文 + 长期提炼记忆（向量库）+ 人设文件（固定核心 + 可演化的“关系/印象”）；都可以查看/编辑/删除 |
| 13 | 节奏 | 分 5 个阶段交付，每个阶段都能单独运行 |
| 14 | 网络 | 在国内，有代理：国外源和 Gemini 走 HTTP 代理，国内源直连（按域名分流，可配置） |
| 15 | 人设 | 名字 **MOSS**，戴圆眼镜的白色小机器人，好奇、有点调皮，爱吐槽科技圈；称呼用户为 **“B0SS”** |

## 2. 架构

```mermaid
flowchart TD
    subgraph UI["桌宠层 (PySide6)"]
        Pet["PetWindow 动画状态机"]
        Bubble["气泡通知"]
        Chat["对话面板"]
        Menu["右键菜单 / 设置 / 记忆管理"]
    end
    subgraph Core["核心服务"]
        Sched["调度器: 启动检查 / 手动刷新"]
        Fetch["采集器: RSS / API 适配器"]
        Sum["总结器: 去重 / 分类 / 生成日报"]
        Render["渲染器: MD 到 HTML"]
        Agent["对话 Agent: 工具调用"]
        Mem["记忆管理"]
    end
    subgraph Store["本地存储 D:/MyPet/data"]
        Reports["reports/*.md, *.html"]
        Raw["raw/YYYY-MM-DD.json"]
        Chroma["ChromaDB: news / reports / memories"]
        Persona["persona.yaml"]
    end
    Gemini["Gemini API (经代理)"]

    Sched --> Fetch --> Sum --> Render --> Reports
    Fetch --> Raw
    Sum --> Chroma
    Pet --> Sched
    Chat --> Agent
    Agent -->|"today_context / search_history / web_search"| Chroma
    Agent --> Gemini
    Sum --> Gemini
    Agent --> Mem --> Chroma
    Mem --> Persona
```

## 3. 目录结构（规划）

```
D:\MyPet\
├─ config.yaml            # API Key 引用、代理、信息源、调度、皮肤
├─ main.py
├─ moss/
│  ├─ app/                # PySide6: pet_window, state_machine, bubble, chat_panel, tray, settings
│  ├─ collect/            # sources/*.py 适配器 (hn, arxiv, github_trending, hf, rss_generic)
│  ├─ digest/             # dedupe, classify, summarize, render (jinja2 -> html)
│  ├─ knowledge/          # chroma_store, embed, importer (md/html/txt/pdf)
│  ├─ agent/              # chat_agent, tools, memory, persona
│  └─ net.py              # 代理分流 HTTP 客户端
├─ skins/default/         # skin.json + idle/walk/sleep/work/done/error/talk 帧
├─ data/                  # reports/, raw/, chroma/, chat_logs/, persona.yaml
└─ docs/design.md
```

## 4. 关键流程

**日报生成**
1. 并发抓取所有源，获取过去 24 小时的条目，原始数据保存到 `raw/日期.json`
2. 按 URL 和标题相似度做规则去重 → Gemini 批量打分（重要度）+ 分类到 6 个板块
3. Gemini 按模板生成中文日报，Top5 带稍长的解读 → 渲染 HTML
4. 条目和报告段落写入 ChromaDB → 桌宠切到 `done` 状态并弹出气泡：“B0SS，今日 AI 早报已就绪！”

**对话（Gemini 函数调用）**
- `get_today_report()`：取今日报告和原始条目
- `search_history(query, date_from, date_to)`：ChromaDB 检索
- `web_search(query)`：Google Search Grounding
- `recall_memory(query)`：长期记忆检索
- 会话结束（闲置 N 分钟或关闭面板）后：提炼记忆 → 写入 `memories`；每过 K 次会话，更新一次 persona 的“关系/印象”段落

**皮肤包规范**：`skins/<name>/skin.json` 声明每个动作的帧目录、帧率、是否循环、锚点和尺寸；状态机只认动作名，所以换皮肤不用改代码。

## 5. 分阶段交付

| 阶段 | 内容 | 验收标准 |
|------|------|----------|
| 1 | 采集 + 日报生成（CLI） | `python -m moss.digest` 生成当天 MD/HTML，内容质量合格 |
| 2 | 桌宠窗口、动画状态机、走动/睡觉、右键菜单、气泡、开机自启 | 开机后 MOSS 出现，自动生成日报并提醒 |
| 3 | ChromaDB + 每日入库 + 历史导入 | 能导入文件夹，检索结果相关 |
| 4 | 对话面板 + 工具调用 + 联网 + 三层记忆 + 记忆管理界面 | 能问答今日/历史/实时问题，能记住 B0SS 的偏好 |
| 5 | AI 生成 MOSS 素材、换肤、PyInstaller 打包 exe | 双击 exe 就能运行，替换皮肤包立即生效 |

## 6. 需要你准备的

> [!IMPORTANT]
> - **Gemini API Key**（https://aistudio.google.com 获取），存在环境变量 `GEMINI_API_KEY` 里，不写进配置文件
> - **代理地址**，例如 `http://127.0.0.1:7890`
> - 本机已安装 **Python 3.11+**

## 7. 风险与注意

> [!WARNING]
> - GitHub Trending 没有官方 API，需要解析网页，可能失效；适配器单独隔离，坏了不影响整体。
> - Gemini 免费额度有速率限制：日报阶段会批量合并请求，Embedding 走批量接口。
> - AI 生成的序列帧前后一致性有限，第一版动作可以做得简单一些（2–4 帧），以后靠换肤升级。
