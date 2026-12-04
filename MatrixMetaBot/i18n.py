"""MatrixMetaBot 用户可见文案。"""

from __future__ import annotations

try:
    from ErisPulse.Core.Bases import BaseI18n, key
except Exception:  # pragma: no cover - 运行时由 ErisPulse 提供
    class BaseI18n:  # type: ignore[no-redef]
        @classmethod
        def register(cls, *args, **kwargs):
            return None

    def key(*args, **kwargs):  # type: ignore[no-redef]
        return None


class Messages(BaseI18n):
    help = key(
        default=(
            "MatrixMetaBot commands:\n"
            "/metabot create <project> [name] [--owner MXID] [--avatar MXC|URL] "
            "[--leave-auto-join-rooms]\n"
            "/metabot list | info <project>\n"
            "/metabot issue <project> | revoke <project> | delete <project>\n"
            "/metabot rename <project> <name> | avatar <project> <MXC|URL>\n"
            "/metabot transfer <project> <MXID> | audit [n]\n"
            "Management commands only work in private chat. "
            "Invite me to a private chat; once I accept, you can create your own bots."
        ),
        zh_CN=(
            "MatrixMetaBot 命令：\n"
            "/metabot create <项目> [显示名] [--owner MXID] [--avatar MXC|URL] "
            "[--leave-auto-join-rooms]\n"
            "/metabot list | info <项目>\n"
            "/metabot issue <项目> | revoke <项目> | delete <项目>\n"
            "/metabot rename <项目> <显示名> | avatar <项目> <MXC|URL>\n"
            "/metabot transfer <项目> <MXID> | audit [条数]\n"
            "创建/变更/删除类命令只能在私聊中使用。"
            "私聊邀请我并等我接受后，你就可以创建自己的机器人。"
        ),
        en=(
            "MatrixMetaBot commands:\n"
            "/metabot create <project> [name] [--owner MXID] [--avatar MXC|URL] "
            "[--leave-auto-join-rooms]\n"
            "/metabot list | info <project>\n"
            "/metabot issue <project> | revoke <project> | delete <project>\n"
            "/metabot rename <project> <name> | avatar <project> <MXC|URL>\n"
            "/metabot transfer <project> <MXID> | audit [n]\n"
            "Management commands only work in private chat. "
            "Invite me to a private chat; once I accept, you can create your own bots."
        ),
    )
    only_matrix = key(
        default="This command only works on the Matrix platform.",
        zh_CN="此命令仅支持 Matrix 平台。",
        en="This command only works on the Matrix platform.",
    )
    private_only = key(
        default="This command can only be used in a private chat.",
        zh_CN="此命令只能在私聊中使用。",
        en="This command can only be used in a private chat.",
    )
    no_permission = key(
        default="You do not have permission to manage this project.",
        zh_CN="你没有权限管理此项目。",
        en="You do not have permission to manage this project.",
    )
    project_not_found = key(
        default="Project not found, or you do not have permission to view it.",
        zh_CN="项目不存在，或你没有权限查看。",
        en="Project not found, or you do not have permission to view it.",
    )
    admin_required = key(
        default="This operation requires the framework master.",
        zh_CN="此操作仅框架主人可用。",
        en="This operation requires the framework master.",
    )
    invite_required = key(
        default=(
            "Creating a bot requires an accepted private chat invite. "
            "Invite me to a private chat first; a chat that I created does not grant this permission."
        ),
        zh_CN=(
            "创建机器人需要先私聊邀请元机器人并等待我接受。"
            "由我主动创建的私聊不会授予创建权限。"
        ),
        en=(
            "Creating a bot requires an accepted private chat invite. "
            "Invite me to a private chat first; a chat that I created does not grant this permission."
        ),
    )
    owner_flag_admin_only = key(
        default="Only the framework master can assign a project to another owner.",
        zh_CN="只有框架主人可以使用 --owner 指定其他所有者。",
        en="Only the framework master can assign a project to another owner.",
    )
    project_exists = key(
        default="Project {project} already exists. Use /metabot issue {project} to retry provisioning.",
        zh_CN="项目 {project} 已存在。可执行 /metabot issue {project} 重试 provisioning。",
        en="Project {project} already exists. Use /metabot issue {project} to retry provisioning.",
    )
    invalid_project = key(
        default="Invalid project key. Use 1-32 chars: a-z, 0-9, _ and -.",
        zh_CN="项目名无效。请使用 1-32 位 a-z、0-9、_ 和 -。",
        en="Invalid project key. Use 1-32 chars: a-z, 0-9, _ and -.",
    )
    invalid_display_name = key(
        default="Invalid display name. Use 1-100 printable characters.",
        zh_CN="显示名无效。请使用 1-100 个可打印字符。",
        en="Invalid display name. Use 1-100 printable characters.",
    )
    invalid_owner = key(
        default="Invalid Matrix user ID. Expected @user:server.",
        zh_CN="Matrix 用户 ID 无效，格式应为 @user:server。",
        en="Invalid Matrix user ID. Expected @user:server.",
    )
    invalid_suffix = key(
        default="Invalid localpart suffix. It must end with 'bot' and contain only a-z0-9._=-.",
        zh_CN="localpart_suffix 必须以 bot 结尾，且只包含 a-z0-9._=-。",
        en="Invalid localpart suffix. It must end with 'bot' and contain only a-z0-9._=-.",
    )
    invalid_localpart = key(
        default="The generated bot localpart is invalid.",
        zh_CN="生成的 Bot localpart 不合法。",
        en="The generated bot localpart is invalid.",
    )
    invalid_avatar = key(
        default="Avatar must be an mxc:// URI or an https:// URL.",
        zh_CN="头像必须是 mxc:// URI 或 https:// URL。",
        en="Avatar must be an mxc:// URI or an https:// URL.",
    )
    remote_owner_denied = key(
        default="Remote project owners are disabled by configuration.",
        zh_CN="配置不允许把项目归属给远程 homeserver 用户。",
        en="Remote project owners are disabled by configuration.",
    )
    reserved_localpart = key(
        default="The generated bot ID {localpart} is reserved.",
        zh_CN="生成的 Bot ID {localpart} 属于保留名称。",
        en="The generated bot ID {localpart} is reserved.",
    )
    localpart_taken = key(
        default="Bot ID {user_id} is already taken on the homeserver.",
        zh_CN="Bot ID {user_id} 已被占用。",
        en="Bot ID {user_id} is already taken on the homeserver.",
    )
    backend_not_ready = key(
        default="The provisioning backend is not ready yet.",
        zh_CN="Provisioning 后端尚未完成初始化。",
        en="The provisioning backend is not ready yet.",
    )
    backend_mismatch = key(
        default="Project {project} belongs to the {backend} backend; current backend is {current}.",
        zh_CN="项目 {project} 使用 {backend} 后端创建，当前配置是 {current}。",
        en="Project {project} belongs to the {backend} backend; current backend is {current}.",
    )
    admin_user_created = key(
        default="The created account unexpectedly has admin privileges; stopped.",
        zh_CN="创建出的账号意外拥有管理员权限，已停止。",
        en="The created account unexpectedly has admin privileges; stopped.",
    )
    avatar_url_admin_only = key(
        default="Project owners may only use mxc:// avatars; HTTPS avatars are admin-only.",
        zh_CN="项目所有者请使用 mxc:// 头像；HTTPS 头像仅管理员可用。",
        en="Project owners may only use mxc:// avatars; HTTPS avatars are admin-only.",
    )
    created = key(
        default="Project {project} created: {user_id}\nThe one-time claim link was sent to {creator}.",
        zh_CN="项目 {project} 已创建：{user_id}\n一次性领取链接已发送给 {creator}。",
        en="Project {project} created: {user_id}\nThe one-time claim link was sent to {creator}.",
    )
    greeting_pending = key(
        default="Project created, but the greeting message could not be sent.",
        zh_CN="项目已创建，但祝贺消息发送失败。",
        en="Project created, but the greeting message could not be sent.",
    )
    created_welcome = key(
        default=(
            "🎉 The bot for project {project} has been created!\n"
            "I am {user_id} and I have invited you to this private chat.\n"
            "The meta-bot will send the one-time token claim link separately. "
            "I will stay offline until then."
        ),
        zh_CN=(
            "🎉 项目 {project} 的机器人已创建成功！\n"
            "我是 {user_id}，已经邀请你加入这个私聊。\n"
            "元机器人会另外发送一次性 Token 领取链接；在这之前我会保持离线。"
        ),
        en=(
            "🎉 The bot for project {project} has been created!\n"
            "I am {user_id} and I have invited you to this private chat.\n"
            "The meta-bot will send the one-time token claim link separately. "
            "I will stay offline until then."
        ),
    )
    issued = key(
        default="A new token for {project} is ready. The claim link was sent to {creator}.",
        zh_CN="项目 {project} 的新 Token 已就绪，领取链接已发送给 {creator}。",
        en="A new token for {project} is ready. The claim link was sent to {creator}.",
    )
    revoked = key(
        default="Project {project} has been revoked. Its current token is no longer valid.",
        zh_CN="项目 {project} 已吊销，当前 Token 已失效。",
        en="Project {project} has been revoked. Its current token is no longer valid.",
    )
    deleted = key(
        default="Project {project} has been deleted and its bot account deactivated.",
        zh_CN="项目 {project} 已删除，Bot 账号已停用。",
        en="Project {project} has been deleted and its bot account deactivated.",
    )
    rename_ok = key(
        default="Display name for {project} updated to “{name}”.",
        zh_CN="项目 {project} 的昵称已更新为“{name}”。",
        en="Display name for {project} updated to “{name}”.",
    )
    avatar_ok = key(
        default="Avatar for {project} updated.",
        zh_CN="项目 {project} 的头像已更新。",
        en="Avatar for {project} updated.",
    )
    profile_pending = key(
        default="Saved, but the profile update could not be applied now. It will be retried on the next /metabot issue.",
        zh_CN="已保存，但暂时无法应用资料修改。下次 /metabot issue 时会重试。",
        en="Saved, but the profile update could not be applied now. It will be retried on the next /metabot issue.",
    )
    transfer_ok = key(
        default=(
            "Project {project} transferred to {creator}. The current token has been revoked; "
            "run /metabot issue {project} to issue a new one."
        ),
        zh_CN=(
            "项目 {project} 已转移给 {creator}。当前 Token 已吊销；"
            "请执行 /metabot issue {project} 重新签发。"
        ),
        en=(
            "Project {project} transferred to {creator}. The current token has been revoked; "
            "run /metabot issue {project} to issue a new one."
        ),
    )
    list_empty = key(
        default="No projects found.",
        zh_CN="没有项目。",
        en="No projects found.",
    )
    list_header = key(
        default="Projects:",
        zh_CN="项目列表：",
        en="Projects:",
    )
    info_header = key(
        default="Project {project}",
        zh_CN="项目 {project}",
        en="Project {project}",
    )
    audit_empty = key(
        default="No audit entries.",
        zh_CN="没有审计记录。",
        en="No audit entries.",
    )
    audit_header = key(
        default="Recent audit entries:",
        zh_CN="最近审计记录：",
        en="Recent audit entries:",
    )
    claim_invalid = key(
        default="This claim link is invalid or has expired.",
        zh_CN="领取链接无效或已过期。",
        en="This claim link is invalid or has expired.",
    )
    claim_message = key(
        default=(
            "🔐 Matrix bot token for project {project}\n"
            "Bot: {user_id}\n"
            "Backend: {backend}\n"
            "One-time claim link (expires in {ttl} minutes):\n{link}\n\n"
            "Open it in a browser and click the claim button. "
            "The token is shown only once and never sent into chat."
        ),
        zh_CN=(
            "🔐 项目 {project} 的 Matrix Bot Token\n"
            "Bot：{user_id}\n"
            "后端：{backend}\n"
            "一次性领取链接（{ttl} 分钟后过期）：\n{link}\n\n"
            "在浏览器中打开并点击「领取 Token」。"
            "Token 只显示一次，不会发送到聊天。"
        ),
        en=(
            "🔐 Matrix bot token for project {project}\n"
            "Bot: {user_id}\n"
            "Backend: {backend}\n"
            "One-time claim link (expires in {ttl} minutes):\n{link}\n\n"
            "Open it in a browser and click the claim button. "
            "The token is shown only once and never sent into chat."
        ),
    )
    claim_delivered = key(
        default="The claim link has been sent. Open it in a browser to reveal the token once.",
        zh_CN="领取链接已发送。请在浏览器中打开链接，Token 只会显示一次。",
        en="The claim link has been sent. Open it in a browser to reveal the token once.",
    )
    delivery_failed = key(
        default="Failed to deliver the claim link. Run /metabot issue {project} again.",
        zh_CN="领取链接发送失败，请重新执行 /metabot issue {project}。",
        en="Failed to deliver the claim link. Run /metabot issue {project} again.",
    )
    backend_unavailable = key(
        default="The provisioning backend is unavailable. Check the network and admin credentials.",
        zh_CN="Provisioning 后端不可用，请检查网络和管理员凭据。",
        en="The provisioning backend is unavailable. Check the network and admin credentials.",
    )
    backend_whoami_failed = key(
        default="The MatrixAdapter admin account could not complete whoami. Check the account configuration.",
        zh_CN="MatrixAdapter 管理员账户无法完成 whoami，请检查账户配置。",
        en="The MatrixAdapter admin account could not complete whoami. Check the account configuration.",
    )
    backend_not_found = key(
        default="The requested backend resource was not found.",
        zh_CN="后端没有找到请求的资源。",
        en="The requested backend resource was not found.",
    )
    backend_conflict = key(
        default="The backend rejected the request because the resource already exists or is in use.",
        zh_CN="后端拒绝了请求：资源已存在或正在使用。",
        en="The backend rejected the request because the resource already exists or is in use.",
    )
    backend_auth_failed = key(
        default="The provisioning backend rejected the admin credentials.",
        zh_CN="Provisioning 后端认证失败，请检查管理员凭据。",
        en="The provisioning backend rejected the admin credentials.",
    )
    backend_readback_failed = key(
        default="The account was created but could not be read back.",
        zh_CN="用户已创建，但无法读取账号信息。",
        en="The account was created but could not be read back.",
    )
    backend_token_missing = key(
        default="The backend did not return an access token.",
        zh_CN="后端没有返回 access_token。",
        en="The backend did not return an access token.",
    )
    backend_temp_token_missing = key(
        default="Could not issue a temporary token for profile updates.",
        zh_CN="无法为资料修改签发临时 Token。",
        en="Could not issue a temporary token for profile updates.",
    )
    backend_config_incomplete = key(
        default="The MAS backend configuration is incomplete.",
        zh_CN="MAS 后端配置不完整。",
        en="The MAS backend configuration is incomplete.",
    )
    client_unavailable = key(
        default="The ErisPulse HTTP client is unavailable.",
        zh_CN="ErisPulse HTTP 客户端不可用。",
        en="The ErisPulse HTTP client is unavailable.",
    )
    synapse_admin_required = key(
        default="The meta-bot account is not a Synapse admin, or this homeserver uses MAS. Check MatrixMetaBot.backend and the admin account.",
        zh_CN="元机器人账户不是 Synapse 管理员，或当前 homeserver 使用 MAS。请检查 MatrixMetaBot.backend 与管理员配置。",
        en="The meta-bot account is not a Synapse admin, or this homeserver uses MAS. Check MatrixMetaBot.backend and the admin account.",
    )
    mas_admin_unavailable = key(
        default="The MAS Admin API is unavailable. Check the adminapi listener, client_id/client_secret, and policy.data.admin_clients.",
        zh_CN="MAS Admin API 不可用。请检查 adminapi 监听器、client_id/client_secret，以及 policy.data.admin_clients。",
        en="The MAS Admin API is unavailable. Check the adminapi listener, client_id/client_secret, and policy.data.admin_clients.",
    )
    mas_auth_failed = key(
        default="MAS Admin API authentication failed. Check client_id/client_secret and admin_clients.",
        zh_CN="MAS Admin API 认证失败，请检查 client_id/client_secret 与 admin_clients。",
        en="MAS Admin API authentication failed. Check client_id/client_secret and admin_clients.",
    )
    mas_client_registration_failed = key(
        default="MAS dynamic OAuth client registration failed. Check the registration policy and client_uri.",
        zh_CN="MAS 动态 OAuth 客户端注册失败，请检查 client_registration 策略与 client_uri。",
        en="MAS dynamic OAuth client registration failed. Check the registration policy and client_uri.",
    )
    mas_client_not_admin = key(
        default="The dynamic MAS OAuth client is not allowed to request admin scope. Add client {client_id} to policy.data.admin_clients and reload MAS.",
        zh_CN="动态注册的 MAS OAuth 客户端无权申请管理员 scope。请把 client_id={client_id} 加入 policy.data.admin_clients 并重载 MAS。",
        en="The dynamic MAS OAuth client is not allowed to request admin scope. Add client {client_id} to policy.data.admin_clients and reload MAS.",
    )
    mas_request_rejected = key(
        default="MAS rejected the request. Check the scope and admin configuration.",
        zh_CN="MAS 拒绝了请求，请检查 scope 与管理员配置。",
        en="MAS rejected the request. Check the scope and admin configuration.",
    )
    mas_scope_invalid = key(
        default="MAS rejected all configured scope combinations.",
        zh_CN="MAS 拒绝了所有 scope 组合。",
        en="MAS rejected all configured scope combinations.",
    )
    mas_scope_template_invalid = key(
        default="The MAS scope template must contain {{device_id}}.",
        zh_CN="MAS scope 模板必须包含 {{device_id}}。",
        en="The MAS scope template must contain {{device_id}}.",
    )
    mas_scope_template_missing = key(
        default="No MAS scope template is configured.",
        zh_CN="未配置 MAS scope 模板。",
        en="No MAS scope template is configured.",
    )
    mas_device_id_invalid = key(
        default="The MAS device ID is invalid.",
        zh_CN="MAS 设备 ID 格式不合法。",
        en="The MAS device ID is invalid.",
    )
    mas_user_id_missing = key(
        default="MAS did not return a user ID.",
        zh_CN="MAS 没有返回用户 ID。",
        en="MAS did not return a user ID.",
    )
    matrix_adapter_missing = key(
        default="MatrixAdapter is not loaded or has no enabled account.",
        zh_CN="MatrixAdapter 未加载或没有启用的账户。",
        en="MatrixAdapter is not loaded or has no enabled account.",
    )
    admin_account_missing = key(
        default="Set MatrixMetaBot.admin_account, or keep exactly one enabled MatrixAdapter account.",
        zh_CN="请设置 MatrixMetaBot.admin_account，或确保只启用一个 MatrixAdapter 账户。",
        en="Set MatrixMetaBot.admin_account, or keep exactly one enabled MatrixAdapter account.",
    )
    config_error = key(
        default="Configuration error: {error}",
        zh_CN="配置错误：{error}",
        en="Configuration error: {error}",
    )
    vault_error = key(
        default="Failed to initialize the claim token encryption key. Check secret_key or data/MatrixMetaBot/claim.key.",
        zh_CN="领取 Token 加密密钥初始化失败，请检查 secret_key 或 data/MatrixMetaBot/claim.key。",
        en="Failed to initialize the claim token encryption key. Check secret_key or data/MatrixMetaBot/claim.key.",
    )
    missing_flag_value = key(
        default="{flag} requires a value.",
        zh_CN="{flag} 需要一个值。",
        en="{flag} requires a value.",
    )
    usage_rename = key(
        default="Usage: /metabot rename <project> <display name>",
        zh_CN="用法：/metabot rename <项目> <显示名>",
        en="Usage: /metabot rename <project> <display name>",
    )
    usage_avatar = key(
        default="Usage: /metabot avatar <project> <MXC|URL>",
        zh_CN="用法：/metabot avatar <项目> <MXC|URL>",
        en="Usage: /metabot avatar <project> <MXC|URL>",
    )
    usage_transfer = key(
        default="Usage: /metabot transfer <project> <MXID>",
        zh_CN="用法：/metabot transfer <项目> <MXID>",
        en="Usage: /metabot transfer <project> <MXID>",
    )
    module_not_loaded = key(
        default="MatrixMetaBot is not loaded.",
        zh_CN="MatrixMetaBot 尚未加载。",
        en="MatrixMetaBot is not loaded.",
    )
    invalid_request = key(
        default="Invalid request.",
        zh_CN="请求无效。",
        en="Invalid request.",
    )
    claim_unavailable = key(
        default="The claim service is temporarily unavailable. Try again later.",
        zh_CN="领取服务暂时不可用，请稍后重试。",
        en="The claim service is temporarily unavailable. Try again later.",
    )
    generic_error = key(
        default="Operation failed: {error}",
        zh_CN="操作失败：{error}",
        en="Operation failed: {error}",
    )
    delete_confirm = key(
        default="Delete project {project} and deactivate {user_id}? This cannot be undone from the bot.",
        zh_CN="确认删除项目 {project} 并停用 {user_id}？此操作无法在 Bot 内撤销。",
        en="Delete project {project} and deactivate {user_id}? This cannot be undone from the bot.",
    )
    delete_confirm_admin = key(
        default=(
            "Project {project} belongs to {creator}, not you. "
            "Delete it and deactivate {user_id}? You will be asked once more."
        ),
        zh_CN=(
            "项目 {project} 属于 {creator}，不是你。"
            "确认删除并停用 {user_id}？稍后还需要第二次确认。"
        ),
        en=(
            "Project {project} belongs to {creator}, not you. "
            "Delete it and deactivate {user_id}? You will be asked once more."
        ),
    )
    delete_confirm_second = key(
        default=(
            "Final confirmation: permanently delete project {project} and "
            "deactivate {user_id}? This cannot be undone."
        ),
        zh_CN=(
            "第二次确认：确定永久删除项目 {project} 并停用 {user_id}？"
            "此操作无法撤销。"
        ),
        en=(
            "Final confirmation: permanently delete project {project} and "
            "deactivate {user_id}? This cannot be undone."
        ),
    )
    revoke_confirm = key(
        default="Revoke the current token for {project}? The project bot will stop working until you issue a new token.",
        zh_CN="确认吊销项目 {project} 的当前 Token？在重新签发前，项目 Bot 将停止工作。",
        en="Revoke the current token for {project}? The project bot will stop working until you issue a new token.",
    )
    transfer_confirm = key(
        default="Transfer project {project} to {creator}?",
        zh_CN="确认把项目 {project} 转移给 {creator}？",
        en="Transfer project {project} to {creator}?",
    )
    cancelled = key(
        default="Cancelled.",
        zh_CN="已取消。",
        en="Cancelled.",
    )
    public_url_missing = key(
        default="MatrixMetaBot.public_base_url is not configured (or the router is not running). A public HTTPS claim URL is required.",
        zh_CN="未配置 MatrixMetaBot.public_base_url（或路由未启动）。一次性 HTTPS 领取页需要公开地址。",
        en="MatrixMetaBot.public_base_url is not configured (or the router is not running). A public HTTPS claim URL is required.",
    )
    public_url_insecure = key(
        default="public_base_url must be HTTPS. For local development, set allow_insecure_http=true and use localhost.",
        zh_CN="public_base_url 必须是 HTTPS。本地开发可设置 allow_insecure_http=true 并使用 localhost。",
        en="public_base_url must be HTTPS. For local development, set allow_insecure_http=true and use localhost.",
    )
