# 建设企业合同条款协商与偏离管控平台

面向建设工程合同的多角色条款协商、文书交换与**偏离条款分级审批**系统：采购经办起草、
法务记录内部风险（私域）、通用业务批准人批准后才能把正式稿发给对方模拟账号；
针对公司三条谈判红线（**预付款 ≤ 合同总价 30%、责任上限 ≤ 总价 1 倍、保修 ≤ 12 个月**），
超过任一项都必须由**对应岗位负责人**提交/批准偏离例外，批准以「合同风险事实及其全部依赖」
为适用范围绑定，正式外发由服务端门禁逐风险核验，每项外发承诺都可追到适用批准。

系统同时保留完整的稳定条款身份、具名变量与显式引用双规范文书交换能力：
对方在本地收件模拟端理解并处理 **整稿（FULL）** 与 **变更包（DELTA）**，
可提条款修改、整稿接受或拒绝；双方同稿接受绑定快照，接受后发现依赖算错可开更正协商并停止定稿。

> 边界声明：平台内全部合同条款、主体、金额、期限、公司立场、岗位与审批安排均为
> **本题虚构商业约定**，不推断、不解释任何真实法律效力；系统不接入、不调用任何电子签服务。
> 数据存储于本机 SQLite，内置十个本地模拟账号，不连接外部业务系统（仅安装依赖时使用配置的镜像源）。

---

## 一、一键启动

### 方式 A：Docker Compose（推荐，交付物已包含 Dockerfile / docker-compose.yml）

```bash
# 在项目根目录（含 Dockerfile 与 docker-compose.yml）执行
docker compose up --build
# 浏览器打开
http://localhost:8000
```

- 容器内多阶段构建：Node 22 构建 React+TS 前端 → Python 3.12 + FastAPI 运行；
  FastAPI 直接托管 `frontend/dist`，单端口 8000 提供页面与 `/api`。
- SQLite 事实库持久化在宿主机 `./data/platform.db`（compose 卷挂载 `/app/data`），
  新表与旧库列迁移在启动时自动完成。
- 容器自带健康检查 `GET /api/health`。
- 停止：`docker compose down`（数据保留在 `./data`）；彻底重置：`rm -f data/platform.db*` 后重启。

### 方式 B：本地开发/运行（当前评测容器内已预装指定运行时）

```bash
# 一键脚本：建 venv、装依赖、类型检查+构建前端、启动 FastAPI（监听 0.0.0.0:8000）
bash scripts/start_local.sh
# 然后访问 http://localhost:8000
```

或手动分步：

```bash
# 后端（Python 3.12，固定解释器 /opt/python-3.12/bin/python3）
cd backend
/opt/python-3.12/bin/python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
.venv/bin/uvicorn app.main:app --app-dir . --host 0.0.0.0 --port 8000

# 前端（另开终端；Node 22）
cd frontend
/opt/node-22/bin/npm install --registry=https://registry.npmmirror.com \
  --cache /tmp/cc-npm-cache --no-audit --no-fund
/opt/node-22/bin/npm run typecheck   # tsc --noEmit
/opt/node-22/bin/npm run build       # 产出 dist，由 FastAPI 托管
# 开发热更新：npm run dev（Vite 5173，已把 /api 代理到 127.0.0.1:8000）
```

> 本环境 npm 默认缓存 `/home/node/.npm` 对当前用户只读时，安装请加 `--cache /tmp/cc-npm-cache`。

启动后：平台首页 <http://localhost:8000/>；OpenAPI/Swagger（全栈项目非强制，已附带）
<http://localhost:8000/docs>；健康检查 <http://localhost:8000/api/health>。

---

## 二、测试账号（本地模拟，密码统一 `demo1234`，登录页有一键卡片）

| 角色 | 用户名 | 显示名/身份 | 偏离治理中的权限 |
| --- | --- | --- | --- |
| 采购经办 | `officer` | 王立业 · 采购部 | 起草/编辑、提交通用审核、**发起偏离申请**、发送正式稿、接受、定稿 |
| 第二采购经办 | `officer2` | 张敏 · 采购部 | 验证「审批后换申请人」：新申请归属本人，不能撤回他人申请 |
| 法务 | `legal` | 李慎言 · 法务部 | 内部风险私域备注、通用法务结论；**无权批责任/保修偏离** |
| 业务批准人 | `approver` | 赵宏图 · 工程管理中心 | 通用稿批准（绑定代次+哈希）、确认定稿 |
| 制度管理员 | `admin` | 周正纲 · 风控与制度管理 | **维护公司立场阈值与岗位最高让步**、创建/撤销**岗位代理**、关闭更正案 |
| 财务总监岗 | `cfo` | 钱守正 · 财务部总监 | **预付款比例例外**批准（岗位权限上限 60%；不能批本人申请） |
| 财务副总监（代理） | `cfo_deputy` | 孙敏 · 财务部副总监 | 凭**适用范围**代理批预付：限 `advance_ratio`、≤0.60、CNY、有效期内 |
| 法务总监岗 | `liability_head` | 沈明法 · 法务部总监 | **责任上限倍数例外**批准（上限 2 倍） |
| 质量/工程总监岗 | `quality_head` | 石坚 · 质量总监 | **保修期限例外**批准（上限 24 个月）；可撤销本人岗位范围 |
| 对方模拟账号 | `counterparty` | 陈慕白 · 宏基建设集团 | 收件/核验/应用/回稿/接受/拒绝；**所有偏离接口 403，看不到内部原因与最高让步** |

**建议人工走查（偏离主线）**：

1. 用 `admin` 打开顶部导航「公司立场·偏离管控」(`/policy`)，查看三条红线、三个审批岗位与代理授权表
   （可创建一条 CFO→副总监的有限代理）。
2. 用 `officer` 打开种子合同《宏基建设产业园一期工程施工合同（协商稿）》（已扩为 12 条，含
   预付比例 `advance_ratio`、责任上限 `liability_cap`、保修 `warranty_months` 及责任定义/排除项锚点条款），
   点「🛡️ 偏离管控」进入 `/contract/<cid>/deviation`。
3. 在「① 风险事实核对」点重新核对，查看三风险状态、归一值、依赖闭包指纹与问题；
   在「② 偏离申请」对超红线项提交申请（会生成 10 分钟专家任务）。
4. 换 `cfo` / `liability_head` / `quality_head` 登录，在「③ 分岗批准」做**窄范围批准**
   （例如申请预付 80% 只批 30%、责任 2 倍只批 1 倍，明确币种/上限/条款组合）；
   可故意用同一账号申请并自批（被 `SELF_APPROVAL_FORBIDDEN` 拒绝）、用代理超范围批（被 `DELEGATION_SCOPE_EXCEEDED` 拒绝）。
5. 回 `officer` 把变量改成获准的窄值，在「④ 外发检查」看到每条承诺追到批准后，回编辑器发送正式稿；
   发送弹窗与服务端同一门禁，伪造前端状态无效。
6. 也可直接进「演示与自检」一键运行全部 133 项检查，或单跑 `deviation_governance` 场景查看 69 项明细与跳转合同。

---

## 三、题目要求的落实方式（对照）

### 1. 公司立场与三风险事实核对（`backend/app/policy.py`，纯函数引擎）

管理员设定的虚构立场（种子默认，可在 `/policy` 调整并写审计）：

| 风险 | 归一指标 | 立场红线 | 审批岗位 |
| --- | --- | --- | --- |
| `advance_ratio` 预付款比例 | 小数（`0.30`=30%；支持 `%` 单位与金额对交叉核对） | ≤ 0.30 | 财务总监岗 `pos_cfo` |
| `liability_multiple` 责任上限倍数 | 责任上限金额 / 合同总价（同币种；有显式 `fx_rate` 变量才可换算） | ≤ 1.0 | 法务总监岗 `pos_liability_head` |
| `warranty_months` 保修期限 | 期限按单位归一到月（个月/月=1、年=12、周=7/30.4375、日=1/30.4375） | ≤ 12 | 质量/工程总监岗 `pos_quality_head` |

事实口径严格按题意：

- 商务事实**只来自已确认的金额/币种/比例/月数变量与显式条款引用**，不做自然语言自动读合同；
  正文硬编码数字只在「与同一子句中经 `⟦v:key⟧` 标记引用的确认变量同维数」时做确定性比对
  （阿拉伯/中文数字、`%`、`百分之…`、带币种金额），冲突即报 `BODY_VARIABLE_CONFLICT`，
  **列出正文值与变量值，绝不挑较有利一边计算**。
- 缺金额/单位 → `pending_supplement`；缺风险变量 → `missing`；同金额不同币种且无明确换算约定
  → `unverifiable_currency`（倍数保持 `None`，不默认 0 或 1 倍）；比例变量与金额推算不一致
  → `conflict`（如总价改动后预付金额未同步）。这些状态下门禁一律阻断，且任何批准都不能治愈事实冲突。

### 2. 采用的审批组织：依赖绑定的有限许可（只实现这一套，不做双引擎）

批准不绑定「某一条原文是否一样」，而是绑定 **此合同 + 该风险的确认事实及其全部依赖**，
范围 JSON 明确写出：`contract_id`、风险项、`bound_value` 上限、指标单位、`currency` 币种、
`narrowed`（是否窄于申请）、`clause_combination`（不可移用的稳定条款 id+标题+正文 sha256）、
`dependency`（供给变量身份/类型/单位、条款正文哈希、显式引用传递闭包边）与 `scope_fingerprint`。

- 指纹覆盖策略版本/阈值、变量 key/kind/unit（**不含显示标签与被上限约束的指标数值**——
  负责人可批更窄值、经办随后把变量改到获准值不应使结构范围失效）、条款正文哈希与引用闭包；
  联系人等与三风险闭包无关的改动（联系人变量/`c_contact` 条不在任何闭包内）指纹不变。
- 无关改动路径：`POST .../deviation/recheck` 做依赖闭包 diff，生成一条 **3 分钟 `dependency_recheck`
  真实专家任务**（台账落 `expert_tasks`），原批准凭指纹匹配沿原范围保留；工时对照固定为
  全审反事实 3 专家 ×10 分钟 = 30 分钟 vs 依赖复核 3 分钟（报告 `workload` 同时给出，
  但系统只实际运行依赖绑定路线，不创建全审任务）。
- 前提变化路径：总价/责任定义/排除项条款正文/引用边/变量单位或币种变化 → 指纹失配，
  门禁报 `DEVIATION_SCOPE_DEPENDENCY_CHANGED` 并给出逐项 diff；数值突破旧上限 →
  `DEVIATION_SCOPE_BOUND_EXCEEDED`；批准被撤销 → `DEVIATION_SCOPE_REVOKED`。
  必须重新取得**该风险对应岗位**的例外或改约；**保修批准永远不会替责任/预付放行**
  （门禁按 `risk_key` 分别匹配，trace 中每个风险只挂自己的批准）。
- 跨合同不可拼接：批准行带 `contract_id`，门禁只查本合同批准并二次校验 scope.contract_id；
  另有 `dev_splice_target` 情景证明 A 合同批准在 B 合同门禁中不可见。

### 3. 申请、分岗批准与权限红线（`deviation_service.py`）

- 申请 `POST /api/contracts/{cid}/deviation/requests`：快照当时风险事实与指纹，
  为对应岗位负责人生成一条 `full_review` 专家任务（**10 分钟**台账工时，指派真实账号）。
- 批准 `POST /api/deviation/requests/{rid}/decide`：
  - **审批人不能批准本人申请**（`SELF_APPROVAL_FORBIDDEN` 403，先于权限判断）；
  - 仅岗位负责人（账号+角色匹配）或持有**有效岗位代理**者可批；代理必须声明风险集合、
    上限、币种、有效期，服务端逐项校验（`DELEGATION_SCOPE_EXCEEDED` / 币种不匹配 / 过期 / 风险不属于岗位均 403）；
  - 批准上限只能**等于或窄于**申请值（`SCOPE_WIDER_THAN_REQUEST` 422），且不得超过该岗位
    内部最高让步权限（`ABOVE_POSITION_AUTHORITY` 403；管理员可在 `/policy` 调整权限并写 `policy_audit`）；
  - 批准时以当前工作稿重算依赖闭包；批准记录只追加，可由岗位负责人/管理员撤销
    （`POST /api/deviation/approvals/{aid}/revoke`），撤销原因入事实表，历史不删。
- 申请可由申请人撤回（`NOT_APPLICANT` 防止他人撤回）。

### 4. 正式外发门禁（接入既有 `issue_package` 同一事务）

`POST /api/contracts/{cid}/packages` 在原有「完整性校验 + 代次/哈希匹配的通用业务批准 +
乐观锁」之后，于**同一个 `BEGIN IMMEDIATE` 事务**内调用偏离门禁：实时重算三风险事实、
装载本合同全部批准并按「指纹相等 + 上限覆盖 + 币种兼容 + 未撤销」匹配。

- 任一风险处于 conflict/不可换算/待补/缺失，或超红线却无匹配有效批准 →
  `403 DEVIATION_GATE_BLOCKED`，`details.blockers` 给出全部阻断与依赖变化明细，**不产生发包事实**；
- 通过时把每条风险的依据（`policy_within` 或 `scope_approval` + 批准 id/窄批/代理/指纹）
  序列化写入新列 `packages.deviation_trace_json` 与 `deviation_gate_passed` 事实；
  `GET /api/packages/{pid}/deviation-trace` 供内部页追溯（对方账号 403）。
- 请求体里任何 `deviation_approved` / `client_gate_passed` / `skip_deviation_gate` /
  `scope_approval_ids` 等字段都被忽略——HTTP 验证用伪造体证明仍被 403 拦截，
  **未获范围不可能靠前端改状态发送**。

### 5. 接受后依赖算错 → 更正协商（不删历史、不伪装全绿）

`POST /api/contracts/{cid}/corrections` 开启更正案：记录触发包与双方接受哈希，写
`correction_opened` 事实；`finalize_contract` 在就绪检查后调用 `assert_no_open_correction`，
存在 open 更正案即 `409 CORRECTION_OPEN` 停止定稿。已发稿、双方接受行、偏离申请/批准/专家任务
全部保留；更正完成后由内部 `POST /api/corrections/{id}/close` 关闭，再走新稿协商与重新接受。
情景 `dev_correction` 断言：接受数仍为 2、包仍 applied、保修批准仍 active、关键事实 kind 齐全。

### 6. 与既有文书交换体系的关系（保留并增强）

- 稳定条款 id、`⟦v:key⟧`/`⟦r:id⟧` 显式标记、FULL/DELTA 包、原子应用、三方稳定 id 合并、
  同稿接受快照绑定、历史还原、并发乐观锁、撤回/退出、规模字数电池全部原样保留；
  种子故事合同扩为 12 条/11 变量（新增 `cl_advance`/`cl_liability_def`/`cl_liability`/`cl_warranty`
  与 `advance_ratio`/`liability_cap`/`warranty_months`，初始值均在立场边界内），
  原 8 个场景与 64 项检查在新门禁下仍全部通过（空白模板场景在自检中补齐合规风险变量）。
- 私域隔离沿用并扩展：偏离总览/立场/代理/追溯/更正接口均要求我方内部角色，对方账号一律 403；
  新事实 kind 不在对方时间线白名单内；文书包载荷与快照在生成侧不含任何偏离内部数据；
  HTTP 脚本以对方账号扫描撤销内部原因标记 `REVOKE-INTERNAL-MARKER-7Q2` 零命中。

### 7. 页面交付（五个规定页面 + 导航）

- 顶部导航新增「**公司立场·偏离管控**」(`/policy`，`PolicyAdmin.tsx`)：三条红线与岗位卡片、
  阈值/最高让步/内部口径编辑（管理员）、岗位代理创建/撤销与审计表、全部合同偏离工作区入口。
- 合同卡片与编辑器页头新增「**🛡️ 偏离管控**」→ `/contract/:cid/deviation`（`Deviation.tsx`），
  五个标签页对应题目交付：
  1. **风险事实核对**：三风险状态/归一值/问题/正文字面量/依赖闭包与指纹、工时对照、依赖复核按钮；
  2. **偏离申请**：按风险填表申请、申请/专家任务/批准范围时间线、申请人撤回；
  3. **分岗批准**：按当前账号身份计算审批权（主岗/代理/本人禁止），窄范围批准表单、
     批准台账与撤销、真实专家任务台账；
  4. **外发检查**：门禁报告（每条承诺→依据→批准→上限→指纹）、阻断与依赖变化明细、
     已发包偏离追溯、前往发送；编辑器发送弹窗在 `DEVIATION_GATE_BLOCKED` 时展示阻断并直达本页；
  5. **更正协商**：开启/查看/关闭更正案与定稿停止提示。
- `Login` 页提供全部十个账号一键卡片；`Contracts` 卡片新增偏离入口；`Demo` 页新增
  `deviation_governance` 场景（69 项检查）与全部自检计数。

### 8. 题目六个验证点的复现位置

| 规定验证点 | 情景合同 demo_tag | 进程内检查 | HTTP 检查 |
| --- | --- | --- | --- |
| 同金额不同币种（100万元 CNY vs 100万 USD 无约定不算比例；加 `fx_rate` 后算 7.2 倍） | `dev_currency` (G3) | 含 | 立场/门禁接口 |
| 月数改单位（18 个月→18 日≈0.59 月→18 年=216 月→恢复） | `dev_unit` (G4) | 含 | — |
| 正文与变量冲突（硬编码 24 个月 / 百分之八十 vs 变量 18 / 0.30） | `dev_body_conflict` (G5) | 含 | — |
| 引用责任定义变化（改 `c_liab_def` 正文→指纹失配→新批准） | `dev_ref_change` (G2) | 含 | — |
| 审批后换申请人（王立业申请 W_A→张敏新申请 W_B；不能撤他人申请） | `dev_applicant` (G6) | 含 | — |
| 外发瞬间撤例外（quality 撤销 W_V→门禁 REVOKED→伪造体仍 403） | `dev_revoke` (G8) | 含 | 含（撤销门禁+伪造发送+标记泄露） |
| 样例主线（100万/100万/30%/18月三岗窄批→仅改联系人 3 分钟沿原批→总价50万责任100万=2倍→新责任例外；旧保修不替责任放行） | `deviation_golden` (G) | 含（约 30 项） | 终态三批准追溯 |
| 接受后依赖算错停定稿开更正、记录全保留 | `dev_correction` (G9) | 含 | — |
| 批准不可跨合同拼接 / 改约路线闭环 | `dev_splice_target` (G7)、`dev_amend_route` (G10) | 含 | — |

---

## 四、验证方式与**实际执行结果**（本仓库交付前在当前容器内真实跑过）

1. **后端进程内场景电池（干净 SQLite 重建后）**
   ```bash
   cd backend && .venv/bin/python -m app.verifier
   # 结果：overall_ok=True，133/133 checks 通过，9 个场景全部 PASS，退出码 0
   ```
   明细：规模双路计量 20/20、偷换定义 8/8、删定义悬空拦截 6/6、插条稳定合并 7/7、
   并发出具 3/3、泄露扫描与越权 5/5、接受后再改/还原/再定稿 10/10、撤回退出 5/5、
   **偏离治理 `deviation_governance` 69/69**（覆盖上述全部验证点与样例叙事）。
   原始报告可在 `POST /api/demo/verify` 的 JSON 与页面「演示与自检」查看。

2. **HTTP 端到端（对运行中的 uvicorn，含真实外部视角与偏离 HTTP 验证）**
   ```bash
   cd backend && .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 &
   /opt/python-3.12/bin/python3 scripts/verify_http.py http://127.0.0.1:8000
   # 结果：43 通过，0 失败，打印 HTTP_VERIFY_ALL_PASS，退出码 0
   ```
   含：健康检查、无账号 401、十个账号中原四账号+六个新账号登录与错误密码 401；
   `/api/demo/verify` 经 HTTP 重跑 **133/133**（deviation_governance 69/69）；
   原泄露合同对方全表面扫描无 `LEAK-MARKER`、越权 403；
   新增偏离段：立场红线值 0.3/1.0/12、对方访问立场/代理接口 403、样例合同终态三风险批准追溯、
   对方读偏离总览 403、`dev_revoke` 实时 `DEVIATION_SCOPE_REVOKED`、
   **伪造 `deviation_approved/skip_gate` 体发送仍 403 `DEVIATION_GATE_BLOCKED`**、
   撤销内部标记在对方详情零命中；FastAPI 托管 `dist/index.html` 200。

3. **前端工程**
   ```bash
   cd frontend && /opt/node-22/bin/npm run typecheck   # tsc --noEmit，退出码 0
   cd frontend && /opt/node-22/bin/npm run build       # vite build 成功
   # 产物：assets/index-*.js 约 315.7 kB（gzip 约 102 kB）、index-*.css 27.8 kB（gzip 6.5 kB）
   ```
   并经运行中的服务 curl 验证：`/` 与深链 `/contract/<id>/deviation`（SPA 回退）均 200、
   `/assets/index-*.js|css` 200、`/openapi.json` 含全部 15 个新偏离路径。

4. **后端编译与配置**：`.venv/bin/python -m compileall app` 通过；新模块仅使用标准库与既有
   FastAPI/SQLite 依赖，`backend/requirements.txt` 未新增依赖；Dockerfile 多阶段与
   docker-compose 配置保持标准语法（本评测容器内无 `docker` 二进制，**未在本机执行
   `docker compose build`**；Docker 构建会在 web 阶段重新 `npm run build`、在 api 阶段拷贝
   全部新模块，`.dockerignore` 已排除本地 `dist/node_modules/.venv/data`）。

> 说明：当前工作区 `data/platform.db` 保留了上述 HTTP 验证后的数据库（含自检重建的全部
> `demo_tag` 场景合同与干净种子合同 `CT-2026-001`）。在页面「演示与自检」运行全部自检会
> 重置并重建 `demo_tag` 合同并把公司立场恢复为默认值，不影响种子合同与手工合同；
> 删除 `data/platform.db*` 重启即恢复仅种子状态（并自动建全部新表）。

---

## 五、目录结构

```
/workspace/167-feature-1
├── Dockerfile                 # 多阶段构建（前端 build + FastAPI 运行）
├── docker-compose.yml         # 一键启动 + 数据卷 + 健康检查
├── .dockerignore / .gitignore
├── README.md
├── scripts/
│   ├── start_local.sh         # 本地一键启动（venv+npm+typecheck+build+uvicorn）
│   └── verify_http.py         # HTTP 端到端验证（stdlib，43 项，含偏离门禁）
├── data/                      # SQLite 事实库（运行时生成，compose 卷挂载）
├── backend/
│   ├── requirements.txt       # fastapi / uvicorn[standard] / pydantic
│   └── app/
│       ├── main.py            # FastAPI 路由（含 15 个偏离端点）、SPA 托管、/docs
│       ├── db.py              # SQLite schema（含 7 张偏离表）、10 个账号种子、迁移
│       ├── protocol.py        # 协议引擎：标记/校验/渲染/diff/包/原子应用/三方合并/故事语料
│       ├── policy.py          # 【新】公司立场、单位币种归一、正文字面量比对、
│       │                      #      依赖闭包+结构指纹、三风险核对、门禁匹配与工时对照（纯函数）
│       ├── deviation_service.py # 【新】立场/代理/核对/申请/分岗批准/撤销/复核/门禁/更正服务
│       ├── deviation_scenarios.py # 【新】偏离治理 69 项端到端情景（G–G10 十份合同）
│       ├── services.py        # 业务状态机、既有闸门、事务、角色塑形、接受/定稿、更正拦截
│       └── verifier.py        # 133 项自检电池（9 场景，注册 deviation_governance）
└── frontend/
    ├── package.json / vite.config.ts / tsconfig.json / index.html
    └── src/
        ├── main.tsx / App.tsx / auth.tsx / api.ts / protocol.ts / types.ts / styles.css
        ├── components/        # ui、DiffView、Toast
        └── pages/             # Login Contracts Editor Review Inbox Compare Final Demo
                               # PolicyAdmin（公司立场/代理） Deviation（五标签偏离工作区）
```

新增数据表：`policy_positions`（立场阈值/岗位权限/内部口径）、`policy_audit`（立场与代理审计）、
`position_delegations`（岗位代理适用范围）、`risk_check_runs`（风险核对运行快照）、
`deviation_requests`（偏离申请）、`deviation_approvals`（范围批准，含 scope JSON 与撤销状态）、
`expert_tasks`（真实专家/复核任务与工时）、`correction_cases`（接受后更正案）；
`packages` 新增 `deviation_trace_json` 列（旧库启动自动 ALTER）。

---

## 六、主要 API（完整契约见 `/docs` OpenAPI）

- 认证：`GET /api/accounts`、`POST /api/auth/login`、`GET /api/me`（请求头 `X-Account-Id`）
- 合同与既有流程：`GET/POST /api/contracts`、`GET /api/contracts/{id}`（按角色塑形）、
  条款/变量编辑、`/validation`、`/working-diff`、审核轮次与法务/批准、
  包收发/应用/回稿/采纳/拒绝/撤回、接受/定稿/时间线/快照对照、`/api/demo/*`。
- **偏离治理（均为我方内部接口，对方角色 403）**：
  - 立场与代理：`GET/PUT /api/policy/positions[/{risk_key}]`、
    `POST /api/policy/delegations`、`POST /api/policy/delegations/{did}/revoke`
  - 合同工作区：`GET /api/contracts/{cid}/deviation/overview`、
    `POST .../deviation/risk-check`、`POST .../deviation/outgoing-check`、
    `POST .../deviation/recheck`、`POST .../deviation/requests`
  - 审批：`POST /api/deviation/requests/{rid}/decide`、
    `POST /api/deviation/requests/{rid}/withdraw`、
    `POST /api/deviation/approvals/{aid}/revoke`
  - 追溯与更正：`GET /api/packages/{pid}/deviation-trace`、
    `POST /api/contracts/{cid}/corrections`、`POST /api/corrections/{case_id}/close`
- 错误响应统一 `{ok:false,error:{code,message,details}}`；偏离相关典型码：
  `DEVIATION_GATE_BLOCKED`(403，details.blockers)、`SELF_APPROVAL_FORBIDDEN`(403)、
  `POSITION_NOT_AUTHORIZED`(403)、`DELEGATION_SCOPE_EXCEEDED/CURRENCY_MISMATCH`(403)、
  `ABOVE_POSITION_AUTHORITY`(403)、`SCOPE_WIDER_THAN_REQUEST`(422)、
  `RISK_FACT_NOT_READY`(422)、`CORRECTION_OPEN`(409)。

---

## 七、故障排查

- **8000 端口被占**：`pkill -f "uvicorn app.main:app"` 或换端口 `bash scripts/start_local.sh 8010`。
- **npm EACCES（/home/node/.npm 属主 root）**：npm 命令加 `--cache /tmp/cc-npm-cache`。
- **pip 慢**：已配置清华源；Dockerfile 内通过 `PIP_INDEX_URL` 指定。
- **想重置全部演示数据**：页面「演示与自检」→ 运行全部自检（只清 `demo_tag` 合同并恢复默认立场）；
  或停服务后删除 `data/platform.db*`，重启自动建表、播种十个账号与种子故事合同。
- **前端改动后页面没变**：生产模式由 FastAPI 托管 `frontend/dist`，需重新 `npm run build`；
  开发模式用 `npm run dev`（Vite 5173 代理 `/api → 127.0.0.1:8000`）。
