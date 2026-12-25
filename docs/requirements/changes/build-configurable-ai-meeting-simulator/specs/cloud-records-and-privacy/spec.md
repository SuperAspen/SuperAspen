## ADDED Requirements

### Requirement: Cloud-only browser operation
玩家 SHALL 能在无需桌面客户端、本地服务或本地模型的电脑浏览器中完成麦克风采集、云端语音讨论、总结、复盘和保存记录查询；应用 SHALL 在入会前说明云端处理内容及用途。

#### Scenario: Use a clean browser device
- **WHEN** 玩家在未安装本地客户端的电脑上授权麦克风并登录
- **THEN** 玩家可完成一场会议并在重新打开后查看已保存的云端记录

### Requirement: Separate live processing and audio retention
实时语音上传与持久原声保存 SHALL 分开授权；玩家原声默认不留存，明确开启后保存 30 天，AI 音频保存 30 天；转写、报告、状态快照和成长记录 SHALL 保留至用户删除。

#### Scenario: Audio retention is off
- **WHEN** 玩家未开启原声保存并完成会议
- **THEN** 系统不持久保存玩家原声，复盘不提供玩家原声回放或基于原声的语气分析

### Requirement: Accurate transcript and correction
系统 SHALL 按实际发言和播放内容保存发言人、时间、文本及议题；玩家 SHALL 能修正误识别的关键转写，受影响的分析 SHALL 重新计算并标记已修正。

#### Scenario: Negation is misrecognized
- **WHEN** 系统将“不能上线”识别成“能上线”，玩家修正转写
- **THEN** 依赖该句的反馈更新，原先的不可靠判断不继续作为确定结论展示

### Requirement: Disconnect and reconnect boundary
断网时系统 SHALL 明确显示已断开并暂停对未收到内容的评价；重连后 SHALL 以云端确认事件恢复，标出缺失区间，不补写缺失语音。

#### Scenario: Network drops during speech
- **WHEN** 玩家发言过程中断网且云端只收到前半段
- **THEN** 会议与复盘只使用已确认部分，缺失部分单独标记

### Requirement: Personal access, export and deletion
只有本人 SHALL 能访问个人会议、配置副本和素材；系统 SHALL 支持导出 Markdown 及仍可用的音频、删除单场及关联分支或全部个人记录，并清理不再被引用的个人素材。

#### Scenario: Delete an original meeting
- **WHEN** 玩家删除原场次
- **THEN** 关联重练分支、派生分析及不再被引用的媒体/素材失效，并能查看清理状态

### Requirement: Config snapshot and media provenance
系统 SHALL 关联场次、分支、身份、模板版本、个人覆盖、素材引用、当时可见事实、提问原话、角色反馈和后续变化；删除个人副本 SHALL 不使既有场次失去必要的复盘配置快照。

#### Scenario: Delete a personal preset after a meeting
- **WHEN** 玩家删去曾用于已完成会议的个人配置副本
- **THEN** 该会议仍能显示其当时生效的配置来源和必要快照，直至会议本身被删除

### Requirement: Per-meeting usage accounting
系统 SHALL 按场记录语音时长、合成字符、模型输入输出 Token、估算费用、实际请求和重复回调，供运维核对；重试 SHALL 不被误算作新增用户回合。

#### Scenario: Model call retries
- **WHEN** 一次复盘分析请求重试并收到重复回调
- **THEN** 用量日志保留两次实际请求及费用估算，业务结果只提交一次
