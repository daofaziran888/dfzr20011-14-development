# 水域生态巡护记录

巡护员、监测员和河长在移动端中记录水域生态巡护路线、水质采样与岸线变化，支持离线工作、断网回传和现场照片归档。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 巡护路线 | `patrol_route` | 路线 | 路线名称、起止点位、巡护频次 |
| 水质采样 | `water_sample` | 采样记录 | 采样点、pH值、溶解氧 |
| 岸线变化 | `bankline` | 岸线记录 | 观测点位、变化类型、变化幅度 |
| 岸线图组签收单 | `bankline_photo_group` | 图组签收单 | 观测记录、拍摄日、全景/近景/标识三张照片号、签收状态 |
| 设备待办 | `device_todo` | 设备待办 | 设备编号、关联照片号、待办类型 |
| 物种观察 | `species` | 物种记录 | 物种名称、个体数量、观察生境 |
| 气象观测 | `weather` | 气象记录 | 观测时间、气温、风速 |
| 现场影像 | `photo` | 影像记录 | 拍摄位置、拍摄时间、图片描述 |
| 污染事件 | `pollution` | 事件记录 | 事件描述、发现位置、污染类型 |
| 监测设备 | `device` | 设备 | 设备编号、设备类型、安装位置 |
| 离线同步 | `offline_sync` | 同步队列 | 同步类型、数据条数、创建时间 |
| 任务派发 | `dispatch` | 任务单 | 任务内容、指派人员、执行时段 |
| 月度简报 | `report` | 简报 | 简报周期、覆盖河段、异常项数 |
| 整改督办 | `rectify` | 整改单 | 整改事项、责任单位、整改期限 |
| 季度评估 | `season_report` | 评估报告 | 评估指标、数据来源、评分结果 |
| 本底调查 | `baseline` | 调查记录 | 调查区域、调查方法、调查人员 |
| 预警阈值 | `warning` | 阈值配置 | 监测指标、预警上限、预警下限 |
| 巡护船艇 | `vehicle` | 船艇记录 | 船艇编号、船艇类型、巡航里程 |
| 协调会议 | `meeting` | 会议记录 | 会议主题、参会单位、决议事项 |
| 界桩标识 | `marker` | 界桩 | 界桩编号、经纬度、设置日期 |

## 岸线图组签收单（本轮复测）

针对同一段冲刷边缘的「全景 + 护坡近景 + 桩牌」三张照片，新增独立签收流程，
前端入口为左侧导航「岸线图组签收」（`/bankline-photo-group`），可多选相册照片、
逐条查看能否用于本轮复测，并回查待核办件与未采用图组。

领域规则（`app/services/bankline_photo_group.py`，测试见
`backend/tests/test_bankline_photo_group.py`）：

- 只有**同一岸线记录、同一拍摄日**的照片能组成签收；日期不一致判待核办。
- 图组固定三个角色：全景（远景）、近景（护坡近照）、标识（桩牌）；
  同一照片号在一张签收中只计一次，不能把同一张照片算三个角色；
  相册里重复进入两次的护坡近照仍只对应一个照片号。
- 同角色的不同照片（如两队各自拍到的等效桩牌）至多一张进入本次图组，
  其余照片保留自己的记录，进入「未采用图组」可回查。
- 未传完 / 上传失败 / 混入第二组时，签收单为「待核办」，并生成指回原设备的
  `device_todo` 待办；完整图组确认前 `pending` 不为完成态。
- 同一观测同一拍摄日只采用第一张齐套图组；后续完整图组记「未采用」；
  同设备同图组号的重传/迟到回执幂等返回原单，不重复建单。
- 岸线记录执行「登记岸线」时（`BanklineService`），必须存在已确认的齐套签收单，
  并把图组三张照片一次性绑定到该观测，实际新增三条
  `photo_of_bankline` 关联；缺件或两组混用则拒绝办结。

专用接口（路由 `app/routers/bankline_group.py`，优先于通用资源路由注册）：

```text
POST /api/bankline/receipts                         提交图组（多选+逐条研判）
GET  /api/bankline/receipts?observation_id=&status= 签收单台账
GET  /api/bankline/receipts/{id}                    签收单明细
POST /api/bankline/receipts/{id}/confirm             确认签收（齐套闸门）
POST /api/bankline/receipts/{id}/upload              回传单张照片上传状态
POST /api/bankline/receipts/{id}/ack                登记迟到回执
GET  /api/bankline/receipts/{id}/device-todos       本单设备待办
GET  /api/bankline/unused-groups?observation_id=     回查未采用/混用图组
GET  /api/bankline/pending-reviews                  待核办件
GET  /api/bankline/device-todos?device_id=          按原设备查待办
GET  /api/bankline/{bankline_id}/receipts           观测的签收单与证据状态
GET  /api/bankline/{bankline_id}/photos             观测已绑定影像
POST /api/bankline/{bankline_id}/register           从岸线列表办理登记岸线
```

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
