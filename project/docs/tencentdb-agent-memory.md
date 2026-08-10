# TencentDB-Agent-Memory 完整接入

> 基线：官方 `v2.0.0` / commit `0aff21a2d9f2b8a0354aaa80a2e586aab4054562`
> 接入日期：2026-08-10
> 定位：VonishAgent 保留事实源、权限编译与上下文装配；TencentDB-Agent-Memory 提供分层投影、候选检索、Skill、资产 ACL/Loadout、Wiki 与 CodeGraph。

## 已接入能力

| 上游能力 | VonishAgent 接入 |
|---|---|
| L0 Conversation | 完成回合与 SQL Message 同事务写入 durable outbox；后台重试投影 |
| L1 Atom | query/search/update/delete/count 全端点；ContextBuilder 可在 active 模式使用候选 |
| L2 Scenario | list/read/write/delete/count 全端点 |
| L3 Core/Persona | read/write/count；仅作为不可信候选，不直接晋升为 policy |
| Skill | 15 个 v3 端点完整 allowlist；回合 buffer、停止时 force-archive、CRUD/版本/资源/提取 |
| Metadata | 官方 54 个 user/team/agent/task/asset/ACL/loadout/config/quota 端点完整 wire allowlist |
| Asset ACL / Loadout | 用户 API 与 Agent 工具；身份字段由服务端注入，不接受模型覆盖 |
| Wiki / CodeGraph | 管理端点、tools/list、tools/call；Agent 只允许官方只读工具且先做资产 ACL 检查 |
| Memory Hub | Panel + Knowledge 合并镜像，以 `hub` profile 部署 |
| Memory Proxy | 以 `legacy-proxy` profile 保留兼容部署；VonishAgent 不经该路径发送模型请求 |
| 删除 | 删除前写账本；清除 L0 与 session 可定位的 L1；明确报告 L2/L3/JSONL/备份不可验证 |
| 可观测性 | `/api/memory/provider/status`、projection jobs、deletion ledger、组件 health |

完整用户接口位于 `/api/memory/provider/*`。Agent 通过按需 `memory` mode 获得：

- `remember_user_memory`、`recall_user_memory`、`revise_user_memory`、`forget_user_memory`；
- `memory_skill_read`、`memory_skill_write`；
- `memory_assets`、`memory_knowledge`、`memory_platform_status`。

长期写入、修订、遗忘与 Skill 写操作需要人类确认。普通记忆内容不能授予工具权限。

## 部署

部署文件：

- `deploy/docker-compose.memory.yml`
- `deploy/tencentdb-memory/tdai-gateway.yaml`
- `deploy/.env.memory.example`

三个官方镜像均固定 tag 和不可变 digest，不跟随 `latest`：

- MemoryCore `agentmemory/memory-core:1.0.0@sha256:f9b286...d424`
- Memory Hub `agentmemory/memory-hub:1.0.0@sha256:99c234...a95f`
- Memory Proxy `agentmemory/memory-proxy:1.0.0@sha256:116331...47ce`

先复制环境模板，填入随机 gateway token、LLM key 和稳定 admin user key。网络 `vonish_vonish` 由主 gateway compose 创建。

```bash
cd /opt/vonish/app
cp .env.memory.example memory.env

# 仅 MemoryCore（Tokyo 小机器推荐的常驻配置）
docker compose --env-file memory.env -p vonishmemory \
  -f docker-compose.memory.yml up -d memory-core

# 完整 Memory Hub：Panel + Wiki + CodeGraph；需要额外约 1 GiB 内存
docker compose --env-file memory.env -p vonishmemory \
  -f docker-compose.memory.yml --profile hub up -d
```

`memory-init` 是 `hub` profile 的一次性服务：首次创建 admin，重启时验证保存的 user key 与 volume 匹配；不匹配会让 Hub fail closed，而不是生成一个不可恢复的新 key。

在 app 的 `app.env` 中启用影子模式：

```dotenv
TENCENTDB_MEMORY_MODE=shadow
TENCENTDB_MEMORY_ENDPOINT=http://memory-core:8420
TENCENTDB_MEMORY_KNOWLEDGE_ENDPOINT=http://memory-hub:8424
TENCENTDB_MEMORY_API_KEY=<与 MEMORY_CORE_GATEWAY_API_KEY 相同>
# Metadata/ACL 的第二层身份；与 memory.env 的 admin user key 相同，只保存在服务端
TENCENTDB_MEMORY_CONTROL_USER_KEY=<MEMORY_CORE_ADMIN_USER_KEY>
TENCENTDB_MEMORY_AUTO_PROVISION_USERS=true
TENCENTDB_MEMORY_SERVICE_ID=vonish
TENCENTDB_MEMORY_TEAM_ID=<在 Panel 创建的 team id>
TENCENTDB_MEMORY_AGENT_ID=<在 Panel 创建的 agent id>
TENCENTDB_MEMORY_CAPTURE_ENABLED=true
TENCENTDB_MEMORY_SKILL_ENABLED=true
TENCENTDB_MEMORY_KNOWLEDGE_ENABLED=true
TENCENTDB_MEMORY_ALLOW_INSECURE_PRIVATE=true
```

先在 Memory Hub（默认仅 loopback `127.0.0.1:8125`）创建 team、agent、资产和绑定。通过回放评测后把 `shadow` 改为 `active`；切换不需要迁移 canonical SQL 数据。

`AUTO_PROVISION_USERS=true` 会用 Vonish 用户 UUID 在上游创建对应用户，并加入配置的共享 team；
这是显式的团队成员策略，不适合需要人工邀请/审批的组织。此类部署保持 `false`，在 Hub 中完成成员映射。

若只启用 MemoryCore，应保持 `TENCENTDB_MEMORY_KNOWLEDGE_ENABLED=false`。`MEMORY_EMBEDDING_PROVIDER=none` 使用 BM25；设为 `openai` 并配置 embedding endpoint/key/model 后启用 dense + RRF。当前固定维度为 1536，换用其他维度模型时同步修改 `tdai-gateway.yaml`。

## 安全边界

1. `Message`、`ToolCall`、`UserMemory` 是事实源；上游是可重建投影。
2. `team_id`、`agent_id`、`user_id`、`service_id` 由后端注入，用户 payload 中同名字段会被移除。
3. `V3_STRICT_ISOLATION=true`；MemoryCore 需要非空 Bearer key；端口仅绑定 loopback或容器私网。
4. ContextBuilder 把召回内容编码成有长度上限的 JSONL `untrusted data`，转义伪造标签与 Unicode 行分隔符。
5. Knowledge 调用先走 `asset/list-accessible`，再进入 MemoryKnowledge 官方只读工具 allowlist。
6. VonishAgent 不使用 MemoryProxy 的 system-prompt 注入路径。`legacy-proxy` 仅用于人工兼容测试；上游 v2.0.0 的 Proxy/Auth Bearer 透传仍有已知限制。
7. 上游无 idempotency key，因此 durable outbox 是 at-least-once，不伪称 exactly-once。
8. 上游 v2.0.0 无法验证 L0 → L1/L2/L3/JSONL/备份的完整级联删除；每次删除都会留下可查询的 partial ledger。

## 运维与验收

```bash
curl -fsS http://127.0.0.1:8420/health
curl -fsS http://127.0.0.1:8424/health
curl -fsS http://127.0.0.1:8090/api/memory/provider/status
```

上线门槛：跨用户泄漏为 0、恶意记忆获得能力权限为 0、删除复活为 0、投影失败可重试、sidecar 断网不阻断聊天、shadow 回放的 recall 质量/延迟/成本达标。由于上游无法提供强删除保证，涉及法规级彻底清除时应停止该用户的远端写入，并清除隔离实例/volume及其备份。
