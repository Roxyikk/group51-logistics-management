# Tuxu Logistics | Group 51

Tuxu Logistics is a shipment management system built with Flask and a browser interface. An administrator assigns a shipment to a customer, updates its status and records tracking events. Customers can view their assigned shipments and follow their progress.

## Run the local demo

Install Python 3.10 or later. Download and extract the source, then open a terminal in the folder that contains `run.py`. The first installation needs an internet connection. The commands below start the demo with local JSON storage.

**Windows (PowerShell)**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:STORAGE_BACKEND = "json"
.\.venv\Scripts\python.exe run.py
```

**macOS or Linux**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
STORAGE_BACKEND=json .venv/bin/python run.py
```

Keep the terminal open and visit [the sign-in page](http://127.0.0.1:5001/login.html) on the same computer. Press Ctrl+C in the terminal to stop the server.

| Demo role | Username | Password |
| --- | --- | --- |
| Administrator | `admin` | `Admin123!` |
| Customer A | `customer` | `Customer123!` |
| Customer B | `customer2` | `Customer123!` |

To try the main workflow, sign in as the administrator, choose **New shipment** and assign it to `customer`. Add a tracking event and note the shipment number. Sign in as `customer` to view the event, then as `customer2` to check that the shipment does not appear in that account’s list.

## Run with MongoDB

Use an Atlas cluster or a MongoDB replica set that supports transactions. In a fresh terminal, copy `.env.example` to `.env`, choose `STORAGE_BACKEND=mongodb`, and enter your own connection URI and database name. For Atlas, allow your IP address and grant the database user read/write access to the target database.

With the dependencies installed, run these commands from the project folder. On macOS or Linux, use `.venv/bin/python` for the interpreter.

```powershell
.\.venv\Scripts\python.exe -m flask --app backend.app:create_app check-db
.\.venv\Scripts\python.exe -m flask --app backend.app:create_app init-db
.\.venv\Scripts\python.exe -m flask --app backend.app:create_app create-admin
.\.venv\Scripts\python.exe run.py
```

Run `init-db` and `create-admin` when setting up a new database. Sign in with the administrator you created and register a customer on the sign-in page. The demo accounts in the table belong to JSON storage.

## Verification

Install `requirements-dev.txt` with the same Python interpreter, then run `python -m unittest discover -v` with that interpreter. The 25 automated checks use temporary JSON data or MongoDB test doubles. Separate tests on a local MongoDB replica set covered shipment updates, access permissions, tracking, deletion and persistence after restart. All 150 requests in the five-session load test succeeded, but the increase in response time exceeded the project’s 20% target. [Recorded methodology and results](docs/VALIDATION.md)

<details>
<summary>Original project notes in Chinese</summary>

# 物流管理系统

可运行的课程项目版本，包含原生 HTML / JavaScript / Bootstrap 5 前端和 Flask 后端。管理员维护业务，客户仅能查看分配给自己的运单和物流信息。

现已接入 MongoDB Atlas／远程副本集存储，使用 MongoEngine 模型校验和数据库事务。默认运行模式为 mongodb；请先填写项目 `.env`。完整操作见 [MongoDB 连接说明](docs/MONGODB.md)。需要离线演示时可显式切换 JSON。

## 启动

本机快速演示、英文启动说明和测试账号见 [START_HERE.txt](START_HERE.txt)。此模式无需 Atlas 账号。

需要 Python 3.10 或更新版本。在项目目录执行：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m flask --app backend.app:create_app check-db
.venv/bin/python -m flask --app backend.app:create_app init-db
.venv/bin/python -m flask --app backend.app:create_app create-admin
.venv/bin/python run.py
```

先在 `.env` 填好 MONGODB_URI 和 MONGODB_DB。init-db 和 create-admin 仅需首次准备新数据库时执行，后续直接运行 run.py。访问 <http://127.0.0.1:5001>。macOS 也可在配置完成后双击 `start.command`，启动后保持终端窗口打开。

Windows 下将上述 `.venv/bin/python` 换成 `.venv\Scripts\python.exe`。

请通过上述网址使用页面。Waitress 提供 Flask 应用和静态页面。Bootstrap 5.3.3 样式随项目分发，使用本机字体，演示页面无需访问外部 CDN。[Bootstrap 来源](https://github.com/twbs/bootstrap/tree/v5.3.3) · [MIT 许可证](frontend/assets/bootstrap.LICENSE)

## 账号与离线演示

MongoDB 模式不自动创建默认账号，不自动迁移本地 JSON。先使用 create-admin 命令创建管理员，客户通过网页登录页注册。下面的默认账号仅适用于 `.env` 设置 `STORAGE_BACKEND=json` 后首次生成的离线演示数据。

| 角色 | 账号 | 密码 |
| --- | --- | --- |
| 管理员 | admin | Admin123! |
| 客户 | customer | Customer123! |
| 另一客户 | customer2 | Customer123! |

JSON 模式首次启动会生成三个账号、三张运单、一个节点及一个网点；以后启动不覆盖现有数据。新注册账号只能是客户，初始没有运单；管理员创建运单并选择此客户后，该客户才能查看。

## 功能和权限

- 登录、客户注册、8 小时 JWT、退出登录；密码使用 bcrypt 哈希保存。
- 管理员：查询、创建、编辑和删除运单，分页与搜索，修改状态，查询和添加物流节点，网点增删改查。编辑寄收件资料会保留客户归属及轨迹，过期页面保存时会提醒刷新。
- 客户：查询自己的运单列表、详情及物流时间线。所有操作权限和归属检查均在后端执行。
- 管理员创建运单时选择 `customerId`；`createUserId` 记录管理员。归属判断基于 `customerId`。
- 六个寄收件字段保留对齐表命名；状态使用对齐表规定的中文值。

本版补齐的业务规则：

1. 管理员可查看全部运单详情和物流节点。
2. 状态按“待揽收 → 运输中 → 派送中 → 已签收”前进；待揽收、运输中可取消。已签收、已取消不可再次改变状态。
3. 添加节点独立于状态修改，不自动推进状态；节点按服务器创建时间升序排列。
4. 删除运单时，在同一次事务中删除关联节点；MongoDB 模式使用真实数据库事务。
5. 电话按文本保存，支持不同地区号码，不强制大陆手机格式。

## 文件结构

```text
run.py                      启动入口
start.command               macOS 启动脚本
backend/app.py              API、认证、权限与业务规则
backend/storage.py          本地 JSON 存储及演示数据
backend/mongodb_models.py   MongoEngine 数据模型
backend/database.py         远程连接、BSON 转换及 MongoDB 存储
frontend/                   六个 HTML 页面
frontend/assets/            共用 JavaScript 和本地样式
tests/test_api.py           后端自动测试
tests/browser_smoke.py      Chromium 浏览器流程验证
docs/API.md                 完整接口约定
docs/IMPLEMENTATION.md      实现说明及与设计的调整
docs/MONGODB.md             Atlas 配置与初始化步骤
.env                        本地数据库连接配置，不提交版本管理
data/store.json             首次运行生成的本地数据
data/.jwt-secret            首次运行生成的签名密钥
```

## 数据与配置

MongoDB 模式数据保存在 MONGODB_DB 指定的远程数据库。JSON 模式数据文件为 `data/store.json`，重启保留；停止服务后可备份该文件，移走该文件再以 JSON 模式启动会重新生成演示数据。

配置项：`STORAGE_BACKEND`（默认 mongodb）、`MONGODB_URI`、`MONGODB_DB`（默认 logistics）、`PORT`（默认 5001）、`LOGISTICS_DATA_FILE`（指定 JSON 文件）、`JWT_SECRET`（覆盖默认本地密钥）。JWT 密钥未填写时生成并保存在本地数据目录，重启后已有 token 仍可使用。

JSON 模式使用进程内锁和原子替换，仅限单进程。MongoDB 模式使用副本集事务；运单筛选、排序和分页在数据库完成，详情和轨迹按 ID 查询。

## 测试

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m unittest discover -v
```

25 项自动测试使用临时 JSON 和 mongomock，覆盖角色权限、跨客户访问、UC05 编辑及冲突处理、注册、JWT、分页搜索、状态转换、物流节点、网点 CRUD、JSON 持久化、MongoDB 适配和连接错误处理。另有真实 MongoDB 工作流、负载和重启结果，见 [验证记录](docs/VALIDATION.md)。

浏览器流程测试另需：

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python -m tests.browser_smoke
```

浏览器测试启动独立临时服务，不改动演示数据，并保存截图到 `docs/screenshots/`。

## MongoDB 验证边界

代码和依赖已完成接入，当前工作环境已用真实 Atlas 验证连接、索引和主要业务读写。管理员登录信息保存在本地 data/admin-credentials.env，不包含在源码包中；不要把此文件或 .env 上传。新环境仍需按 docs/MONGODB.md 配置并验证连接。连接失败会明确报错，不自动降级到 JSON。详情见 docs/VALIDATION.md。

技术参考：[Flask 文档](https://flask.palletsprojects.com/en/stable/quickstart/)、[PyJWT 文档](https://pyjwt.readthedocs.io/en/latest/usage.html)。

</details>
