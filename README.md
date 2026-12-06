<div align="center">

<img src="https://raw.githubusercontent.com/ErisPulse/ErisPulse/main/.github/assets/ErisPulseLogo.png" width="160" alt="ErisPulse-MatrixMetaBot" />

# ErisPulse-MatrixMetaBot

**为 Matrix 实例准备的 ErisPulse 元机器人模块**

<p>
  <a href="https://pypi.org/project/ErisPulse-MatrixMetaBot/"><img src="https://img.shields.io/pypi/v/ErisPulse-MatrixMetaBot?style=for-the-badge&logo=pypi&logoColor=white" alt="PyPI"></a>
  <a href="https://pypi.org/project/ErisPulse-MatrixMetaBot/"><img src="https://img.shields.io/badge/Python-3.10+-FFD43B?style=for-the-badge&logo=python&logoColor=blue" alt="Python"></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/License-LGPL--3.0--or--later-blue?style=for-the-badge" alt="License"></a>
  <a href="https://github.com/ErisPulse/ErisPulse"><img src="https://img.shields.io/badge/Powered_by-ErisPulse-FF6B9D?style=for-the-badge&logo=bookstack&logoColor=white" alt="ErisPulse"></a>
</p>

</div>

MatrixMetaBot 是一个为 Matrix 实例准备的 ErisPulse 元机器人模块。使用它，Matrix 实例管理可以运营元机器人，通过 **Synapse** 或 **Matrix 验证服务（MAS）**的管理 API 为机器人开发者提供集中创建机器人账户的渠道，并安全交付机器人账户个人 Token，助力盘活实例的机器人生态。

本模块是十八桥社区维护的第三方模块。

## 功能及特点

- 通过管理员 API 集中创建机器人账号，localpart 固定以 `bot` 结尾
- 同时支持：
  - 原生 Synapse：Admin API + 密码登录
  - MAS：Admin API + personal session
- MAS OAuth 客户端默认通过动态客户端注册（RFC 7591）自动创建，也支持静态配置
- 用 Bot 自己的个人 Token 修改昵称和头像
- 一次性 HTTPS 领取页交付 Token，Token 不进入聊天记录、不写日志
- 待领取 Token 使用 Fernet 加密存储，领取成功后删除
- 支持 Token 轮换、吊销、项目转移和账号停用
- 可选让新 Bot 退出实例自动加入的房间
- 用户私聊邀请元机器人并被接受后，即可创建自己的 Bot
- 项目所有者只能管理自己的项目；管理员可查看和管理全部
- 删除自己的项目确认一次；框架主人删除他人的项目确认两次
- 审计记录不包含 Token、密码或领取码

## 安全模型

- **管理员 Token 不经过模块代码**：
  - Synapse 后端通过 Matrix 适配器的账户 Token 调 Admin API
  - MAS 后端使用独立的 OAuth client credentials，只申请 `urn:mas:admin`
  - 动态注册的 MAS 客户端密钥使用 Claim 加密密钥加密后写入 ErisPulse 存储；终端日志和仪表板只展示非敏感的 `client_id`
- **项目 Token 不进入聊天**：只发送一次性领取链接。
- 谁先打开领取链接并点击领取，谁就拿到 Token；不要转发。
- 领取码：
  - 256-bit 随机数
  - 只存 SHA-256 hash
  - 默认 15 分钟有效
  - 一次性使用
  - 页面必须点击按钮才领取，避免链接预览消耗
- 领取页：
  - code 只放在 URL fragment，不进入服务器日志
  - POST body 含一次性 code/Token 响应，反向代理不要记录请求/响应 body
  - `Cache-Control: no-store`
  - `Referrer-Policy: no-referrer`
  - 严格 CSP
  - POST 接口限流
- 通过元机器人创建的机器人账户永远不会被自动设置为管理员。
- MAS 项目 Token 的 scope 不包含 `urn:mas:admin` 或 `urn:synapse:admin:*`。
- 控制房间使用 `history_visibility: invited`，保证所有者加入后能看到邀请后发送的领取链接。
- 所有创建、修改、删除项目 Bot 的命令只在私聊中执行：执行前查询房间成员，当前成员必须恰好是元机器人和发送者，且双方都已真正加入（`join`），没有第三方已加入或待加入（`invite` / `knock`），否则拒绝。
- 创建权限通过私聊邀请下放：用户创建私聊并邀请元机器人，元机器人接受邀请（加入房间）后，该私聊的创建者获得创建自己项目 Bot 的权限。由元机器人主动创建并邀请用户的私聊（例如领取链接控制房间）不授予创建权限。
- 非框架主人只能修改、删除自己拥有的项目；框架主人可以管理任意项目，但只有框架主人可以转移项目归属。
- 删除确认：删除自己的项目只需确认一次；框架主人删除不属于自己的项目需要连续确认两次，任一次拒绝或超时都会取消。
- 创建成功后，新 Bot 使用临时凭证邀请创建者进入私聊并发送祝贺语，发送完成后立即注销临时会话；项目 Token 不参与问候，仍通过一次性领取页交付。
- 创建时可选择让新 Bot 在发送祝贺前退出配置的实例自动加入房间；默认保留这些房间。
- `delete` 只停用账号，不清除历史消息；`transfer` 会吊销当前 Token。

## 环境要求

- Python >= 3.10
- ErisPulse >= 2.10.0
- ErisPulse-MatrixAdapter >= 4.6.1
- 原生 Synapse，或 Synapse + MAS
- 一个公开 HTTPS 地址用于领取页

## 安装

```bash
pip install ErisPulse-MatrixMetaBot
```

开发模式：

```bash
epsdk install -e .
# 或
pip install -e .
```

## 一、配置 MatrixAdapter

在 `config/config.toml` 中配置元机器人账户：

```toml
[Matrix_Adapter.accounts.meta]
homeserver = "https://matrix.example.org"
access_token = "META_BOT_ACCESS_TOKEN"
user_id = "@metabot:example.org"
auto_accept_invites = true
enabled = true
```

`MatrixMetaBot.admin_account = "meta"` 会使用这个账户。

> 元机器人必须有权限创建房间、发送私聊。  
> `auto_accept_invites` 必须保持为 `true`（默认值）；否则元机器人不会接受私聊邀请，用户无法获得创建权限。
>
> Synapse 后端还要求它在该 homeserver 上是 **Synapse 管理员**。

## 二、配置框架主人

```toml
[ErisPulse.master]
users = ["@admin:example.org"]
```

- 任何用户私聊邀请元机器人并被接受后，都可以 `create` 自己的项目
- 项目所有者可以 `list` / `info` / `issue` / `revoke` / `rename` / `avatar` / `delete` 自己的项目
- 只有框架主人可以 `transfer` 任意项目、`audit` 全部记录，以及管理他人的项目
- 框架主人和 Synapse / MAS 管理员是两套权限，互不替代

## 三、选择后端

```toml
[MatrixMetaBot]
backend = "auto"   # auto | synapse | mas
```

`auto` 规则：

- `[MatrixMetaBot.mas]` 填写了 `base_url` → MAS
  - 默认使用动态客户端注册（`dynamic_client = true`）
  - 同时配置完整的 `client_id` 与 `client_secret` 时优先使用静态客户端
- 没有填写 `base_url` → Synapse
- `dynamic_client = false` 且静态凭据只填写了一部分 → 启动/首次使用时明确报配置错误

## 四、Synapse 后端

要求：

- 实例使用原生 Synapse 认证（未启用 MAS）
- 元机器人账户是 Synapse 管理员
- Admin API 可访问

配置：
```toml
[MatrixMetaBot]
backend = "synapse"
admin_account = "meta"
public_base_url = "https://bot.example.com"
```

创建流程：

1. `PUT /_synapse/admin/v2/users/{userId}` 创建用户（`user_type = "bot"`，不会授予管理员权限）
2. 设置随机密码、清理多余设备，并用固定 `device_id` 登录
3. 用新 Token 设置昵称/头像
4. Fernet 加密 Token，生成一次性领取链接

轮换：

1. 重置密码并 `logout_devices: true`
2. 保留项目固定 `device_id`，删除其他设备
3. 用同一设备 ID 重新登录
4. 旧 Token 立即失效，新 Token 进入领取页

> 如果使用 MAS，Synapse 的用户创建、reset-password、login-as-user 等 Admin API 会被禁用，请使用 MAS 后端。

## 五、MAS 后端

### 1. 开启 MAS Admin API

在 MAS 的 HTTP listener 中加入 `adminapi`：

```yaml
http:
  listeners:
    - name: web
      resources:
        - name: adminapi
      binds:
        - address: "[::]:8080"
```

### 2. OAuth 客户端（默认动态注册）

MAS 后端需要一个能申请 `urn:mas:admin` 的 OAuth 客户端。模块默认使用动态客户端注册（RFC 7591）：

1. 启动时向 MAS `POST /oauth2/registration` 注册一个 `client_credentials` 客户端。
2. 把生成的 `client_id` 打印到终端日志，并显示在内置 Dashboard 视窗中（可直接复制）。
3. 把该 `client_id` 加入 MAS 的 `policy.data.admin_clients`，然后重载 MAS。
4. 注册凭据加密保存在 ErisPulse storage 中，之后启动直接复用。

需要 MAS 允许动态注册，例如：

```yaml
policy:
  data:
    client_registration:
      allow_insecure_uris: false   # 本地 http 调试时才需要放宽
      allow_missing_client_uri: false
    admin_clients:
      - "<动态注册生成的 client_id>"
```

`client_uri` 默认使用 `public_base_url`，可留空回退到 MAS `base_url`。Dashboard 视窗还提供“注册 / 重试”按钮，权限不足或网络失败后可直接重试。Dashboard 视窗需要安装 ErisPulse-Dashboard；未安装时只显示终端日志，不影响模块运行。

> 这个客户端是**高权限凭据**，可以创建/停用任意用户、签发任意用户 personal session。动态注册的 `client_secret` 只保存在加密 storage 中，不会显示在终端或 Dashboard。

### 3. 配置模块

默认动态注册，只需要 `base_url`：

```toml
[MatrixMetaBot]
backend = "mas"
admin_account = "meta"          # 只用于 MatrixAdapter 发消息/whoami，不需要 Synapse 管理员
public_base_url = "https://bot.example.com"

[MatrixMetaBot.mas]
base_url = "https://mas.example.com"
# dynamic_client = true         # 默认值
# client_uri = "https://bot.example.com"  # 留空时使用 public_base_url
scope_template = "urn:matrix:client:api:* urn:matrix:client:device:{device_id}"
scope_template_legacy = "urn:matrix:org.matrix.msc2967.client:api:* urn:matrix:org.matrix.msc2967.client:device:{device_id}"
skip_homeserver_check = false
request_timeout = 15
```

如需使用固定的静态客户端，填入完整凭据即可（静态客户端优先于动态注册；清空静态凭据即可恢复动态注册）：

```toml
[MatrixMetaBot.mas]
base_url = "https://mas.example.com"
dynamic_client = false
client_id = "<client-id>"
client_secret = "<client-secret>"
```

推荐用环境变量注入静态密钥：

```bash
export MATRIXMETABOT_MAS_CLIENT_SECRET="..."
export MATRIXMETABOT_SECRET_KEY="..."
```

### 4. MAS 创建流程

1. `POST /api/admin/v1/users` 创建用户
2. `POST /api/admin/v1/personal-sessions` 创建 personal session
3. scope 只包含 Matrix C-S API 和项目设备 ID
4. 用 personal access token 设置昵称/头像
5. Fernet 加密 Token，生成领取链接

MAS 设备 ID 限制为 `a-z A-Z 0-9 -`，至少 10 字符。模块统一生成：

```text
META-0123456789ABCDEF
```

MAS 新用户的 `admin` 默认是 false，而且 MAS Admin API 没有 Matrix `user_type` 字段；`bot` 语义由 localpart 后缀和权限模型保证。

### MAS scope 兼容

模块先尝试当前 scope：

```text
urn:matrix:client:api:*
urn:matrix:client:device:<device_id>
```

如果 MAS 返回 `400 Invalid scope`，自动尝试旧 MSC2967 scope：

```text
urn:matrix:org.matrix.msc2967.client:api:*
urn:matrix:org.matrix.msc2967.client:device:<device_id>
```

## 六、公开领取页

`public_base_url` 必须是公开 HTTPS 地址，例如：

```toml
[MatrixMetaBot]
public_base_url = "https://bot.example.com"
```

实际领取页：

```text
https://bot.example.com/MatrixMetaBot/claim#code=mbc_...
```

如果留空，会尝试使用 `sdk.router.get_module_urls("MatrixMetaBot")` 的 base_url；本地开发可设置：

```toml
[MatrixMetaBot]
public_base_url = "http://localhost:8000"
allow_insecure_http = true
```

生产环境不要开启 `allow_insecure_http`。

## 七、完整配置示例

```toml
[MatrixMetaBot]
backend = "auto"                  # auto | synapse | mas
admin_account = "meta"            # Matrix_Adapter.accounts 下的账户名
public_base_url = "https://bot.example.com"
allow_insecure_http = false
claim_ttl_minutes = 15
cleanup_interval_seconds = 300
secret_key = ""                   # 留空则用环境变量或 data/MatrixMetaBot/claim.key
project_token_ttl_days = 0        # MAS 项目 Token 有效期；0 = 不过期
profile_token_ttl_seconds = 300
localpart_suffix = "_bot"
allow_remote_owners = false
avatar_max_bytes = 2097152
default_avatar_mxc = ""
auto_join_rooms = []              # 实例新账户自动加入的房间 ID/别名
reserved_localparts = ["bot", "admin", "admin_bot", "administrator", "administrator_bot", "root", "root_bot", "metabot", "metabot_bot", "matrixmetabot", "matrixmetabot_bot", "support", "support_bot"]

[MatrixMetaBot.mas]
base_url = "https://mas.example.com"
client_id = ""                     # 静态客户端可选；填写完整时优先使用
client_secret = ""
dynamic_client = true              # 默认值：缺少静态凭据时自动注册 OAuth 客户端
client_uri = ""                    # 动态注册用；留空使用 public_base_url
client_auth_method = "basic"       # basic | post
admin_scope = "urn:mas:admin"
scope_template = "urn:matrix:client:api:* urn:matrix:client:device:{device_id}"
scope_template_legacy = "urn:matrix:org.matrix.msc2967.client:api:* urn:matrix:org.matrix.msc2967.client:device:{device_id}"
skip_homeserver_check = false
request_timeout = 15
```

### 自动加入房间

有些实例会给新账户自动加入公告、支持或社区房间。把这些房间的 ID（`!...`）或别名（`#...`）写入：

```toml
[MatrixMetaBot]
auto_join_rooms = ["!announcements:example.org", "#support:example.org"]
```

创建时默认保留这些房间。若创建者希望新 Bot 不留在这些房间，可加：

```text
/metabot create <项目> --leave-auto-join-rooms
```

模块会在发送创建祝贺语之前，用新 Bot 的临时凭证退出配置中且当前已加入的房间；退出失败会记录日志，但不会阻塞祝贺和领取链接。

## 八、命令

> `create` / `issue` / `revoke` / `rename` / `avatar` / `transfer` / `delete` 只在私聊中执行；在群聊中会直接拒绝。`list` / `info` / `audit` 不受此限制。
>
> 私聊必须是双方都已加入、且没有第三方待加入的二人房间。创建权限只授予私聊的发起者（房间创建者）；元机器人主动创建的私聊不授予创建权限。

| 命令 | 权限 | 说明 |
|---|---|---|
| `/metabot create <项目> [显示名] [--owner MXID] [--avatar MXC\|URL] [--leave-auto-join-rooms]` | 私聊邀请已接受的用户；`--owner` 仅框架主人 | 创建项目 Bot、新 Bot 私聊祝贺并发送领取链接 |
| `/metabot list` | 所有人（非管理员只看自己的） | 项目列表 |
| `/metabot info <项目>` | 管理员 / 所有者 | 项目状态 |
| `/metabot issue <项目>` | 管理员 / 所有者 | 轮换 Token，旧 Token 立即失效 |
| `/metabot revoke <项目>` | 管理员 / 所有者 | 吊销当前 Token |
| `/metabot rename <项目> <显示名>` | 管理员 / 所有者 | 修改昵称 |
| `/metabot avatar <项目> <MXC\|URL>` | 管理员 / 所有者 | 修改头像；非管理员只接受 `mxc://` |
| `/metabot transfer <项目> <MXID>` | 框架主人 | 转移归属，并吊销当前 Token |
| `/metabot delete <项目>` | 管理员 / 所有者 | 停用账号并删除项目记录；删除自己的项目确认一次，框架主人删除他人项目确认两次 |
| `/metabot audit [条数]` | 框架主人 | 最近审计记录 |

别名：`mb`。

### 通过私聊邀请获得创建权限

1. 在 Matrix 客户端新建私聊，邀请元机器人。
2. 等待元机器人接受邀请并加入房间（`auto_accept_invites = true` 时自动完成）。
3. 在这个私聊中执行 `/metabot create <项目>`。

只有该私聊的创建者会获得创建权限；元机器人主动创建的私聊（例如领取链接控制房间）不会授予创建权限。创建出的项目归创建者所有，非框架主人只能修改、删除自己的项目。

## 九、领取流程

1. 项目所有者（或管理员）执行 `create` 或 `issue`
2. 模块签发 Token，并写入加密 Claim
3. 领取链接私聊发送给项目所有者
4. 所有者打开链接，点击「领取 Token」
5. 页面 POST 一次性 code
6. 服务端校验并消费 Claim
7. 页面显示 Token 和可直接粘贴的 MatrixAdapter TOML
8. 服务端删除 Claim；Token 不再保留副本

Token 只显示一次。如果页面关闭或响应丢失，请重新执行 `/metabot issue <项目>`。

## 十、数据与密钥

- 项目 / Claim 数据保存在 ErisPulse storage
- 待领取 Token 用 Fernet 加密
- `secret_key` 为空时无需手动生成密钥，首次使用会自动按以下顺序初始化：
  - 优先读 `MATRIXMETABOT_SECRET_KEY`
  - 否则生成 `data/MatrixMetaBot/claim.key`（权限 0600）
- 请备份 `claim.key` 或固定 `secret_key`；丢失后待领取 Claim 无法解密，需要重新 `issue`
- 静态 MAS `client_secret` 与 Claim 加密密钥请分开保存
- 动态注册的 MAS 客户端密钥用 Claim 加密密钥加密后写入 storage；Claim 密钥变化后模块会重新注册，需要把新 `client_id` 加入 `admin_clients`
- 多实例部署需共享 ErisPulse storage，并使用相同的 `secret_key`；Claim 消费在存储事务中完成

## 十一、故障排查

### `Synapse Admin API check failed` / 403

- 元机器人不是 Synapse 管理员
- 或 homeserver 使用 MAS，请设置 `backend = "mas"` 并配置 `[MatrixMetaBot.mas]`

### `MAS Admin API 不可用`

- MAS listener 没有加入 `adminapi`
- `client_id` 不在 `policy.data.admin_clients`
- `client_secret` 错误
- 动态模式下刚注册的 `client_id` 还没有加入 `policy.data.admin_clients`（启动日志和 Dashboard 视窗会显示该 ID）
- 网络无法访问 `mas.base_url`

### `MAS 动态 OAuth 客户端注册失败`

- MAS 没有开启 OAuth 资源，或 `/oauth2/registration` 不可访问
- MAS 的 `policy.data.client_registration` 拒绝了 `client_uri`（默认要求 HTTPS）
- `client_uri`、`public_base_url` 与 MAS `base_url` 都不是可用的 HTTPS 地址
- 本地 `http://localhost` 调试需要 MAS 打开 `allow_insecure_uris`

### `Invalid scope`

- MAS scope 版本不匹配
- 模块会自动尝试 legacy scope；仍失败时检查 `scope_template` 是否包含 `{device_id}`

### 领取页打不开 / 链接是 localhost

- 设置公开的 `public_base_url`
- 确认反向代理把 `/MatrixMetaBot/*` 转发到 ErisPulse Router
- 生产环境必须使用 HTTPS
- 若手动部署且没有安装数据文件，可用 `MATRIXMETABOT_WEB_DIR` 指向仓库根 `web/` 目录

### 领取后 Bot 不工作

- 检查 MatrixAdapter 是否使用领取页给出的 `access_token`、`user_id`、`device_id`
- 如果使用 E2EE，复用同一个 `device_id` 和稳定的 `store_path`
- 每次 `issue` 会轮换 Token；正在运行的 Bot 需要更新 Token

### 需要撤销泄露的 Token

```text
/metabot revoke <项目>
```

然后重新 `/metabot issue <项目>` 获取新 Token。

## 十二、开发与测试

核心模块：

| 模块 | 职责 |
|---|---|
| `Core.py` | ErisPulse 适配层：命令注册、路由、权限与 Runtime 装配 |
| `Runtime.py` | 配置快照、缓存、后端、Vault、HTTP、交付与清理生命周期 |
| `CreateProjectFlow.py` | `/metabot create` 用例：创建、祝贺、自动加入房间与领取投递 |
| `Provisioner.py` | 与后端无关的项目生命周期、Claim、资料与审计编排 |
| `ProjectService.py` | owner/admin 授权后的项目接口；create 交给 CreateProjectFlow |
| `ClaimRepository.py` | Project/Claim 持久化、key 布局与原子领域操作 |
| `DirectRoom.py` | 私聊房间策略、邀请与发送；adapter/raw token 两个 gateway |
| `security.py` | PrivateChatGuard：joined/pending 成员判断、Invite Grant 与 fail-closed |
| `ProvisioningPolicy.py` | 配置的类型化视图：默认值、范围收敛与后端签名 |
| `AuditLog.py` | 追加写审计日志；每条记录独立 key，避免并发覆盖 |
| `ClaimVault.py` | 领取码与待领取 Token 加密 |
| `ClaimWeb.py` | 领取页、静态资源、领取 API 与安全响应头 |
| `ClaimDelivery.py` | 领取链接投递、私聊/控制房间回退；只依赖四方法的 `DeliveryStore` 窄接口 |
| `Backends.py` | Synapse/MAS provisioning 后端与临时凭证 context manager |
| `MatrixClient.py` | Matrix Client-Server API 封装 |
| `errors.py` | 稳定错误码到用户文案的边界 |
| `web/`（仓库根） | 领取页 HTML、CSS、JavaScript；构建时安装到 `share/MatrixMetaBot/web` |

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q MatrixMetaBot
```

测试覆盖：

- Claim 加解密、一次性消费、过期清理
- ClaimRepository 的 atomic issue/consume 与领域错误边界
- 领取页静态资源分离、可访问性契约与安全响应头
- 领取链接私聊/控制房间回退
- 创建/修改/删除命令的私聊边界与 PrivateChatGuard
- 私聊邀请授权：只承认 join 成员、拒绝待加入第三方，且房间创建者必须是发送者
- 非框架主人创建/删除自己的项目；框架主人删除他人项目需两次确认
- CreateProjectFlow 的创建、祝贺、自动加入房间与投递顺序
- DirectRoom 共享房间策略与两个 gateway
- Runtime 的策略快照、缓存刷新与协作者装配
- 新 Bot 祝贺私聊、临时凭证注销与发送失败回退
- 自动加入房间的退出顺序、别名解析与保留默认值
- 错误码到 i18n 文案的边界映射
- owner/admin 授权由 ProjectService 统一执行
- 配置默认值、范围和签名由 ProvisioningPolicy 统一
- 审计日志追加的并发安全与条数裁剪
- Synapse/MAS 后端选择
- MAS scope 生成、查询参数与失效 session 回退
- Matrix C-S API 请求的重试边界、控制房间历史可见性与 MXC 校验
- 项目创建、轮换、吊销、转移、列表过滤
- 资料设置失败不阻塞 Token 签发
- 存储中不出现明文 Token

可选依赖：

```bash
pip install -e ".[dev]"
```

## 十三、限制

- 一个项目只对应一个 Bot 账号和一个当前有效的项目 Token
- 不支持在一个项目中创建多个 Bot
- 不支持用 Matrix 房间级权限缩小 Token 范围
- 不支持应用服务（appservice）模式
- 创建权限依赖 MatrixAdapter 的 `auto_accept_invites = true`（默认）；关闭后用户无法通过邀请元机器人获得创建权限
- 创建权限只属于私聊邀请者；元机器人主动创建的控制房间不授予创建权限
- Synapse 与 MAS 项目记录不自动迁移；切换后端前请先清理或重新创建
- MAS personal session 由模块的 admin client 拥有；不要随意删除/轮换该 client

## 许可证

LGPL-3.0-or-later。完整条款见 `LICENSE` 与 `LICENSE-GPL`。
