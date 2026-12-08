# MOSS · AI 科技情报桌宠（桌面应用版）

戴圆眼镜的白色小机器人 **MOSS**，融合了**现代桌面应用主界面**与**常驻桌面小宠物**双形态：每天自动搜集 AI 科技圈资讯并生成中文日报，沉淀到本地 ChromaDB 向量知识库，支持悬浮/主窗口对话、Google 联网搜索、三层记忆演化与多套皮肤切换。

## 安装与启动

### 方式 1：标准 Windows 安装向导（推荐）
- 运行 [MOSS-Setup-2.6.0.exe](dist/MOSS-Setup-2.6.0.exe)，按向导安装即可（可选创建桌面快捷方式与开机自启，自带卸载程序）。

### 方式 2：绿色独立版
- 直接双击 `dist\MOSS\MOSS.exe` 启动（或使用已创建在**桌面**与**开始菜单**的 `MOSS` 快捷方式）。
- 同级目录可随时编辑 `config.yaml` 或向 `skins\` 添加新皮肤包。

### 方式 3：从源码运行
```powershell
cd D:\MyPet
.\.venv\Scripts\python.exe main.py            # 打开主窗口 + 桌面小宠物
.\.venv\Scripts\python.exe main.py --minimized # 静默启动（仅桌面小宠物 + 托盘）
```

## 交互说明
- **主界面左侧导航**：今日与历史日报阅读（支持收藏/书签、周月报导出、应用内原文伴读与语音播报）、和 MOSS 对话（支持附件、拖拽图片/文档、截图提问、网页链接直读与语音朗读）、知识库检索与导入、记忆与人设管理、陪伴与提醒（番茄钟 + 健康提醒 + 勿扰模式）、皮肤与主题（默认 **深空霓虹** / 经典浅色双主题切换，支持一键上传自定义窗口主题与桌宠皮肤）、应用设置（含原文阅读模式、多模型路由、全局快捷键与语音引擎配置）。
- **应用内原文阅读器**：点击日报、收藏夹、对话或知识库中的任意原文链接，默认直接在 MOSS 窗口内展示完整网页（亦可在「应用设置」切换回系统外部浏览器），顶部提供 `返回`、`后退 / 前进`、`问 MOSS 这篇`、`收藏`、`－ 缩小 / 100% / ＋ 放大` 与 `外部浏览器`。
- **自定义外观**：详见 [外观自定义指南](docs/APPEARANCE_GUIDE.md)，在「皮肤与主题」页点击 **上传窗口主题** 或 **上传桌宠皮肤** 即可直接导入背景图、序列帧目录或 `.zip` 包。
- **关闭主窗口**：自动收起到桌面小宠物和系统托盘（不退出程序）；点小宠物或托盘图标随时唤回；右键菜单选 **“❌ 退出 MOSS”** 才会真正退出。
- **桌宠快捷操作**：
  - **左键单击**：唤醒 MOSS / 直接打开对话页（刚出新日报时直达今日日报）
  - **左键双击**：打开今日日报（未生成则立刻开始搜集）
  - **左键拖动**：移动到屏幕任意位置（自动记住坐标）
  - **文件拖放**：直接把图片、PDF、Markdown 或代码文件拖到小宠物或对话窗口即可提问
  - **全局快捷键**：`Alt+M` 随时唤起 MOSS 对话，`Alt+Shift+M` 框选截图提问（可在「应用设置 → 模型与快捷键」自定义）
  - **右键菜单**：打开主界面、截图问 MOSS、切换皮肤、开关自由走动/置顶/开机自启等

## 多模型路由（v2.2）
在 `config.yaml` 或「应用设置 → 模型与快捷键」中可为**日报总结**与**对话助手**分别指定模型配置（支持 Gemini、DeepSeek、通义千问 Qwen、本地 Ollama 及自定义 OpenAI 兼容接口）。非 Gemini 模型联网搜索时若配置了 `GEMINI_API_KEY` 会优先复用 Google Search Grounding，否则自动降级 DuckDuckGo 搜索。

## 重新打包
```powershell
cd D:\MyPet
.\.venv\Scripts\python.exe build_exe.py        # 打包 dist\MOSS\MOSS.exe
.\.venv\Scripts\python.exe build_installer.py  # 构建 dist\MOSS-Setup-2.6.0.exe
```

## 命令行工具
```powershell
cd D:\MyPet
.\.venv\Scripts\python.exe -m moss.digest --force --open   # 生成/查看今日日报
.\.venv\Scripts\python.exe -m moss.knowledge stats           # 查看知识库统计
.\.venv\Scripts\python.exe -m moss.knowledge import "D:\你的历史笔记目录"
.\.venv\Scripts\python.exe -m moss.agent --once "今天开源榜有什么热门项目？"
```

设计文档：`docs/design.md` · v2.0 增强方案：`docs/design_v2.md`
