# 豆瓣热映电影桌面端工具

本地运行的桌面端小工具，数据源为豆瓣电影，用于查看当前城市的「正在热映」影片、切换城市、搜索影片并查看影片详情，支持一键跳转选座购票。

> 本项目为面试题交付物，仅用于技术评估，非商业用途。

## 功能

1) 启动后展示所选城市的「正在热映」电影列表（海报 + 片名 + 评分 + 上映日）。
2) 城市切换：内置豆瓣全部 343 个城市，下拉可输入过滤。
3) 影片搜索：先按当前城市正在热映的影片过滤，无匹配时回退全站结果并提示。
4) 三栏导航：正在热映 / 高分评选（热门、华语、欧美，按评分排序）/ 搜索结果。
5) 影片详情：点击卡片查看简介、评分、演职员、类型、国家/地区、上映日期、片长。
6) 选座购票：跳转豆瓣购票链接，最终由猫眼承接（首次点击弹出第三方免责声明）。
7) 离线兜底：所有接口结果本地缓存，网络异常时回落到最近一次缓存，界面不崩溃。

## 界面预览

![正在热映列表](docs/screenshots/main_window.png)

![影片详情与选座购票](docs/screenshots/detail_window.png)

## 技术栈

| 项目 | 选型 | 说明 |
| --- | --- | --- |
| 语言 | Python 3.10+ | 开发效率高，一天内可完成并打包 |
| GUI | PySide6 (Qt for Python) | 原生桌面控件，海报网格与异步图片加载成熟，LGPL 许可可商用 |
| 网络 | requests | 统一封装 UA / Referer / 超时 / 重试 |
| 解析 | 正则 + HTML 属性提取 | 豆瓣城市页把字段直接挂在 `li.list-item` 的 data-* 属性上，无需引入 BeautifulSoup |
| 图片 | QNetworkAccessManager | 异步加载海报，避免阻塞 UI 线程 |
| 配置 | QSettings | 记忆上次城市与「总是允许跳转购票」 |
| 打包 | PyInstaller | `--onefile --noconsole` 产出单个 .exe |

选型说明：曾评估 Tauri / Electron，前者一天内难以同时搞定 Rust 侧抓取与打包，后者体积与内存占用偏高；Python + PySide6 在「一天期限 + Windows 单文件 exe」约束下风险最低。

## 目录结构

```
.
├── README.md              本文件
├── requirements.txt       运行依赖
├── src/
│   └── app/
│       ├── main.py        程序入口：日志、主题、QApplication
│       ├── __init__.py    包入口
│       ├── net.py         HTTP 层：UA/Referer、超时、退避重试、本地 JSON 缓存与离线兜底
│       ├── douban.py      数据层：城市、正在热映、搜索、榜单、详情
│       ├── models.py      数据模型：MovieBrief / MovieDetail / City
│       └── ui/
│           ├── main_window.py   主窗口：城市切换 + 三栏导航 + 搜索
│           ├── movie_grid.py    海报网格与自定义 delegate
│           ├── detail_panel.py  影片详情面板
│           ├── disclaimer.py    第三方购票免责声明对话框
│           └── worker.py        后台取数线程
├── docs/
│   └── screenshots/      界面截图
├── tools/                 解析回归与接口探测脚本
└── build.spec / build.bat / Releases/   Windows 打包阶段补充
```

说明：缓存读写与异常类型都收敛在 `net.py` 内（`DoubanNetError` / `clear_cache`），不再单独拆 utils 层，避免同一职责两处实现。

## 本地运行

```bash
# 1. 克隆仓库
git clone https://github.com/linrang15/JYPN_InterviewQuestions.git
cd JYPN_InterviewQuestions

# 2. 建议使用虚拟环境
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS / Linux

# 3. 安装依赖
pip install -r requirements.txt

# 4. 启动（二选一）
python src/app/main.py
# 或
cd src && python -m app.main
```

`requirements.txt`：

```
PySide6>=6.6
requests>=2.31
pyinstaller>=6.5   # 仅打包时需要
```

## 打包步骤

> 当前进度：Windows 打包配置尚未提交，以下为计划步骤；打包与 Windows 10/11 实测在交付前补充。

```bash
pip install pyinstaller
pyinstaller build.spec --noconfirm
```

或 Windows 下直接双击 `build.bat`。产物位于 `dist/豆瓣热映.exe`，复制到 `Releases/` 并上传到 GitHub Release 页面。

`build.spec` 关键配置：

```python
a = Analysis(
    ['src/app/main.py'],
    pathex=['src'],
    hiddenimports=['PySide6.QtNetwork'],
)
pie = EXE(
    a.pure,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    name='豆瓣热映',
    console=False,        # 不显示控制台
    upx=False,            # 不压缩，避免 Qt 插件被误杀
    icon='assets/icon.ico',
)
```

运行环境要求：Windows 10/11 x64，需安装 Microsoft Visual C++ 2015-2022 运行库（多数系统已自带）。

## 数据来源与接口

豆瓣未提供公开 API，本项目使用其网页端与移动端接口，均为公开可访问地址：

| 用途 | 地址 | 说明 |
| --- | --- | --- |
| 城市清单 | `https://movie.douban.com/cinema/nowplaying/{city}/` | 同页解析 `city-item` 的 uid，去重后共 343 城 |
| 正在热映 | 同上 | `li.list-item` 的 `data-subject` / `data-title` / `data-score` / `data-release` / `data-duration` / `data-votecount`，海报在 `li.poster img` |
| 搜索 | `https://movie.douban.com/j/subject_suggest?q={kw}` | JSON，需带 Referer |
| 榜单 | `https://movie.douban.com/j/search_subjects?type=movie&tag=热门\|华语\|欧美&sort=recommend` | JSON，各 20 条 |
| 影片详情 | `https://m.douban.com/rexxar/api/v2/movie/{id}?for_mobile=1` | 移动端 JSON，需 Referer 设为 `m.douban.com` |

已废弃/不可用（实测）：

1) `m.douban.com/rexxar/api/v2/movie/in_theaters`、`for_each_site`：返回 404。
2) PC 详情页 `movie.douban.com/subject/{id}/`：requests 直连被 302 到 `sec.douban.com` 反爬页，故详情改走移动端接口。
3) `api.douban.com/v2`：需要 apikey，返回 403。

## 反爬与异常处理

1) 请求头伪装：统一携带浏览器 User-Agent，搜索与详情接口附带对应 Referer。
2) 限速：单线程串行请求，相邻请求间隔 0.5s，不并发抓取详情页。
3) 重试：最多尝试 3 次，指数退避 0.8s / 1.6s 并叠加随机抖动，仅对超时、连接失败与 418/429/5xx 重试；其余 4xx 直接失败不空转。
4) 超时：单次请求 10s，避免界面长时间无响应。
5) 缓存兜底：每次成功响应写入本地 JSON 缓存；网络失败时读取缓存并在界面提示「数据可能不是最新」。
6) 解析降级：字段缺失一律留空而非抛错；整页解析失败时显示「数据暂不可用」并提供重试按钮，程序不崩溃。
7) 日志：异常写入 `%LOCALAPPDATA%/DoubanTools/app.log`，便于排查。

## 免责声明

1) 本工具仅用于个人学习与技术研究，不用于任何商业用途。
2) 影片数据版权归豆瓣电影及片方所有，本工具不存储、不分发任何影视内容。
3) 点击「选座购票」将跳转至第三方平台（猫眼），购票服务的可用性、价格与售后由第三方负责。
4) 若接口失效或内容有异议，请联系豆瓣电影官方。

## 已知限制

1) 豆瓣接口非公开契约，随时可能变更；变更后需调整 `src/app/douban.py` 的解析规则。
2) 购票跳转的城市由猫眼按访问 IP 定位，与工具内所选城市可能不一致（例如在揭阳选择后跳到广州），界面已提示用户手动确认影院城市。
3) 搜索接口按关键词返回全站影片：先用当前城市热映 ID 过滤，无匹配时回退全站结果并在状态栏提示。
4) 未做登录态，因此不含「想看」「看过」等个人化数据。
