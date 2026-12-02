# MongoDB Atlas 连接与初始化

本项目现在支持真实 MongoDB 存储，默认启动模式为 mongodb。配置文件是本项目根目录的 `.env`，不是外层旧副本的配置。未配置 URI 或连接失败时会明确停止，不会悄悄退回 JSON。

## 填写连接信息

在 Atlas 的集群页面选择 Connect → Drivers，选择 Python，复制连接字符串。使用数据库用户账号，而不是 Atlas 网站登录账号。

将当前电脑公网 IP 加入 Atlas 的 IP Access List，并给数据库用户授予目标数据库的 readWrite 权限。URI 中用户名或密码包含 `@`、`:`、`/` 等字符时，需要 URL 编码。TLS 验证默认开启，不关闭证书检查。

编辑项目根目录 `.env`：

```dotenv
STORAGE_BACKEND=mongodb
MONGODB_URI=mongodb+srv://用户名:URL编码后的密码@你的集群域名/?retryWrites=true&w=majority
MONGODB_DB=logistics
JWT_SECRET=
PORT=5001
```

URI 不含数据库名时，使用 MONGODB_DB；URI 内含数据库名时，必须与 MONGODB_DB 一致。环境变量优先于 `.env`，以便部署时覆盖。`.env` 已被 .gitignore 排除，不要上传含密码的配置。

连接配置参考：[Atlas 官方说明](https://www.mongodb.com/docs/atlas/driver-connection/)、[MongoEngine 连接说明](https://docs.mongoengine.org/guide/connecting.html)。

## 安装与验证

在当前 `物流管理系统` 目录执行：

```sh
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m flask --app backend.app:create_app check-db
```

check-db 会进行真实 ping 及集群类型检查，成功时显示数据库名，不输出 URI 或密码，不创建演示数据。

首次准备一个新的项目数据库时执行：

```sh
.venv/bin/python -m flask --app backend.app:create_app init-db
.venv/bin/python -m flask --app backend.app:create_app create-admin
.venv/bin/python run.py
```

init-db 创建四个业务集合的索引及忽略大小写的用户名唯一索引，不导入演示记录。若数据库已有重复账号、运单号或网点名称，初始化会报错，不自动删除旧数据。create-admin 通过隐藏密码输入创建管理员，不覆盖已有账号。

本项目不会自动连接旧 JSON 账号，也不会把它们自动迁移到 Atlas。远程数据库为空时，先创建管理员，再在网页注册客户、创建运单。

浏览器访问 <http://127.0.0.1:5001>。健康检查 `/api/health` 成功应返回：

```json
{"code":200,"data":{"storage":"mongodb","databaseConnected":true},"msg":"操作成功"}
```

## 实现方式与限制

`backend/database.py` 使用 MongoEngine 定义和校验模型、PyMongo 底层执行事务。数据库中的主键与关联字段是 ObjectId，日期是 BSON Date；API 仍返回字符串 ID 和 UTC ISO 时间，因此前端接口不变。

现有 snapshot/transact 业务接口得到保留。写入只更新变化记录，不清空或整体覆盖集合；运单与关联节点删除在同一事务提交。内部 `_appState` 集合保存写入协调计数，避免不同进程同时添加节点和删除运单造成孤立数据。它不是新的业务模块。

要求支持事务的副本集或分片集群，Atlas 符合此部署类型；不支持普通 standalone mongod。当前适配器每次读取四个业务集合，面向课程小规模数据；大量数据时应进一步改成定向查询和数据库分页。

## 离线开发和测试

需要暂时保留 JSON 演示时，在 `.env` 显式设置 `STORAGE_BACKEND=json`。不会因为 MongoDB 出错而自动切换。

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m unittest discover -v
```

测试使用临时 JSON 或 mongomock，不读写你的 Atlas。mock 测试不能证明远程 DNS、网络、认证、真实事务及数据库权限正常；真实连接须通过 check-db 验证，完整写入流程须在配置好后再验证。
