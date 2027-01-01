<p align="center">
  <a href="README.md">🇷🇺 Русский</a> ·
  <a href="README.en.md">🇬🇧 English</a> ·
  <a href="README.de.md">🇩🇪 Deutsch</a> ·
  <b>🇨🇳 中文</b>
</p>

<p align="center">
  <img src="assets/banner_v051.png" alt="Home Finance Bot v0.5.1-beta" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v0.5.1--beta-10b981?style=flat-square" alt="Version">
  <img src="https://img.shields.io/badge/python-3.11+-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/aiogram-3.x-2ca5e0?style=flat-square&logo=telegram&logoColor=white" alt="aiogram">
  <img src="https://img.shields.io/badge/Docker-ready-2496ed?style=flat-square&logo=docker&logoColor=white" alt="Docker">
  <img src="https://img.shields.io/badge/SQLite-WAL-003b57?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite WAL">
</p>

# Home Finance Bot (`v0.5.1-beta`)

一款用于家庭共同记账、日常事务规划与同步的 Telegram 机器人。基于 **Telegram + Google Sheets + Google Calendar + SQLite (WAL)** 部署在您自己的 VPS 上。

机器人完全通过**单个 `.env` 文件**进行配置，无需修改代码。支持 1 人、2 人或多位家庭成员共同使用，并提供即时双向通知。

## `v0.5.1-beta` 新特性

* **紧凑型 `4 × 2` 菜单与功能中心（Hubs）** — 重新设计了底部键盘：高频操作一键直达，其余功能整合至 **💰 财务**、**🏠 居家与生活** 和 **🛒 购物与食谱** 三个中心，并更新了快捷 `/` 命令列表。
* **智能文本与语音解析（信用卡与还款）** — 支持自然语言识别各银行信用卡，以及信用卡还款与最低还款额指令。还款会自动减少信用卡欠款而不会在“支出”表中重复记账，如有手续费或利息可通过独立按钮补录。
* **18 个带图标的精简分类与 Top-8 推荐** — 新增 **个人护理与美妆** 和 **宠物** 分类（公开 Google 表格模板已同步更新）；输入时优先展示最常用的 8 个分类，其余收纳在“全部分类”按钮下。
* **分类自动记忆** — 机器人会记住您常将特定商家或关键词归入哪个分类，下次快速文字或语音记账时自动匹配。
* **食谱库与每周菜单 (`/menu`)** — 内置 15 道家常菜谱，支持分类筛选翻页、按菜名或食材搜索，以及一键将食材导入共享购物清单。
* **内置安全防护（`SecurityMiddleware` 与 `global_error_handler`）** — 对所有消息和按钮启用全局白名单（`ALLOWED_USER_IDS`）、滑动窗口防刷屏（10 秒内最多 20 次操作）、下载到内存前 15 MB 文件大小上限，以及安全的全局异常捕获（错误写入系统日志而不向聊天暴露内部细节）。
* **即时修改、动态加载动画与 `0.5.1` 修复** — 在记账确认卡片上可直接修改金额、分类或支付方式；`LiveLoader` 进度动画覆盖语音、二维码小票、`/today` 和报表。修复了从“居家与生活”中心打开年度目标、`/today` 读取 Google Sheets 卡顿、多行备忘录/待办输入以及新分类匹配问题。

<p align="center">
  <img src="assets/hubs_v051.png" alt="Home Finance Bot v0.5.1-beta 功能中心" width="92%">
</p>

## 核心功能

### 财务与预算

* **快速记账：** 支持单行文字、**语音消息**或**小票二维码照片**录入，保存前可即时修改，并提供 `↩️ 撤销` 按钮。
* **信用卡管理：** 实时追踪每张信用卡的可用额度、欠款、消费和还款记录。
* **预算汇总与分析：** 计算本月剩余每日可用额度、分类预算上限提醒（80% / 100%）、可视化图表以及周报/月报。
* **财务规划：** 工资记录、储蓄目标、旅行基金、定期账单日历（贷款、房贷、订阅服务）及家庭心愿单审批。
* **历史搜索：** 一键检索当前及归档支出表中的历史记录。

### 居家、生活与健康

* **每日家庭早报 (`/today`)：** 汇总当日预算额度、近期账单、Google 日历日程、待办事项、习惯打卡、今日食谱、紧急证件及维护提醒，支持每位成员单独设置推送时间。
* **共享购物清单 (`/buy`) 与食谱库 (`/menu`)：** 按超市区域自动分类的购物清单、15 道内置菜谱 + 家庭常做菜谱库、按食材检索、“随机晚餐”推荐，以及一键将食材导入购物清单。
* **家庭档案 (`/home`) 与家人尺码 (`/sizes`)：** 快速备忘水电户号、宽带合同、耗材型号和联系人 + 家人服装/鞋码卡片（支持每 90 天提醒更新，方便记录孩子成长尺码）。
* **居家维护提醒 (`/to`)：** 周期性维护提醒（净水器滤芯、洗衣机、洗碗机、扫地机器人、咖啡机等），按实际完成日期自动重新计时。
* **可重复使用清单 (`/pack`) 与家电保修 (`/warranty`)：** 出行/离家检查清单模板（一键重置勾选状态），家电保修期管理与小票/PDF 存档，到期前 14 天提醒。
* **家庭药箱：** 药品库存与有效期追踪（含开封后保质期）、家庭成员档案、同类替代药查询、服药疗程提醒、旅行药箱整理以及用于退税的小票/处方归档。
* **水电表读数 (`/meters`)、备忘录、日历与年度目标：** 单行录入水电表读数、多行无期限待办、家庭 Google 日历同步、证件到期管理 (`/docs`)、年度生日提醒 (`/birthdays`) 及年度目标追踪。

### 管理、安全与稳定性

<p align="center">
  <img src="assets/architecture_v051.png" alt="Home Finance Bot 架构与 SecurityMiddleware" width="92%">
</p>

* **统一 `SecurityMiddleware` 与 `global_error_handler`：** 严格白名单校验、防刷屏限流、15 MB 文件大小保护与不崩溃日志记录。
* **管理员面板 (`/admin`)：** 维护模式（暂停普通用户操作）、自定义通知、启动版本横幅及更新公告群发。
* **系统诊断 (`/status`)：** 实时检测 Google Sheets 与 Calendar 延迟、检查 `bot_data.db` 完整性、查看内存、磁盘空间以及备份和清理状态。
* **智能夜间备份、自动清理与 WAL 模式：** 每天定时发送数据库备份（代码更新时发送完整 `.zip`），自动清理过期临时列表，并启用 SQLite `WAL` 模式。

## 完整分步安装指南

### 第 1 步：创建 Telegram 机器人并获取 Telegram ID

1. 在 Telegram 中打开 [@BotFather](https://t.me/BotFather) 并发送 `/newbot`。
2. 设置机器人名称和用户名（必须以 `bot` 结尾）。
3. 复制生成的 **Token**（例如 `1234567890:AAF...`），用于填写 `BOT_TOKEN`。
4. 通过 [@userinfobot](https://t.me/userinfobot) 或 [@getmyid_bot](https://t.me/getmyid_bot) 获取所有家庭成员的数字 Telegram ID，用于填写 `ADMIN_IDS` 和 `FAMILY_MEMBERS`。

### 第 2 步：复制 Google 表格模板并配置 Google Cloud

1. 打开公开模板（已同步更新为 `v0.5.1-beta` 的 **18 个分类**）：
   👉 **[Home Finance — Google 表格模板](https://docs.google.com/spreadsheets/d/1uewq2bMcTitLY90QgDUcAGPAckxC0x_THPQt6UmGxFA/edit)** → **文件 → 创建副本**。
2. 访问 [Google Cloud Console](https://console.cloud.google.com/) 并新建项目（例如 `HomeFinanceBot`）。
3. 在 **APIs & Services → Library** 中搜索并启用以下两个 API：
   * **Google Sheets API**
   * **Google Calendar API**
4. 进入 **IAM & Admin → Service Accounts** → 点击 **Create Service Account**，填写名称（如 `finance-bot`）并完成创建。
5. 打开创建的服务账号 → 切换到 **Keys** 标签页 → **Add Key → Create new key → JSON**。
6. 将下载的文件重命名为 `credentials.json`（稍后上传至服务器上的机器人根目录）。
7. 复制**服务账号邮箱**（`client_email`，例如 `finance-bot@project-id.iam.gserviceaccount.com`）并授予其**编辑者**权限：
   * **在您的 Google 表格副本中：** 点击**共享 (Share)** → 粘贴服务账号邮箱 → 角色选择 **编辑者 (Editor)**。
   * **在 Google 日历中：** 打开家庭日历设置 → **与特定用户共享** → 添加服务账号邮箱并授予**更改活动**权限。

### 第 3 步：准备 VPS 环境（Ubuntu / Debian）

> 💡 为确保顺畅连接 Telegram API 与 Google API，建议使用欧洲 VPS（例如 [HostVDS](https://hostvds.com/?affiliate_uuid=a2bd43bf-e804-4536-acc9-80e2351d285a)，约 $1/月起）。

通过 SSH 登录服务器并安装系统依赖（Python 3.11+、用于语音识别的 `ffmpeg`、用于扫描二维码的 `libzbar0`、`sqlite3` 和 `git`）：

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3 python3-venv python3-pip ffmpeg libzbar0 sqlite3 git
```

*（可选）设置服务器时区以匹配您的当地时间：*

```bash
sudo timedatectl set-timezone Asia/Shanghai
timedatectl
```

### 第 4 步：拉取代码并安装 Python 依赖

```bash
cd /root
git clone https://github.com/AbathurIT/home-finance-bot.git home_finance_bot
cd /root/home_finance_bot

python3 -m venv venv
venv/bin/pip install --upgrade pip
venv/bin/pip install -r requirements.txt
```

将 `credentials.json` 上传至 `/root/home_finance_bot/credentials.json`（可使用 `scp`、SFTP 或 `nano credentials.json`）。

### 第 5 步：配置 `.env` 文件

复制模板、填写参数并收紧敏感文件权限：

```bash
cp .env.example .env
nano .env
chmod 600 .env credentials.json
```

| 环境变量 | 说明与示例 |
| :--- | :--- |
| `BOT_TOKEN` | 从 `@BotFather` 获取的机器人 Token |
| `ADMIN_IDS` | 管理员 ID，多个用逗号分隔（`111111111` 或 `111111111,222222222`），拥有 `/admin` 和备份权限 |
| `FAMILY_MEMBERS` | 家庭成员，格式为 `ID:名称`（`111111111:丈夫 (张三),222222222:妻子 (李四)`） |
| `FAMILY_PROFILES` | 用于药箱、目标、尺码和证件的成员档案（`家庭:👨‍👩‍👧,张三:👨,李四:👩,孩子:👧`） |
| `SPREADSHEET_ID` | Google 表格 ID **或完整链接**（机器人会自动提取 ID） |
| `GOOGLE_CALENDAR_ID` | Google 日历 ID（`...group.calendar.google.com`）**或嵌入链接** |
| `GOOGLE_CREDENTIALS_FILE` | 服务账号 JSON 密钥路径（默认 `credentials.json`） |
| `CREDIT_CARDS` | 首次启动时的默认信用卡（`信用卡1:100000,信用卡2:200000`） |
| `APP_NAME` | 启动横幅和 `/status` 中显示的机器人名称（默认 `Home Finance Bot`） |
| `TIMEZONE` | Google 日历时区（例如 `Asia/Shanghai`、`Europe/Moscow`） |
| `BACKUP_HOUR` | 夜间备份与数据库清理的小时数，`0`–`23`（默认 `3`） |

### 第 6 步：首次测试运行

检查语法并手动启动机器人，确认所有密钥配置正确：

```bash
cd /root/home_finance_bot
venv/bin/python -m py_compile *.py handlers/*.py && echo "✅ Syntax OK"
venv/bin/python main.py
```

1. 管理员将在 Telegram 收到 `v0.5.1-beta` 启动横幅。
2. 发送 `/start`，然后发送 `/status` — 确认 **Sheets**、**Calendar** 和 **SQLite** 均显示绿色对勾 `✅`。
3. 按 `Ctrl + C` 停止测试运行。

### 第 7 步：配置 24/7 后台运行（`systemd` 或 Docker）

#### 方式 A：`systemd`（原生 VPS 服务）

```bash
cat << 'EOF' > /etc/systemd/system/home_finance_bot.service
[Unit]
Description=Home Finance Telegram Bot
After=network.target

[Service]
Type=simple
WorkingDirectory=/root/home_finance_bot
ExecStart=/root/home_finance_bot/venv/bin/python main.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now home_finance_bot
sudo systemctl status home_finance_bot --no-pager
```

#### 方式 B：Docker Compose

```bash
cd /root/home_finance_bot
docker compose up -d --build
```

#### 常用管理与更新命令

```bash
# 重启 / 停止 / 实时日志（systemd）
systemctl restart home_finance_bot
systemctl stop home_finance_bot
journalctl -u home_finance_bot -n 50 -f

# 更新至最新版本（Docker）
cd /root/home_finance_bot && git pull && docker compose up -d --build
```

## Telegram 快捷命令

| 命令 | 功能说明 |
| :--- | :--- |
| `/start` | 打开 `4 × 2` 主菜单与启动横幅 |
| `/today` | 每日早报与推送时间设置 |
| `/buy` | 共享购物清单 |
| `/menu` | 食谱库、每周食谱与常做菜谱 |
| `/home` | 家庭档案与快速检索 |
| `/sizes` | 家人服装与鞋码记录 |
| `/to` | 居家维护提醒 |
| `/pack` | 可重复使用出行清单 |
| `/warranty` | 家电保修与小票存档 |
| `/meters` | 水电表读数记录 |
| `/docs` | 证件与重要到期日 |
| `/birthdays` | 生日提醒与礼物灵感 |
| `/help` | 交互式命令速查表 |
| `/status` | 系统、数据库与备份诊断 |
| `/admin` | 管理员面板（仅限 `ADMIN_IDS`） |

## 常见问题排查

* **连接 Google Sheets 或 Calendar 报 `403` / `404` 错误：** 请确认 Google Cloud 中已启用两个 API，且 `credentials.json` 中的服务账号邮箱已获得**编辑者**权限。
* **无法识别语音消息：** 请确认系统已安装 `ffmpeg`（运行 `ffmpeg -version` 检查）。
* **无法扫描小票二维码：** 请确认已安装 `libzbar0`（`sudo apt install -y libzbar0`）。
* **机器人不回复某位用户：** 请确认其数字 Telegram ID 已添加到 `.env` 的 `FAMILY_MEMBERS` 或 `ADMIN_IDS` 中，并重启服务（`systemctl restart home_finance_bot`）。

## 技术栈

* **Python 3.11+** · `aiogram 3` · `APScheduler` · `aiosqlite`（WAL 模式）
* **Google API：** `gspread`（Google Sheets）· `google-api-python-client`（Google Calendar）
* **媒体与工具：** `Pillow`（横幅与图表）· `pyzbar`（二维码小票）· `SpeechRecognition` + `ffmpeg`（语音识别）
