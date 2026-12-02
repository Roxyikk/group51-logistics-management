# 实现说明

## 已采用的项目决定

E、F 均由同一开发者负责。客户只查看自己的运单，运单及网点维护仅管理员可操作。采用 HTML、原生 JavaScript、Bootstrap 5、fetch、Flask、PyJWT、bcrypt。

已补充 MongoDB Atlas／远程副本集连接与存储适配，使用 MongoEngine 模型校验数据、PyMongo 事务执行写入，默认 mongodb 模式。JSON 保留为显式可选的离线演示模式。

## 对时序图和对齐表的必要调整

1. 图二参与者改为管理员，创建接口检查 admin，客户直接调用返回 403。
2. 创建运单表单增加所属客户选择；orders 新增 customerId 字段。createUserId 仍表示实际创建人，图四的客户归属检查改为 customerId。
3. 管理员查询全部运单详情和节点；客户两个 GET 接口分别检查 JWT 和 customerId。
4. 系统包含对齐表要求、但四张时序图未覆盖的注册、分页列表、删除、状态更新和网点 CRUD。
5. operator 明确保存管理员 username；服务器生成节点时间。
6. 状态转换、删除关联节点、时间格式与排序规则见 API 文档，为本版补齐的实现规则。

## 程序组织

浏览器先请求静态 HTML，再执行共享 JavaScript；用户身份通过 `/api/user/me` 获取，页面据此显示功能。前端使用 textContent 或 HTML 转义展示用户输入。

Flask 路由执行认证、授权、输入检查及业务处理，再由 repository 统一读写。MongoDB 中保留 BSON ObjectId 和 Date，转换为前端已有的字符串格式。事务只写入变化记录，关联删除一起提交；JSON 模式继续使用原子文件替换与进程内锁。

JSON 模式仅支持单服务进程。MongoDB 模式通过 `_appState` 协调事务写入。认证、运单详情和轨迹使用定向查询；运单列表在数据库中筛选、排序和分页。写入按操作限定集合和相关运单。对已有数据库运行 init-db 可补建分页索引。

期末版本补齐 UC05，管理员可从详情页修改六个寄收件字段。最终范围保留 8 小时登录有效期。Windows 和 macOS 的正常启动入口使用 Waitress；Bootstrap 5.3.3 随项目分发，许可证位于 frontend/assets/bootstrap.LICENSE。

## 后续工作边界

本版不包含真实物流公司接口、支付、短信、客户修改运单、节点编辑删除。注册即客户；MongoDB 管理员通过 create-admin 命令创建，JSON 演示账号单独初始化。退出登录仅清除本机 token，尚无服务器 token 撤销。CORS 设置上线前再按部署环境调整。不会自动将本地 JSON 迁移到远程数据库。
