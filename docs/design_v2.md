# MOSS v2.0 功能增强设计方案

> 基于 v1.0.0（`D:\MyPet`）迭代　|　保持「现代桌面主界面 + 常驻桌宠」双形态　|　分 4 个里程碑交付

## 1. 已确认的 v2.0 决策

| # | 模块 | 决策 |
|---|------|------|
| 1 | 升级方向 | **情报增强** + **效率助手进化** + **语音与桌面陪伴**（暂不做外部平台推送） |
| 2 | 情报个性化 | 兴趣关键词加权 + 屏蔽词 + 日报内收藏/稍后阅读 + 可视化信息源管理（无需手改 yaml） |
| 3 | 周报 / 月报 | **纯手动触发**（界面点选生成本周周报 / 本月月报 / 自定义日期范围复盘），同样输出 MD/HTML 并入 ChromaDB |
| 4 | 语音播报 (TTS) | **默认关闭、按需导入**：插件化多引擎架构——内置轻量 `edge-tts` + 本地 ONNX 模型包目录导入（`voices/`，如 Sherpa-ONNX / Piper，不打进 exe）+ 自定义 HTTP TTS 接口（兼容 GPT-SoVITS / CosyVoice / Fish-Speech）；手动点“🔊”播报早报或单条回复 |
| 5 | 陪伴与提醒 | 轻量不打扰：番茄钟（专注/休息可调）+ 可开关的久坐/喝水/护眼提醒 + 早晚/节日气泡问候，带勿扰模式 |
| 6 | 多模态精读 | 聊天窗附件 + **直接把图片/PDF/MD/TXT 拖到桌面小 MOSS 身上秒读** + 粘贴 URL 自动抓正文精读 + **一键框选屏幕截图提问** |
| 7 | 多模型与热键 | 统一 LLM 适配层（Gemini + OpenAI 兼容：DeepSeek / 通义千问 / Ollama / 自定义），支持**按任务分模型**（日报 vs 对话各自选模型）；Windows 原生全局快捷键 `Alt+M`（唤起对话）与 `Alt+Shift+M`（截图提问），可改/可关 |
| 8 | 交付节奏 | **v2.1 情报增强 → v2.2 效率助手 → v2.3 语音与陪伴 → v2.4 全量测试与打包 `MOSS-Setup-2.0.0.exe`** |

## 2. 架构扩展概览

```mermaid
flowchart TD
    subgraph UI["主界面 + 桌宠 (PySide6)"]
        Main["MainWindow 新增: 收藏/周月报 / 信息源 / 语音 / 番茄钟提醒"]
        Pet["PetWindow 新增: 接收文件拖放 + 提醒气泡 + 问候"]
        Snip["ScreenSnipper 框选截图浮层"]
        HK["Win32 RegisterHotKey: Alt+M / Alt+Shift+M"]
    end
    subgraph Core["核心能力扩展"]
        LLM["LLM 路由层: GeminiProvider + OpenAICompatProvider\n按任务拆分: digest / chat"]
        Period["周期复盘: weekly / monthly 趋势总结"]
        Reader["精读工具: URL 正文抓取 + PDF/MD 提取 + 原生看图"]
        TTS["TTS 插件引擎: edge-tts / local ONNX (voices/) / HTTP API"]
        Comp["陪伴调度: 番茄钟 + 久坐喝水护眼 + 节日早晚问候"]
    end
    subgraph Store["D:/MyPet/data & voices"]
        Fav["bookmarks.json"]
        Periodic["reports/weekly-*.md, monthly-*.md"]
        Voices["voices/<pack>/voice.json + *.onnx"]
        Audio["audio_cache/*.mp3, *.wav"]
    end

    HK --> Main
    HK --> Snip --> Main
    Pet -->|"拖入文件"| Main
    Main --> Period --> Periodic
    Main --> Fav
    Main --> LLM
    Main --> Reader --> LLM
    Main --> TTS --> Voices
    TTS --> Audio
    Comp --> Pet
```

## 3. 四阶段规划

- **v2.1 情报增强**：关键词加权与屏蔽、日报收藏夹（`bookmarks.json`）、可视化信息源管理、手动生成周报/月报（`moss/digest/periodic.py`）并入 ChromaDB。
- **v2.2 效率助手进化**：统一 LLM 路由层（Gemini + OpenAI 兼容 + 按任务分模型）、拖入文件到窗口/小宠物精读、网页 URL 抓取工具、`ScreenSnipper` 截图提问、`Alt+M` / `Alt+Shift+M` 全局热键。
- **v2.3 语音与桌面陪伴**：插件化 TTS（`edge-tts` / 本地 ONNX 目录导入 / 自定义 HTTP TTS）+ 番茄钟、久坐喝水护眼提醒、早晚与节日问候、勿扰开关。
- **v2.4 全量回归与打包**：单元测试全量通过，重建 `dist\MOSS\MOSS.exe` 与 `dist\MOSS-Setup-2.0.0.exe`。
