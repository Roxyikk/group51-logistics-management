# 物流管理系统接口约定

所有接口以 `/api` 为前缀。请求和响应使用 JSON。成功时 HTTP 200；失败时 HTTP 状态与响应 `code` 一致。

```json
{"code":200,"data":{},"msg":"操作成功"}
```

失败代码：400 参数或业务错误（包含记录不存在和唯一字段重复）；401 未登录、token 无效或过期；403 无权限；500 内部错误；503 数据库暂时不可用。未知 URL 返回 404。所有业务接口的错误保持同一响应结构。

需要登录的接口使用 `Authorization: Bearer <token>`。ID 使用 24 位十六进制字符串，字段名保留 `_id`。时间以 UTC ISO 8601 字符串返回，前端按浏览器时区显示。MongoDB 存储保留 ObjectId/Date，适配层转换成相同的 API 格式。

## 用户

| 方法 | 路径 | 权限 | 输入 | data |
| --- | --- | --- | --- | --- |
| POST | `/user/register` | 公开 | username、password、phone 可选 | 用户对象，不含密码 |
| POST | `/user/login` | 公开 | username、password | token、role、user |
| GET | `/user/me` | 已登录 | 无 | 当前用户对象 |
| GET | `/user/customers` | admin | 无 | 客户对象数组 |

username 为 3–32 位字母、数字或下划线，注册时忽略大小写检查唯一性；登录也忽略账号大小写。password 至少 8 字符且 UTF-8 编码不超过 72 字节。公开注册忽略客户端提交的 role，固定生成 customer。JWT 有效期 8 小时；本版不提供刷新 token 或服务器撤销 token，退出登录清除浏览器 token。

用户对象：`_id, username, role, phone, createTime`。客户查询接口只提供分配运单所需的客户信息，不返回密码哈希。

## 运单

| 方法 | 路径 | 权限 | 输入 | data |
| --- | --- | --- | --- | --- |
| GET | `/order/list` | admin / customer | 查询参数见下 | items、total、page、pageSize、statusCounts |
| POST | `/order` | admin | 六个寄收件字段和 customerId | 完整运单对象 |
| GET | `/order/{id}` | admin / 所属客户 | 路径中的数据库 ID | 运单对象，加 customerName、allowedStatuses |
| PUT | `/order/{id}` | admin | 六个寄收件字段，可选 expectedUpdateTime | 更新后的运单 |
| PUT | `/order/{id}/status` | admin | status | 更新后的运单 |
| DELETE | `/order/{id}` | admin | 无 | `{}` |

列表参数：`page` 默认 1；`pageSize` 默认 10，范围 1–100；`keyword` 匹配运单号、寄件人或收件人姓名；`status` 可按中文状态过滤。按创建时间倒序排列，时间相同时按 ID 倒序。客户数据在过滤和分页之前限定到其本人。`statusCounts` 为当前搜索和状态筛选结果的统计。

创建请求：

```json
{
  "customerId":"客户的_id",
  "senderName":"陈先生",
  "senderPhone":"91234567",
  "senderAddress":"香港九龙",
  "receiverName":"林小姐",
  "receiverPhone":"92345678",
  "receiverAddress":"香港沙田"
}
```

七个字段均为非空文本。姓名、电话最多 60 字符；地址最多 300 字符；customerId 必须对应已有 customer。运单字段：`_id, orderNo, customerId, createUserId, senderName, senderPhone, senderAddress, receiverName, receiverPhone, receiverAddress, status, createTime, updateTime`。

忽略客户端提交的 orderNo、createUserId、status、createTime 等系统字段。服务器生成唯一 orderNo，初始状态固定“待揽收”，创建人取已验证的管理员。

UC05 从运单详情页编辑寄收件双方的姓名、电话和地址。提交后保留运单号、客户归属、创建者、状态和物流轨迹。页面一并提交加载时的 updateTime；若期间有其他更改，返回 409，提示重新加载。

状态转换：待揽收 → 运输中 / 已取消；运输中 → 派送中 / 已取消；派送中 → 已签收。已签收、已取消为终态。重复设置当前状态、倒退、跳级均返回 400。更新状态时设置 updateTime。删除运单同步删除其全部 trackingNodes。

## 物流节点

| 方法 | 路径 | 权限 | 输入 | data |
| --- | --- | --- | --- | --- |
| GET | `/order/{id}/tracking-nodes` | admin / 所属客户 | 运单 ID | 节点数组或 `[]` |
| POST | `/order/{id}/tracking-nodes` | admin | location、description | 创建的节点 |

location 为 1–200 字符，description 为 1–1000 字符，均去除首尾空白。字段：`_id, orderId, location, description, operator, createTime`。operator 是当前管理员的 username；createTime 是服务器时间，忽略客户端伪造值。

GET 每次独立验证角色和运单归属，不依赖之前查询详情的结果。节点按 createTime 升序返回。添加节点不自动修改 status。

## 网点

以下操作全部要求 admin。

| 方法 | 路径 | 输入 | data |
| --- | --- | --- | --- |
| GET | `/outlet/list` | 无 | 网点数组 |
| POST | `/outlet` | name、address；manager、phone 可选 | 新网点 |
| PUT | `/outlet/{id}` | name、address；manager、phone 可选 | 更新后的网点 |
| DELETE | `/outlet/{id}` | 无 | `{}` |

各字段最多 300 字符；name、address 必填，name 唯一。PUT 是完整表单替换，可选字段不提交则变为空字符串。字段为 `_id, name, address, manager, phone, createTime`。

## 健康检查

`GET /api/health` 公开。MongoDB 模式实时 ping，成功返回 `{"storage":"mongodb","databaseConnected":true}`；连接不可用时返回 503。JSON 模式返回 `{"storage":"json","databaseConnected":false}`。
