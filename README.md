# 霁纹织档·纹样底片复扫取样

基础设施 / 数据库 · 压缩倒排位图与布尔查询执行 · 小型纯后端服务

霁纹织档的十二人织纹数字化组把修复师导出的底片目录用于安排复扫。底片盒按架号成段，但筛选员手工查三张表，容易漏掉同等级底片、混入受限底片，且无法解释二次筛选前后的差异。服务接收底片编号和标签，按段构建压缩倒排位图并组合复扫条件，向扫描班交付按目录顺序排列的复扫清单和逐条件收缩记录。

## 模块

1. 底片目录
2. 复扫取样规则
3. 压缩位图执行
4. 扫描交接清单
5. 扫描班回传与封单

## 核心机制

为每个字段取值编码零起点交替游程，在压缩表示上执行 AND、OR 与差集。同一规则内的取值取并集，规则间取交集，排除规则在纳入规则以后执行。用独立逐记录条件判断核对结果，并同时报告稠密位图和游程估算字节数。

采用内存中的确定性批次索引。MySQL 持久化业务输入与运行回执，游程字节数按 unsigned varint 计量。

### 扫描班回传、封单与回执

成功运行（`succeeded`）落定复扫清单后，扫描班按架回传每片成败：

- **整包准入**：一个包裹只属于一个架号。包内混入错架片、清单外片，或同一片报出两种成败时，整包作废、零片入账；被拒的包同样留痕，便于追溯。
- **幂等重试**：同 `package_id` 且内容相同的重试不会重复记片；同 `package_id` 换了内容会被判冲突（`409`）。
- **按架并行**：入账只锁本架。一架的入账卡住不会挡住其他架。
- **收工消息先到**：`finish` 先登记交班，随后继续接收缺片；清单每片都有结果时自动封单。
- **封单与回传并发**：封单按序锁全部架，必然等齐在途入账后才读到稳定快照，因此回执一定收全封单前已入账的结果；封单后到达的包一律拒绝，回执保持冻结、原样返回。
- **重启自愈**：封单条件完全由持久化状态重建。最后一包入账后即使服务重启，`GET .../receipt` 或后台补偿也会把单封好。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/runs/{id}/scan` | 回传进度：已收、缺失、是否收工/封单 |
| GET | `/api/runs/{id}/scan/manifest` | 按目录顺序的复扫清单 |
| GET | `/api/runs/{id}/scan/packages` | 包裹受理历史（含被拒原因） |
| POST | `/api/runs/{id}/scan/packages` | 回传一个架的包裹 |
| POST | `/api/runs/{id}/scan/finish` | 收工消息（可先于结果到达） |
| GET | `/api/runs/{id}/scan/receipt` | 冻结回执；收齐即封，未收齐返回 `409` |

回传请求示例：`{"package_id":"scan-001","rack":"东一架","films":[{"code":"JW-24-001","outcome":"success"},{"code":"JW-24-002","outcome":"failure"}]}`。`outcome` 接受 `success`/`failure`（亦可 `成功`/`失败`）。

## 启动

```bash
cp .env.example .env
docker compose up --build -d --wait
docker compose exec -T backend python -m scripts.seed_demo
```

API 网关 `http://127.0.0.1:18473`。直接后端端口为 `19473`，数据库端口为 `17973`。
查看 `/health`、`/api/profile` 和 `/openapi.json`。各端口默认仅监听本地回环地址。

本地直接测试（无需容器）可用 `DATABASE_URL` 覆盖数据库位置；缺省按容器内 `db:3306` 组装。
例如 `DATABASE_URL=postgresql+psycopg://postgres@/scenario?host=/tmp&port=55432`。
`python -m pytest tests/` 运行单元测试。

| 服务 | 职责 |
|---|---|
| gateway | NGINX API 反向代理 |
| backend | Python 3.11、FastAPI、Pydantic、SQLAlchemy |
| worker | SQL 持久队列、业务执行、运行证据与封单补偿 |
| db | MySQL 8.0 / 输入、任务、证据、回传、封单与审计 |
| redis | Worker 心跳与依赖健康 |

## 演示权限

三个账户共用本地演示密码 `Xuzhe-lab-2026`。关闭 `SEED_DEMO` 后启动时跳过演示种子。
如需接入其他客户端，使用实际配置覆盖示例签名密钥及数据库口令。

| 账户 | 能力 |
|---|---|
| `viewer@demo.local` | 读取输入、任务和下载已完成证据 |
| `operator@demo.local` | 读取并提交输入和执行任务 |
| `admin@demo.local` | 以上权限及读取审计记录 |

## 业务交班剧本

1. 访问 `http://127.0.0.1:18473/health`，确认数据库与 worker 就绪。
2. POST `/api/auth/login` 取得操作员 JWT。随后的鉴权请求使用 `Authorization: Bearer <access_token>`。
3. GET `/api/batches` 获取交班样本 ID，再 GET `/api/batches/{id}` 读取输入和校验和。
4. POST `/api/batches` 保存这次交班快照，请求示例如下。
5. POST `/api/runs` 携带 `{"input_id":"<新批次 ID>"}` 创建后台执行。
6. GET `/api/runs/{id}` 直到状态为 `succeeded`，检查证据。
7. GET `/api/runs/{id}/export` 下载 JSON。管理员可以从 `/api/audit` 查到创建、排队和完成记录。

```json
{
  "label": "交班验证",
  "data": {
    "films": [
      {
        "code": "JW-24-001",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-002",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-003",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-004",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-005",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-006",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-007",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-008",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-009",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "查阅限制"
      },
      {
        "code": "JW-24-010",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "查阅限制"
      },
      {
        "code": "JW-24-011",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "查阅限制"
      },
      {
        "code": "JW-24-012",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "查阅限制"
      },
      {
        "code": "JW-24-013",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "查阅限制"
      },
      {
        "code": "JW-24-014",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "查阅限制"
      },
      {
        "code": "JW-24-015",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "查阅限制"
      },
      {
        "code": "JW-24-016",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "查阅限制"
      },
      {
        "code": "JW-24-017",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-018",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-019",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-020",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-021",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-022",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-023",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-024",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-025",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-026",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-027",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-028",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-029",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-030",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-031",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-032",
        "rack": "东一架",
        "fiber": "棉",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-033",
        "rack": "东二架",
        "fiber": "丝",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-034",
        "rack": "东二架",
        "fiber": "丝",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-035",
        "rack": "东二架",
        "fiber": "丝",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-036",
        "rack": "东二架",
        "fiber": "丝",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-037",
        "rack": "东二架",
        "fiber": "丝",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-038",
        "rack": "东二架",
        "fiber": "丝",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-039",
        "rack": "东二架",
        "fiber": "丝",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-040",
        "rack": "东二架",
        "fiber": "丝",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-041",
        "rack": "东二架",
        "fiber": "丝",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-042",
        "rack": "东二架",
        "fiber": "丝",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-043",
        "rack": "东二架",
        "fiber": "丝",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-044",
        "rack": "东二架",
        "fiber": "丝",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-045",
        "rack": "东二架",
        "fiber": "丝",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-046",
        "rack": "东二架",
        "fiber": "丝",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-047",
        "rack": "东二架",
        "fiber": "丝",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-048",
        "rack": "东二架",
        "fiber": "丝",
        "grade": "待复扫",
        "access": "开放"
      },
      {
        "code": "JW-24-049",
        "rack": "西三架",
        "fiber": "麻",
        "grade": "已归档",
        "access": "开放"
      },
      {
        "code": "JW-24-050",
        "rack": "西三架",
        "fiber": "麻",
        "grade": "已归档",
        "access": "开放"
      },
      {
        "code": "JW-24-051",
        "rack": "西三架",
        "fiber": "麻",
        "grade": "已归档",
        "access": "开放"
      },
      {
        "code": "JW-24-052",
        "rack": "西三架",
        "fiber": "麻",
        "grade": "已归档",
        "access": "开放"
      },
      {
        "code": "JW-24-053",
        "rack": "西三架",
        "fiber": "麻",
        "grade": "已归档",
        "access": "开放"
      },
      {
        "code": "JW-24-054",
        "rack": "西三架",
        "fiber": "麻",
        "grade": "已归档",
        "access": "开放"
      },
      {
        "code": "JW-24-055",
        "rack": "西三架",
        "fiber": "麻",
        "grade": "已归档",
        "access": "开放"
      },
      {
        "code": "JW-24-056",
        "rack": "西三架",
        "fiber": "麻",
        "grade": "已归档",
        "access": "开放"
      },
      {
        "code": "JW-24-057",
        "rack": "西三架",
        "fiber": "麻",
        "grade": "已归档",
        "access": "开放"
      },
      {
        "code": "JW-24-058",
        "rack": "西三架",
        "fiber": "麻",
        "grade": "已归档",
        "access": "开放"
      },
      {
        "code": "JW-24-059",
        "rack": "西三架",
        "fiber": "麻",
        "grade": "已归档",
        "access": "开放"
      },
      {
        "code": "JW-24-060",
        "rack": "西三架",
        "fiber": "麻",
        "grade": "已归档",
        "access": "开放"
      },
      {
        "code": "JW-24-061",
        "rack": "西三架",
        "fiber": "麻",
        "grade": "已归档",
        "access": "开放"
      },
      {
        "code": "JW-24-062",
        "rack": "西三架",
        "fiber": "麻",
        "grade": "已归档",
        "access": "开放"
      },
      {
        "code": "JW-24-063",
        "rack": "西三架",
        "fiber": "麻",
        "grade": "已归档",
        "access": "开放"
      },
      {
        "code": "JW-24-064",
        "rack": "西三架",
        "fiber": "麻",
        "grade": "已归档",
        "access": "开放"
      }
    ],
    "include": [
      {
        "dimension": "fiber",
        "values": [
          "棉",
          "丝"
        ]
      },
      {
        "dimension": "grade",
        "values": [
          "待复扫"
        ]
      }
    ],
    "exclude": [
      {
        "dimension": "access",
        "values": [
          "查阅限制"
        ]
      }
    ]
  }
}
```

## 目录与配置

- `backend/src/domain/` 包含业务规格、输入、样本和机制实现。
- `backend/src/routes/`、`services/`、`repositories/` 对应接口、执行和存取。
- `backend/src/models.py` 定义用户、批次、任务、运行证据与审计表。
- `backend/src/constants.py` 和 OpenAPI 定义角色与运行状态。任务状态依次为 queued、running、succeeded 或 failed。
- `.env.example` 包含回环端口、数据库驱动、Redis 地址、JWT 与 seed 配置。
- 开发时可以用 `docker compose up -d --build backend worker` 单独迭代 Python 服务。BI 或其他下游可读取导出的 JSON。
- 停止并清除本次演示数据使用 `docker compose down -v --remove-orphans`。

## 许可证

本批项目使用 MIT License，见 LICENSE。
