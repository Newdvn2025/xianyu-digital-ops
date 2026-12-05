# 工作台数据协议 v1

`工作台数据.json` 是 Agent 维护的经营台账。标题、描述、素材等内容保存在各自文件。工作台 HTML 是台账的可浏览快照，用户直接打开 HTML 使用。演示来自模板内独立数据，生成经营工作台时剥离该数据。切换宿主时用[单商品交接](handoff.md)，保留本机主台账里的其它商品、候选和历史。

根对象包含：

| 字段 | 形状 |
| --- | --- |
| `schemaVersion` | 整数 `1` |
| `workspace` | `{name, updatedAt}`，名称和含时区 ISO 8601 时间 |
| `candidates` | 数组，每条 `{id, name, summary, source, status}`，状态为 `candidate`、`deferred` 或 `selected` |
| `products` | 商品对象数组 |

每条商品结构如下，字段名及状态取值区分大小写。可参照包内 [示例数据](../assets/example-state.json)。

| 字段 | 形状 |
| --- | --- |
| `id`、`name`、`summary`、`price` | 字符串。ID 在商品数组唯一，建议与目录短名相同；价格为已知展示值，未定用空字符串 |
| `stages` | 五个键 `research`、`prepare`、`listing`、`publish`、`delivery`。每个值为 `{status, note}` |
| `assets` | 数组 `{kind, label, path}`。路径相对于工作区根目录，用正斜线，不包含盘符、绝对路径、`..`、查询或链接。文件类型 `brief`、`source`、`package`、`title`、`description`、`image`、`delivery`、`other` |
| `approvals` | 数组 `{stage, status, scope, at}`。阶段使用上面的五个键，状态为 `pending`、`approved`、`declined`；`scope` 记具体动作、范围和版本；待确认的 `at` 可留空 |
| `history` | 数组 `{at, stage, note}`。追加每次阶段变化和脱敏回执，用含时区 ISO 8601 时间，原流程使用东八区 |
| `nextAction` | 当前最直接的下一步，用字符串 |
| `marketplace` | `{itemId, status}`。状态 `unlisted`、`review`、`live`、`unknown`，ID 未知留空 |
| `delivery` | `{status, expiresAt}`。状态 `off`、`prepared`、`enabled`、`verified`；到期日为 `YYYY-MM-DD`，未知留空 |

阶段状态 `todo`=待开始，`doing`=进行中，`review`=待确认，`blocked`=待补条件，`done`=完成，`skipped`=跳过。`note` 说明依据、阻塞或跳过原因。选品阶段跳过时保留授权来源。发布提交与在售用独立的平台状态表示。发货准备、启用和有交付回执分别记载。

阶段受阻时，在 `note` 中写已完成产物、脱敏故障、试过的办法和恢复条件，并把最直接的动作写进 `nextAction`。发布及交付按[阶段验收](workflow.md)记入脱敏历史；`audit` 提醒缺索引和缺回执，证据有效性需经用户或当前授权工具确认。

每次修改前读现有版本，修改对应商品和待确认项，追加必要的历史后更新 `workspace.updatedAt`。敏感发货配置在用户选择的私有工具内维护。台账只保存文件索引、有效期和脱敏回执，公开分享前也核对路径与备注。
