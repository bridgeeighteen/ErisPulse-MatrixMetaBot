# Glossary

本文件固定 MatrixMetaBot 在架构讨论、代码命名和测试中使用的术语。新增领域概念或需要深化的模块时，先在这里命名。

## 领域

- **Project**：一个可独立管理的 Matrix Bot 项目。项目名是用户可见的稳定标识，规范化后只含 `a-z`、`0-9`、`_`、`-`。
- **Project Bot**：属于某个 Project 的独立 Matrix 账号。Project 的隔离依赖独立账号，而不是房间级 scope。
- **Project Owner**：Project 的归属用户。除框架主人外，只有 Owner 能修改、删除自己的 Project。
- **Framework Master**：ErisPulse 框架主人。可以管理任意 Project、转移 Project，并查看全部审计记录；删除不属于自己的 Project 需要两次确认。
- **Invite Grant**：用户创建私聊并邀请元机器人，元机器人接受邀请（join）后，该私聊创建者获得的项目创建授权。只对私聊创建者有效；元机器人主动创建并邀请用户的私聊不产生 Invite Grant。
- **Provisioning Backend**：创建/停用 Project Bot、签发/吊销 Token 的后端。当前有两种实现：Synapse Admin API 与 MAS Admin API。
- **Dynamic MAS OAuth Client**：MAS 后端默认通过 `POST /oauth2/registration`（RFC 7591）注册的 OAuth 客户端；配置完整静态凭据时改用静态客户端。凭据加密保存在 ErisPulse storage，终端日志与 Dashboard 视窗只显示非敏感 `client_id`；MAS 仍要求管理员把该 ID 加入 `policy.data.admin_clients` 后才能申请 `urn:mas:admin`。
- **Claim**：一次待领取的 Token 交付记录。包含加密 Token、过期时间、领取码哈希和所属 Project。
- **Claim Code**：一次性 bearer code。只存 SHA-256 哈希；放在领取链接的 URL fragment 中，不进入服务器访问日志。
- **Claim Link**：把 Claim Code 交给 Project Owner 的 HTTPS 链接。谁先打开并点击领取，谁就获得 Token。
- **Control Room**：当无法直接私聊 Owner 时，由元机器人创建并复用的私密房间，用来投递 Claim Link。
- **Auto-join Rooms**：实例给新账户自动加入的房间，配置在 `auto_join_rooms`。创建时默认保留；使用 `--leave-auto-join-rooms` 时，新 Bot 在发送祝贺前退出这些房间。

## 模块

- **Claim Vault**（`ClaimVault.py`）：Claim Code 生成/哈希与待领取 Token 的 Fernet 加密。只处理秘密，不处理 HTTP 或页面。
- **Claim Web**（`ClaimWeb.py`）：领取页的 HTTP 表面。拥有页面、CSS/JS 静态资源、领取 API、CSP 与安全响应头。
- **Claim Delivery**（`ClaimDelivery.py`）：Claim Link 的构造、私聊/Control Room 回退与投递审计。命令层传入 `ClaimTarget`，投递模块不直接依赖 ErisPulse Event；Control Room 使用 `history_visibility: invited`。
- **Claim Target**：`ClaimDelivery` 需要的会话值对象：`user_id`、`is_private`、`account_id` 和 `reply`。它把 ErisPulse Event 隔离在命令层。
- **Delivery Store**：`ClaimDelivery` 需要的最小持久化接口：`get_room` / `save_room` / `delete_room` / `append_audit`。`ClaimRepository` 在结构上满足它。
- **Claim Repository**（`ClaimRepository.py`）：Project/Claim/Control Room/审计持久化。拥有 key 布局与事务，向 Provisioner 暴露 `save_issued_claim`、`consume_claim`、`clear_claim` 等领域操作。
- **Audit Log**（`AuditLog.py`）：审计记录的独立存储 seam。每条记录写独立 key，读取时按 key 顺序返回并裁剪到 200 条；追加不经过读-改-写，因此并发不会丢记录。
- **Private Chat Guard**（`security.py`）：敏感命令的私聊判断与 Invite Grant 校验。通过 `MembershipSource` 读取 Matrix C-S 房间成员，要求已加入成员恰好是元机器人和发送者，且没有第三方已加入或待加入（`invite` / `knock`）；Invite Grant 还要求房间创建者（`m.room.create` 的 sender）就是命令发送者。无法确认时失败关闭。
- **Error Boundary**（`errors.py`）：把稳定的领域错误码与参数映射为当前语言的用户文案。领域模块不直接写用户文案。
- **Error Code**：机器可读的稳定错误标识（如 `project_exists`、`backend_unavailable`）。新增错误时先定义 code 和 params，再在 `i18n.Messages` 中补文案。
- **Provisioner**（`Provisioner.py`）：与后端无关的 Project 生命周期原语：创建、签发、领取、吊销、转移、清理、资料与审计。
- **Create Project Flow**（`CreateProjectFlow.py`）：一个 `/metabot create` 的完整用例：preflight、创建、祝贺、自动加入房间处理和 Claim Link 投递，返回 `CreateProjectResult`。
- **Project Service**（`ProjectService.py`）：授权后的项目接口。命令层把 `Requester` 交给它；create 检查 `invite_granted` 后交给 CreateProjectFlow，delete 提供“确认一次/两次”的归属策略。
- **Runtime**（`Runtime.py`）：运行时 composition root。持有一个 ProvisioningPolicy 快照、backend/vault/HTTP 缓存、Provisioner、ProjectService、CreateProjectFlow、ClaimDelivery、ClaimWeb 与 PrivateChatGuard，并提供 start/refresh/close 与 cleanup loop。
- **Provisioning Policy**（`ProvisioningPolicy.py`）：配置的类型化只读快照。集中默认值、范围收敛、名称规范化和后端签名；其他模块不再散落读取 `value(cfg, ...)`。
- **Requester**：发起项目操作的用户、框架权限与 Invite Grant（`user_id` + `is_admin` + `invite_granted`）。它不是 Matrix 事件，而是服务层的值对象。
- **Direct Room**（`DirectRoom.py`）：私聊房间策略：共享 createRoom body、邀请和发送。`AdapterRoomGateway` 走元机器人 adapter，`TokenRoomGateway` 走 Bot Token。
- **Provisioning Backend Adapter**（`Backends.py`）：`ProvisionBackend` 协议的两个实现。命令层和 Provisioner 不直接依赖 Synapse/MAS 的 HTTP 细节；临时凭证通过 `temporary_credentials` context manager 配对。
- **Command Boundary**（`Core._guarded`）：所有 `/metabot` 命令共用的平台检查、PrivateChatGuard、模块加载检查和异常回复边界。

## 架构词汇

- **Module**：有明确接口和实现边界的代码单元。深模块把复杂性留在内部，只暴露窄接口。
- **Interface**：调用者需要知道的一切：函数签名、错误语义、返回形状和副作用。
- **Depth**：接口相对实现的窄度。深模块用少量接口承载大量行为。
- **Seam**：可以替换实现而不改调用者的位置。`ProvisionBackend`、`MembershipSource` 和 `RoomGateway` 都是真实 seam；只有一个实现时是假设 seam。
- **Adapter**：在 seam 上把外部系统（Synapse、MAS、MatrixAdapter、Router）转换成模块接口的代码。
- **Leverage**：一次接口改动能影响多少调用点。命令边界和 Claim Delivery 都是高 leverage 的位置。
- **Locality**：相关代码和测试是否集中在一处。Claim 的页面、投递和加密应各自局部化。
