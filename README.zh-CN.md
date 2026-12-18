[English](README.md) | **简体中文**

# Anatomy Director Skill

一个独立、采用 MIT 协议开源的 **Agent Skill**，让 AI 编程与研究智能体能够以编程方式操控基于 [FreedomIntelligence/BodyVista](https://github.com/FreedomIntelligence/BodyVista) 的本地离线 **3D 人体解剖与肌肉动力学工作室**。

智能体不再仅靠纯文本解释肌肉、神经和关节力学，而是可以在 **2,900 个 3D 解剖模型**中精确检索结构 ID，构建声明式 `SceneSpec` JSON 解剖视图，**实时同步浏览器交互视口**，并在本地**渲染干净的 1280×800 PNG 截图**。

---

## 安装指南

本工具的安装分为**两个独立层级**：

1. **Skill 文件**（本仓库：[SKILL.md](SKILL.md)、[SETUP.md](SETUP.md)、[references/scene-spec.md](references/scene-spec.md)、`patches/`、`overlay/`、`scripts/setup.py`）—— 放入 AI Agent 的 skills 目录中，使智能体具备检索解剖结构、编排 `SceneSpec` JSON 和驱动 3D 视口的能力。
2. **本地 BodyVista 引擎**（通过 `python scripts/setup.py` 一次性初始化至 `~/.bodyvista-agent` 或 `$BODYVISTA_HOME`）—— 克隆固定版本的上游 `FreedomIntelligence/BodyVista`，应用最小 3 处 Hook 补丁，同步 `overlay/`，在 `<target>/.venv` 中配置 Playwright，构建 Vite 前端产物，并生成本地 SQLite FTS5 全文检索索引。

### 安装档位说明

| 档位 | 安装命令 | 体积与耗时 | 包含能力 |
|---|---|---|---|
| **默认静态模式** | `python scripts/setup.py` | 约 30–60 秒（无需下载 600 MB 数据包） | 全部 **2,900 个静态 3D 解剖结构**（覆盖 12 大人体系统）、中/英/日三语与健身别名检索、浏览器 WebSocket/SSE 实时联动、无头 1280×800 PNG 渲染 |
| **可选动力学模式** | `python scripts/setup.py --with-motion` | 额外约 600 MB 可选下载 | 包含以上全部能力，**并增加 100 组经验证的 MuJoCo 肌肉运动与肌力/关节力矩计算案例**（支持 `search-motion`、`motion-forces` 及 `mode: "motion"` 动态回放）。脚本幂等，可随时按需追加安装。 |

**前置依赖**：Git、Node.js 20+（推荐 22.12+）、Python 3.9+，以及本地 Chrome 或 Edge 浏览器*（可选，用于无头 PNG 渲染，避免额外下载 300 MB Chromium）*。完整参数与排障说明见 [SETUP.md](SETUP.md)。

---

### 方式一（推荐）：直接复制提示词给你的 AI Agent

将下方提示词完整复制并发送给 **Claude Code、Codex、Cursor、Antigravity 或 Orca**：

```text
请帮我从 https://github.com/Waiiicha/anatomy-director-skill 安装 Anatomy Director Skill 到我的 Agent skills 目录。
然后按照该 skill 目录中的 SETUP.md，运行 `python scripts/setup.py` 初始化本地 BodyVista 引擎（先使用默认静态模式即可；如需约 600 MB 的 100 组肌肉运动与肌力计算包，后续再加 `--with-motion`）。
安装完成后，请在 4173 端口启动本地 director 服务，并执行一次端到端测试：渲染一张左侧梨状肌（left piriformis）、左侧臀中肌（left gluteus medius）与左侧坐骨神经（left sciatic nerve）的 3D 解剖视图（隐藏遮挡的表层臀大肌和皮肤，保留半透明骨骼参考），最后把生成的 PNG 路径和 http://127.0.0.1:4173/ 实时访问链接返回给我。
```

---

### 后续追加 100 组肌肉运动与肌力计算库

> [!TIP]
> 如果此前只安装了**默认静态模式**，后续随时可以追加安装 **100 组经验证的 MuJoCo 肌肉运动与肌力/关节力矩计算库**（约 600 MB），无需重新克隆 BodyVista，也无需重新构建前端。

#### 直接复制提示词给你的 AI Agent

将下方提示词完整复制并发送给 **Claude Code、Codex、Cursor、Antigravity 或 Orca**：

```text
请为我现有的本地 BodyVista 工作区追加安装 Anatomy Director Skill 的可选 100 组肌肉运动与肌力计算库（约 600 MB）。
请针对我现有的本地 BodyVista 工作区运行 `python <skill-dir>/scripts/setup.py --with-motion --skip-build`（保留现有静态 3D 解剖配置，跳过重新克隆和前端重建；若工作区位于自定义路径且未设置 `BODYVISTA_HOME`，请附带 `--target <dir>`）。
安装并校验完成后，请通过 `anatomy_tool.py motion-forces --case dumbbell_curl_2kg --top 10 --json` 验证 `dumbbell_curl_2kg` 的肌肉受力数据，并渲染一张 `dumbbell_curl_2kg` 在 `phase: 0.5` 时的 `mode: "motion"` 3D 测试快照，最后将主要肌肉受力摘要、生成的 PNG 路径以及 http://127.0.0.1:4173/ 实时访问链接返回给我。
```

#### 一行手动 CLI 命令

```bash
python <skill-dir>/scripts/setup.py --with-motion --skip-build
```

- **幂等且跳过重建**：该命令完全幂等，直接复用现有的本地 BodyVista 仓库与已编译的 `dist/` 前端产物，跳过重新克隆与 `npm ci` / `npm run build`，仅下载并校验 100 组肌肉运动与肌力计算数据包（约 600 MB）并更新本地索引。
- **自定义路径说明**：如果当初将 BodyVista 安装到了自定义目录（且终端未设置 `BODYVISTA_HOME`），请在命令中补充 `--target <dir>`（例如：`python <skill-dir>/scripts/setup.py --target "$HOME/.bodyvista-agent" --with-motion --skip-build`）。

---

### 方式二：通过 `npx skills` CLI 安装

1. 将 Skill 文件安装到对应的 Agent 环境：

   ```bash
   npx skills add Waiiicha/anatomy-director-skill
   ```

2. 初始化本地 BodyVista 引擎（将 `<skill-dir>` 替换为实际安装路径，通常为 `~/.agents/skills/anatomy-director-skill` 或 `~/.claude/skills/anatomy-director-skill`）：

   ```bash
   # 默认静态模式（约 30-60 秒，2,900 个 3D 结构）
   python <skill-dir>/scripts/setup.py

   # 可选：同时安装约 600 MB 的 100 组肌肉运动与肌力计算数据包
   python <skill-dir>/scripts/setup.py --with-motion
   ```

3. 启动本地 director 服务（可选，Agent 在调用时也会自动按需启动）：

   ```bash
   python ~/.bodyvista-agent/scripts/anatomy_tool.py serve --port 4173 --background
   ```

---

### 方式三：手动 `git clone` 安装

#### 1. 将 Skill 仓库克隆到 Agent 的 skills 目录

| Agent / 运行环境 | 目标 Skill 目录 |
|---|---|
| **Claude Code** | `~/.claude/skills/anatomy-director-skill` |
| **通用标准 / Antigravity / Cursor / `npx skills`** | `~/.agents/skills/anatomy-director-skill` |
| **Codex** | `~/.codex/skills/anatomy-director-skill` |
| **Orca Bot / 工作区** | `<bot-or-workspace>/skills/anatomy-director-skill` |

示例（请按实际使用的 Agent 调整目标目录）：

```bash
git clone https://github.com/Waiiicha/anatomy-director-skill.git ~/.agents/skills/anatomy-director-skill
cd ~/.agents/skills/anatomy-director-skill
```

#### 2. 初始化本地 BodyVista 引擎

```bash
# 默认静态模式（约 30-60 秒，默认安装至 ~/.bodyvista-agent 或 $BODYVISTA_HOME）
python scripts/setup.py

# 可选：包含约 600 MB 的 100 组肌肉运动与肌力计算包
python scripts/setup.py --with-motion
```

如需通过 `--target` 或 `BODYVISTA_HOME` 自定义本地引擎安装路径：

```bash
# macOS / Linux
export BODYVISTA_HOME="$HOME/.bodyvista-agent"
python scripts/setup.py --target "$BODYVISTA_HOME"

# Windows PowerShell
$env:BODYVISTA_HOME = "$HOME\.bodyvista-agent"
python scripts/setup.py --target "$env:BODYVISTA_HOME"
```

#### 3. 启动本地服务

```bash
python ~/.bodyvista-agent/scripts/anatomy_tool.py serve --port 4173 --background
```

在浏览器中打开 `http://127.0.0.1:4173/`，即可实时查看与 Agent 联动的交互式 3D 解剖视口。

#### 4. 用自然语言提示词验证可用性

你可以直接向 Agent 发送如下指令进行验证：

- *“从左后视角展示左侧梨状肌、臀中肌和坐骨神经的 3D 解剖关系，隐藏表层臀大肌，并保留半透明骨骼参考。”*
- *“用 3D 视图展示右侧肩袖肌群（冈上肌、冈下肌、小圆肌、肩胛下肌）与半透明肩胛骨、肱骨的附着关系。”*
- *（已安装 `--with-motion` 时）“查询 2 kg 哑铃弯举中肌力排名前 10 的肌肉数据，并渲染对应的运动生物力学视图。”*

---

## 直接 CLI 调用示例

本地 BodyVista 引擎初始化完成后，Agent 或用户均可直接调用 `anatomy_tool.py`：

```bash
# 检索精确的结构 ID（支持中文、英文、日文与健身/康复常用别名）
python ~/.bodyvista-agent/scripts/anatomy_tool.py search-structure --query "梨状肌" --side left --json
python ~/.bodyvista-agent/scripts/anatomy_tool.py search-structure --query "gluteus medius" --side left --json
python ~/.bodyvista-agent/scripts/anatomy_tool.py search-structure --query "sciatic nerve" --side left --json

# 向已打开的 http://127.0.0.1:4173/ 浏览器标签页实时推送解剖场景
python ~/.bodyvista-agent/scripts/anatomy_tool.py direct \
  --spec '{"mode":"anatomy","focus_ids":["z_e01a17dc1047a0ba","z_252b39f05350ea70"],"role_colors":{"primary":{"ids":["z_e01a17dc1047a0ba"],"label":"左侧梨状肌"},"nerve":{"ids":["z_252b39f05350ea70"],"label":"左侧坐骨神经"}},"hide_ids":["z_db4c9d48439b4b69"],"hide_systems":["skin"],"context_mode":"skeleton_translucent","camera":"posterior_left","lang":"zh","caption":{"title":"左髋深层：梨状肌与坐骨神经"}}'

# 渲染干净的 1280x800 PNG 截图
python ~/.bodyvista-agent/scripts/anatomy_tool.py render \
  --spec '{"mode":"anatomy","focus_ids":["z_e01a17dc1047a0ba","z_252b39f05350ea70"],"role_colors":{"primary":{"ids":["z_e01a17dc1047a0ba"],"label":"左侧梨状肌"},"nerve":{"ids":["z_252b39f05350ea70"],"label":"左侧坐骨神经"}},"hide_ids":["z_db4c9d48439b4b69"],"hide_systems":["skin"],"context_mode":"skeleton_translucent","camera":"posterior_left","lang":"zh","caption":{"title":"左髋深层：梨状肌与坐骨神经"}}' \
  --out tmp/piriformis_sciatic.png
```

安装 `--with-motion` 后，还可查询 MuJoCo 肌力与关节力矩量化数据：

```bash
python ~/.bodyvista-agent/scripts/anatomy_tool.py search-motion --query "dumbbell curl" --json
python ~/.bodyvista-agent/scripts/anatomy_tool.py motion-forces --case dumbbell_curl_2kg --top 10 --json
```

---

## 架构设计

本仓库**不分发任何上游 BodyVista 源码、3D 网格、贴图或 Release 二进制资产**，通过极简补丁 + 覆盖层设计保持轻量化（整体小于 250 KB）：

```text
anatomy-director-skill/
├── SKILL.md                      # 标准 Agent Skill 工作流与触发说明
├── SETUP.md                      # 自动化安装与手动/自愈接入指南
├── references/
│   └── scene-spec.md             # 完整的声明式 SceneSpec JSON 协议规范
├── patches/
│   └── bodyvista-hooks.patch     # 面向 BodyVista 的约 15 行最小 unified diff 补丁
├── overlay/
│   ├── src/director/             # 浏览器端 SceneSpec 运行时、WebSocket/SSE 桥接与洁净 UI 样式
│   ├── data/fitness_aliases.json # 中英双语健身与康复解剖结构/动作别名表
│   └── scripts/
│       ├── director_server.py    # 统一本地 HTTP + RFC 6455 WebSocket + SSE 服务
│       └── anatomy_tool.py       # SQLite FTS5 检索、Director CLI 与 Playwright 渲染器
└── scripts/
    └── setup.py                  # 跨平台幂等安装器（自动创建 .venv 并支持分阶段安装动力学包）
```

### 工作原理

1. **最小上游补丁（[patches/bodyvista-hooks.patch](patches/bodyvista-hooks.patch)）**：仅在锁定为已验证提交 `166c94b5f80bf371cba0295467427ed8c14edddf` 的 `FreedomIntelligence/BodyVista` 中接入 3 个 Hook 点（涉及 `src/main.js`、`src/muscle-workspace.js`、`.gitignore`）。若后续上游版本行号变动，[SETUP.md](SETUP.md) 提供了完整的自愈指南，任何 Agent 均可在 2 分钟内手动重接这 3 个 Hook。
2. **分阶段离线安装（[scripts/setup.py](scripts/setup.py)）**：
   - **默认静态模式（`python scripts/setup.py`）**：克隆锁定的 BodyVista 仓库，应用补丁，同步 `overlay/`，在 `<target>/.venv` 安装 `playwright`，通过 Vite 构建 `dist/`，并为全部 **2,900 个解剖结构**建立 SQLite FTS5 索引（约 30–60 秒，无需下载 600 MB 资产）。
   - **可选动力学模式（`--with-motion`）**：额外调用上游 `tools/install-motion-lab.py --download` 与 `--check`，下载并校验 **100 组 MuJoCo 肌肉运动案例**（约 600 MB），启用量化肌力/力矩查询与动态回放。
3. **优雅降级**：通过 `<target>/.venv` 中的 Playwright 优先调用本机已安装的 Chrome 或 Microsoft Edge（避免额外下载 300 MB 浏览器）。即使环境缺少 Playwright 或浏览器，`search-structure`、`search-motion`、`serve`、`direct` 以及可复现的 `?director=...` 深链接仍可正常工作，仅 `render` 返回结构化 JSON 安装提示。

---

## 平台与 Agent 兼容性

- **操作系统**：Windows、macOS、Linux（Python 3.9+、Node.js 20+、Git）。
- **Agent 框架**：纯标准 Agent Skill 形态（[SKILL.md](SKILL.md) + [SETUP.md](SETUP.md) + [references/scene-spec.md](references/scene-spec.md) + CLI），无需配置 MCP Server。兼容 Claude Code、Codex、Cursor、Antigravity、Orca、OpenClaw 以及任何支持 skill 目录的智能体平台。

---

## 许可证与第三方数据归属

- **本仓库**：[MIT License](LICENSE)。
- **上游 BodyVista**：[FreedomIntelligence/BodyVista](https://github.com/FreedomIntelligence/BodyVista)（MIT License），由用户在安装阶段自行拉取。
- **3D 解剖数据集**：Z-Anatomy（CC BY-SA 4.0，Lluís Vinent 及贡献者）、BodyParts3D / DBCLS、Dental Scope、OpenStax Anatomy and Physiology 2e 与 MS-Human-700 运动资产 —— 逐项来源归属详见 [LICENSE](LICENSE) 及上游 `catalog.json`。
- **仅限教学与研究用途** —— 不可用于临床诊断或医疗决策。
