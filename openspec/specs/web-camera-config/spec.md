# web-camera-config Specification

## Purpose

定义 CampusGuard 前端设备与规则配置页面的可验证行为：把 `/areas`、`/cameras`、`/rules` 三个占位页替换为真实页面，覆盖责任区域管理、摄像头管理、检测范围弹窗（含画布多边形编辑）与检测规则配置，并保持既有菜单、守卫与侧栏计数不变。

## Requirements

### Requirement: 责任区域管理页

`/areas` MUST 渲染真实“责任区域管理”页（不再出现“该页面将在后续切片实现”占位文案），进入时调用 `GET /api/v1/areas` 展示区域列表：编码、名称、描述、启用状态、岗位账号、人员数、摄像头数、派发状态。`assignable=false` 的行 MUST 标红并显示“不可派发”。有 `camera:manage` 的账号显示“新增区域”“编辑”“删除”；仅 `camera:view` 的账号可读列表与“详情”，不显示新增/编辑/删除。空数据显示“暂无区域”，加载失败显示错误提示。

#### Scenario: 管理员打开责任区域管理页

- **WHEN** `admin` 登录后点击侧栏“责任区域管理”进入 `/areas`
- **THEN** 请求 `GET /api/v1/areas` 返回 6 个区域，表格显示 6 行且不含占位文案；行内容含区域编码、名称、岗位账号（如「实验楼保安亭」）、人员数、摄像头数；`assignable=true` 的区域派发状态显示“可派发”；页面显示“新增区域”按钮且每行有“详情”“编辑”“删除”按钮

#### Scenario: 不可派发区域标红

- **WHEN** 某区域 `assignable=false`（mock 返回或临时停用岗位账号）时打开 `/areas`
- **THEN** 该行表格出现红色样式或红色标签“不可派发”，可派发行不出现该标签

#### Scenario: 岗位账号只读查看

- **WHEN** `post-lab` 登录后打开 `/areas`
- **THEN** 页面正常展示区域列表（请求返回 200），不显示“新增区域”“编辑”“删除”按钮；每行仍有“详情”按钮；侧栏计数保持为 7 项

#### Scenario: 空态与加载失败

- **WHEN** mock `GET /api/v1/areas` 返回空数组，或返回 500 错误时打开 `/areas`
- **THEN** 空数组时显示“暂无区域”；500 时显示错误提示且页面不崩溃，重试后可恢复

### Requirement: 责任区域详情弹窗

`/areas` 表格每行的操作列 MUST 提供“详情”按钮，所有具备 `camera:view` 的账号可见可点，与是否具备 `camera:manage` 无关；点击 MUST NOT 修改表格行状态或触发任何写请求。点击后 MUST 打开只读弹窗，展示该区域的编码、名称、描述、启用状态、岗位账号、派发状态，以及两块明细：“人员”列出该区域在岗人员，“摄像头”列出归属该区域的摄像头（编号、名称、场景、启用状态、在线状态）。弹窗内 MUST NOT 出现新增、编辑、删除、启停等任何写操作入口。

#### Scenario: 管理员查看教学楼详情

- **WHEN** `admin` 在 `/areas` 对“教学楼”行点“详情”
- **THEN** 弹窗显示区域编码 `AREA-TEACH`、名称“教学楼”、岗位账号“教学楼保安亭”、派发状态“可派发”；人员区列出该区域 3 名在岗人员并含电话与在职状态；摄像头区列出归属教学楼的全部摄像头（编号、名称、场景、启用状态、在线状态），数量与列表“摄像头数”一致；全程不发送任何写请求，弹窗内无编辑或删除按钮

#### Scenario: 岗位账号只读查看详情

- **WHEN** `post-lab` 登录后打开 `/areas` 并对任意行点“详情”
- **THEN** 详情按钮可见可点、弹窗正常显示人员姓名与摄像头清单；人员区不显示电话与在职状态（不调用 `includeDisabled=true` 的档案接口）；弹窗内无新增、编辑、删除、启停入口

#### Scenario: 详情数据加载失败

- **WHEN** 打开详情弹窗时 `GET /staff` 或 `GET /cameras` 返回 500
- **THEN** 弹窗保留并显示错误提示与重试入口，不出现浏览器崩溃或空白页；列表页数据不受影响，重试成功后明细正常显示

#### Scenario: 明细数量与列表一致

- **WHEN** 管理员点开某区域详情，列表显示该区域人员数 3、摄像头数 1
- **THEN** 人员区显示 3 名在岗人员（不显示离职人员），摄像头区显示 1 路摄像头（含分析停用的摄像头），与列表数字一致

### Requirement: 责任区域增改删交互

责任区域页的“新增区域”“编辑”MUST 打开弹窗表单（编码、名称、描述、启用开关），编码和名称必填；提交前前端校验失败 MUST NOT 发请求。保存成功 MUST 关闭弹窗、提示成功并刷新列表；编码重复 40902、删除冲突 40901 MUST 显示后端 `message`；删除 MUST 先确认，取消不发请求。

#### Scenario: 新增与编辑区域

- **WHEN** `admin` 在 `/areas` 点“新增区域”，填写编码 `AREA-TMP`、名称“临时区域”，点“保存”；随后对新增行点“编辑”把名称改为“临时区域二”并保存
- **THEN** 新增请求 `POST /api/v1/areas` 请求体含 `code`、`name`、`enabled`，成功后弹窗关闭、列表刷新出现“临时区域”；编辑请求 `PUT /api/v1/areas/{id}` 后列表显示“临时区域二”

#### Scenario: 必填校验不发请求

- **WHEN** 在新增区域弹窗中不填编码或名称直接点“保存”
- **THEN** 出现必填提示（如“请输入区域编码”“请输入区域名称”），Network 不出现 `POST /api/v1/areas` 请求；填写合法后提示消失

#### Scenario: 编码重复与删除冲突提示

- **WHEN** 新增区域时编码填已存在的 `AREA-LAB` 并保存；或对“实验楼”点“删除”并确认
- **THEN** 保存失败时弹窗保留并显示后端 `message`（含“已存在”类提示）；删除失败时页面显示后端 `message`（含“仍有摄像头”类提示），列表不变

#### Scenario: 删除确认与取消

- **WHEN** `admin` 对某个无摄像头区域点“删除”，弹出确认框后点“确定”；或点“取消”
- **THEN** 点“确定”发送 `DELETE /api/v1/areas/{id}`，成功后列表移除该行并提示成功；点“取消”不发送任何删除请求

### Requirement: 摄像头管理页

`/cameras` MUST 渲染真实“摄像头管理”页（替换占位文案），调用 `GET /api/v1/cameras` 展示缩略图（无 `thumbPath` 时显示占位）、编号、名称、所属区域（`areaId` 为空时标红“未归属区域”）、场景、在线状态与最近心跳、分析开关及操作。有 `camera:manage` 显示“新增摄像头”“编辑”与可交互的分析开关；仅 `camera:view` 的账号只读（无新增/编辑，分析开关不可操作）。空态显示“暂无摄像头”，加载失败显示错误提示。

#### Scenario: 管理员打开摄像头管理页

- **WHEN** `admin` 点击侧栏“摄像头管理”进入 `/cameras`
- **THEN** 请求 `GET /api/v1/cameras` 返回 6 条，表格显示 6 行且不含占位文案；`CAM-02` 行显示名称「实验楼 B204 化学实验室」、所属区域「实验楼」、素材路径、在线状态（离线/在线）与心跳列、分析开关；行内有“检测范围”“编辑”按钮，页面有“新增摄像头”按钮

#### Scenario: 未归属区域与缩略图占位

- **WHEN** 某摄像头 `areaId` 为 `null`、`thumbPath` 为 `null` 时打开 `/cameras`
- **THEN** 该行所属区域列显示红色“未归属区域”字样；缩略图位置显示占位块而不是破图图标；有 `thumbPath` 的行显示对应图片地址

#### Scenario: 岗位账号只读查看

- **WHEN** `post-lab` 打开 `/cameras`
- **THEN** 页面展示列表；不显示“新增摄像头”“编辑”按钮；分析开关为禁用状态或不可切换；仍显示“检测范围”入口且弹窗内无增删改按钮

#### Scenario: 空态与加载失败

- **WHEN** mock `GET /api/v1/cameras` 返回空数组或 500 错误时打开 `/cameras`
- **THEN** 空数组显示“暂无摄像头”；500 显示错误提示并可重新加载

### Requirement: 摄像头新增与编辑

“新增摄像头”“编辑”弹窗 MUST 含编号、名称、所属区域下拉（含“未归属区域”，选项来自区域列表）、场景、素材来源（本地视频/RTSP）、原始素材路径、检测版素材路径、原始帧率；编号、名称必填，原始帧率 1–120。保存成功且响应 `dispatchWarning` 非空 MUST 用 warning 提示“该摄像头事件将无法自动派发”；编号重复 40902 等后端错误 MUST 展示 `message`；取消 MUST NOT 发请求。

#### Scenario: 新增摄像头并收到派发警告

- **WHEN** `admin` 在 `/cameras` 点“新增摄像头”，填写编号 `CAM-99`、名称“测试点位”、所属区域选择无启用岗位账号的区域、原始帧率 25，点“保存”
- **THEN** 发送 `POST /api/v1/cameras`，请求体含 `code`、`name`、`areaId`、`sourceType`、`sourcePath`、`detectPath`、`fpsOriginal`；成功后弹窗关闭、列表刷新出现 `CAM-99`；页面出现 warning 提示“该摄像头事件将无法自动派发”（后端 `dispatchWarning` 非空时）

#### Scenario: 编辑摄像头区域置空

- **WHEN** `admin` 对某摄像头点“编辑”，所属区域改为“未归属区域”并保存
- **THEN** 发送 `PUT /api/v1/cameras/{id}`，请求体 `areaId` 为 `null`；成功后该行所属区域显示红色“未归属区域”，并出现 warning 提示

#### Scenario: 编号重复与必填校验

- **WHEN** 新增摄像头时编号填已存在的 `CAM-01` 并保存；或名称留空直接保存
- **THEN** 重复编号时展示后端 `message` 且弹窗保留；名称为空时显示必填提示且不发送请求

#### Scenario: 取消不发送请求

- **WHEN** 在新增或编辑弹窗中修改内容后点“取消”
- **THEN** 弹窗关闭，不出现 `POST /api/v1/cameras` 或 `PUT /api/v1/cameras/{id}` 请求

### Requirement: 摄像头分析开关

有 `camera:manage` 时，摄像头列表的分析开关 MUST 调用 `PATCH /api/v1/cameras/{id}/status`，请求体 `{"enabled": 目标值}`（0 或 1）；成功 MUST 更新该行状态并提示；失败 MUST 回滚开关并显示后端 `message`。切换过程中 MUST 阻止重复提交。

#### Scenario: 停用与恢复分析成功

- **WHEN** `admin` 在 `/cameras` 将某行分析开关从开切到关，再切回开
- **THEN** 第一次发送 `PATCH /api/v1/cameras/{id}/status` 且请求体为 `{"enabled":0}`，成功后开关保持关闭并提示；第二次请求体为 `{"enabled":1}`，成功后开关恢复打开

#### Scenario: 切换失败回滚

- **WHEN** mock `PATCH /api/v1/cameras/{id}/status` 返回 500 错误时管理员切换开关
- **THEN** 页面显示错误提示，开关恢复到切换前的状态

#### Scenario: 只读账号不能切换

- **WHEN** `post-lab` 进入 `/cameras` 并尝试点击分析开关
- **THEN** 不发送 `PATCH` 请求（开关禁用或点击无效），不出现状态变化

### Requirement: 检测范围弹窗

摄像头每行的“检测范围”按钮 MUST 打开弹窗并调用 `GET /api/v1/cameras/{id}/regions`，列出该摄像头的检测区域（名称、类型中文名、顶点数、缓冲像素、启用状态及操作）。有 `camera:manage` 时提供“新增检测范围”“编辑”“删除”：表单含名称、类型（禁入区/禁停区/消防通道/监控区）、缓冲像素（0–200）、启用开关与多边形画布——在 16:9 画布上点击添加顶点、撤销上一点、清空，坐标归一化到 0–1，实时绘制多边形，顶点少于 3 个时不可保存并提示。保存成功 MUST 刷新列表；删除先确认；后端错误展示 `message`。无 `camera:manage` 时只读，不显示新增/编辑/删除。

#### Scenario: 打开检测范围弹窗并查看列表

- **WHEN** `admin` 在 `/cameras` 对 `CAM-02` 点“检测范围”
- **THEN** 发送 `GET /api/v1/cameras/{CAM-02 id}/regions`，弹窗列出「实验室核心操作区」，类型显示“禁入区”、缓冲像素 8、启用状态；有“新增检测范围”按钮与每行“编辑”“删除”

#### Scenario: 画布点击添加顶点并保存

- **WHEN** `admin` 点“新增检测范围”，填名称“走廊监测区”、选择类型“监控区”、在画布上依次点击 4 个点后点“保存”
- **THEN** 画布显示 4 个顶点与闭合多边形；保存请求 `POST /api/v1/regions` 请求体含 `cameraId`、`name`、`regionType`（对应 `monitor`）、`points`（4 个 0–1 之间的 `[x,y]`，保留 4 位小数）、`bufferPx`；成功后弹窗列表刷新出现新区域并提示

#### Scenario: 顶点不足与撤销清空

- **WHEN** 在检测范围表单画布上只点击 2 个点；随后点“撤销”或“清空”
- **THEN** 仅 2 个点时“保存”按钮禁用或点击后提示“至少需要 3 个顶点”且不发请求；撤销移除最后一个点；清空后画布无顶点

#### Scenario: 编辑与删除检测范围

- **WHEN** `admin` 对某检测范围点“编辑”修改缓冲像素为 10 并保存；再点“删除”并确认
- **THEN** 编辑发送 `PUT /api/v1/regions/{id}`（含 `name`、`regionType`、`points`、`bufferPx`、`enabled`），成功后列表更新；删除先弹确认，确认后发送 `DELETE /api/v1/regions/{id}`，成功后列表移除该行

#### Scenario: 岗位账号只读弹窗

- **WHEN** `post-lab` 打开“检测范围”弹窗
- **THEN** 列表正常加载，但不显示“新增检测范围”“编辑”“删除”，画布与表单不可提交

### Requirement: 检测规则配置页

`/rules` MUST 渲染真实“检测规则配置”页（替换占位文案），仅 `rule:view` 可访问：`guard`、`viewer` 侧栏无该菜单，直接访问 `/rules` MUST 被守卫拦回 `/dashboard` 并提示无权限。进入时调用 `GET /api/v1/rules`（可带 `cameraId`、`eventType`）与 `GET /api/v1/cameras` 填充筛选；表格展示摄像头、检测区域（空显示“全画面”）、事件类型、模型类型、命中类别、置信度、确认帧/最短持续/容忍中断/静止阈值、冷却、生效时段（空显示“全天”）、启用状态与操作。筛选有“查询”“重置”；空结果“暂无规则”，失败显示错误提示。

#### Scenario: 管理员打开检测规则配置页

- **WHEN** `admin` 点击侧栏“检测规则配置”进入 `/rules`
- **THEN** 请求 `GET /api/v1/rules` 返回 13 条并显示表格，不含占位文案；`CAM-02` 的 `intrusion` 行显示检测区域「实验室核心操作区」、类型「禁区入侵」、模型「通用」、类别「person」、置信度 0.45、生效时段「全天」；`CAM-01` 的 `fire` 行检测区域显示“全画面”、生效时段“全天”；页面有“新增规则”按钮

#### Scenario: 按摄像头和事件类型筛选及重置

- **WHEN** 在 `/rules` 选择摄像头为“实验楼 B204 化学实验室”并点“查询”，再选择事件类型为“烟雾”点“查询”，最后点“重置”
- **THEN** 第一次请求参数含 `cameraId=<CAM-02 id>`，表格只显示该摄像头规则；第二次参数含 `cameraId` 与 `eventType=smoke`，只剩 1 行“烟雾”；重置后请求不带筛选参数且筛选框清空

#### Scenario: 非管理员访问被拦截

- **WHEN** `post-lab` 或 `viewer_tmp` 登录后直接访问 `/rules`
- **THEN** 路由被拦回 `/dashboard` 并提示无权限；侧栏菜单不显示“检测规则配置”（`post-lab` 7 项、`viewer_tmp` 4 项）

#### Scenario: 空态与加载失败

- **WHEN** mock `GET /api/v1/rules` 返回空数组或 500 错误时打开 `/rules`
- **THEN** 空数组显示“暂无规则”；500 显示错误提示

### Requirement: 检测规则表单与联动校验

“新增规则”“编辑”弹窗 MUST 含摄像头、检测区域（按所选摄像头加载，含“全画面”）、事件类型、模型类型（只读）、命中类别多选、置信度、连续确认帧、最短持续秒数、容忍中断帧数、静止阈值、冷却时间、生效时段（起/止）、默认分级（高/中/低）、启用开关。选择事件类型 MUST 自动带出模型类型与命中类别选项（来自 `GET /api/v1/models` 中对应类型启用模型 `classes`，排除 `cloud`），并在切换类型且用户未改过参数时填入推荐默认参数。火烟跌倒 MUST 允许填连续确认帧并把静止阈值固定为 0；入侵/违停/通道占用 MUST 把连续确认帧固定为 0。前端校验：命中类别至少 1 个、置信度 0–1、各数值非负、生效时段同时为空或同时填写且起早于止；失败不发请求。保存成功刷新列表并提示，后端错误展示 `message`；删除先确认；无 `rule:manage` 不显示操作按钮。

#### Scenario: 切换事件类型联动

- **WHEN** `admin` 点“新增规则”，事件类型分别选择“明火”和“违停”
- **THEN** 选“明火”时模型类型显示“专项”，类别选项含 `fire`、`flame`、`fall`、`smoke` 且不含 `cloud`，连续确认帧可编辑、静止阈值固定 0；选“违停”时模型类型显示“通用”，类别选项含 `person`、`bicycle`、`car`、`motorcycle`、`bus`、`truck`，连续确认帧固定 0、静止阈值可编辑；推荐默认值分别填充为 `confThreshold=0.35/confirmFrames=3/minDurationSec=2...` 与 `confThreshold=0.5/confirmFrames=0/minDurationSec=180/stationary=15...`

#### Scenario: 新增规则成功与删除确认

- **WHEN** `admin` 填完合法规则（`CAM-01`、事件类型“跌落”、命中类别 `fall`、置信度 0.45、确认帧 4、持续 2、容忍 3、静止 0、冷却 60）并点“保存”；随后对该行点“删除”并确认
- **THEN** 保存请求 `POST /api/v1/rules` 请求体含 `cameraId`、`eventType:"fall"`、`modelType:"special"`、`classNames:["fall"]`、各参数与 `levelRules`；成功后弹窗关闭、列表刷新新增一行；删除先弹确认，确认后发送 `DELETE /api/v1/rules/{id}` 并从列表移除

#### Scenario: 前端校验不发请求

- **WHEN** 在新增规则弹窗中清空所有命中类别后保存；或置信度填 1.5；或只填生效开始时间；或生效开始时间晚于结束时间
- **THEN** 显示对应提示（如“请至少选择一个命中类别”“置信度阈值需在 0–1 之间”“请同时填写生效开始与结束时间”“生效开始时间需早于结束时间”），Network 不出现 `POST /api/v1/rules` 请求

#### Scenario: 后端校验错误展示

- **WHEN** 提交规则时后端返回 40001 且 `message` 为“参数校验失败：命中类别不属于该模型”
- **THEN** 弹窗保留并显示该 `message`

#### Scenario: 取消不发请求

- **WHEN** 在新增或编辑规则弹窗中修改内容后点“取消”
- **THEN** 弹窗关闭，不发送 `POST /api/v1/rules` 或 `PUT /api/v1/rules/{id}` 请求

### Requirement: 摄像头视频上传与启动检测

`/cameras` MUST 在每行操作列提供“添加本地视频”与“启动检测”两个按钮，仅 `camera:manage` 可见可点，岗位账号只读时不得显示。“添加本地视频”MUST 弹出文件选择并调用 `POST /api/v1/cameras/{cameraId}/video` 上传，成功后在最近检测区显示新任务；“启动检测”MUST 对该摄像头最近一条 `pending` 任务调用 `POST /api/v1/detection-tasks/{taskId}/start`。上传中或任务处于 `queued`/`running` 时 MUST 阻止重复启动并给出提示。

#### Scenario: 管理员上传视频并启动检测

- **WHEN** `admin` 在 `CAM-01` 行选择 `.mp4` 文件并点击“启动检测”
- **THEN** 上传返回任务 id 后启动该任务，页面提示“已加入检测队列”，任务状态显示为 `queued`

#### Scenario: 岗位账号看不到检测按钮

- **WHEN** `post-lab` 打开 `/cameras`
- **THEN** 表格不显示“添加本地视频”与“启动检测”按钮，直接请求两个接口被后端以 `40301` 拒绝

#### Scenario: 重复启动与上传失败

- **WHEN** 该摄像头已有 `queued` 任务时再次点击“启动检测”，或上传接口返回错误
- **THEN** 前端提示任务已在队列或展示上传错误，不发起重复启动请求，不跳转页面

### Requirement: 最近检测状态展示

`/cameras` MUST 在摄像头行显示该摄像头最新一条检测任务的摘要：`status` 对应的中文文案（等待/排队中/检测中/完成/失败）与事件数；无任务时显示“未检测”。页面 MUST 轮询 `GET /api/v1/detection-tasks`，在任务由 `queued` 变为 `running` 或 `done` 后更新显示，无需手动刷新。

#### Scenario: 任务完成后状态自动更新

- **WHEN** 页面显示某摄像头任务为“检测中”，算法完成上报使任务变为 `done` 且 `eventCount` 为 2
- **THEN** 下一次轮询后该行显示“完成 · 检出 2 条”，无整页刷新

#### Scenario: 无命中视频显示完成零事件

- **WHEN** 检测任务完成且 `eventCount` 为 0
- **THEN** 该行显示“完成 · 检出 0 条”，不报错、不显示异常标记

#### Scenario: 列表加载失败

- **WHEN** `GET /api/v1/detection-tasks` 返回 500
- **THEN** 最近检测列保持上一次显示值或“未检测”，页面不崩溃，不影响摄像头列表其余列
