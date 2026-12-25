## ADDED Requirements

### Requirement: Replay from a historical turn
玩家 SHALL 能从一次关键发言前恢复当时身份、配置快照、已公开事实、各角色私有状态、议程和剩余时间，重新发言并生成独立分支；原场次 SHALL 保持只读。

#### Scenario: Replay before a later disclosure
- **WHEN** 玩家回到第 4 分钟重说，而关键线索在第 7 分钟才披露
- **THEN** 新分支的角色在第 4 分钟不知道该线索，原场次记录不变

### Requirement: Reopen with another identity
第二阶段 SHALL 允许玩家从会前用同一场景的另一身份重开会议，重新分配职责、可见资料和 AI 席位；上一轮未披露的私有信息 SHALL 不进入新一轮公共记忆。

#### Scenario: Switch from developer to customer
- **WHEN** 玩家完成开发人员身份会议后以客户身份重开
- **THEN** 新简报仅提供客户资料，两轮记录分别保留并可比较

### Requirement: Compare branches with configuration provenance
第二阶段 SHALL 并排展示原场次与重练分支的提问、论证、角色回应和结果，标明每一分支的身份、事实版本与配置来源；比较 SHALL 说明 AI 后续生成具有变动性。

#### Scenario: Compare changed wording
- **WHEN** 玩家在相同片段使用另一种表达方式重练
- **THEN** 界面显示两次实际回应及各自配置，不将单次差异宣称为必然因果

### Requirement: Eight evidence-backed growth dimensions
第二阶段 SHALL 按倾听理解、信息分析、问题发现、独立思考、提问能力、逻辑表达、互动协作、总结决策八项能力展示 L1–L5 或样本不足，并可按近 7、30、90 天回到原话与反馈；系统 SHALL 不生成综合百分制。

#### Scenario: Too little evidence for a level
- **WHEN** 某项能力只有跳过或收音失败的片段
- **THEN** 成长页显示样本不足，不默认给 L1

### Requirement: Distinguish assisted and familiar performance
成长记录 SHALL 分开教练引导、角色点名和自主完成，并分开首次尝试、片段重练、换身份重练、陌生主题及玩家编辑过隐藏线索的熟悉材料场次。

#### Scenario: Correct answer after a prompt
- **WHEN** 玩家在角色点名后准确复述他人观点
- **THEN** 系统记录准确理解，但不据此认定玩家已自主发现问题
