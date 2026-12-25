## ADDED Requirements

### Requirement: Player-led meeting summary
会议结束时主持人 SHALL 先邀请玩家概括目标、共识、分歧、待确认事项和下一步，再展示系统纪要；复盘 SHALL 标出把建议写成决定、把沉默写成赞同或虚构负责人等偏差。

#### Scenario: Unresolved suggestion in summary
- **WHEN** 玩家把尚未表决的建议总结为已决定事项
- **THEN** 复盘引用当时发言指出仍有分歧，并允许玩家重说总结

### Requirement: Evidence-bounded review
复盘 SHALL 先展示发言当时可听、可知的内容，允许玩家先独立作答，再展示原话、合理解释、未知之处和后续变化；反馈 SHALL 能定位来源片段，证据不足时不得给出确定判断。

#### Scenario: Later clue does not rewrite past knowledge
- **WHEN** 角色的真实动机在提问后才披露
- **THEN** 复盘不以该动机判定玩家此前的理解错误

### Requirement: Coach views and communication models
系统 SHALL 由一位主教练按理解、思维、逻辑、表达和互动视角提供证据可追溯的反馈；支持自由表达或指定 PREP、SCQA、金字塔、FFC、STAR、5W1H、SBI、DESC 模型。第一阶段 SHALL 至少支持前四种模型，第二阶段补齐全部八种和五个视角。

#### Scenario: Structurally complete but unsupported argument
- **WHEN** 玩家按 PREP 说满四步但理由不能支持结论
- **THEN** 反馈指出具体推理缺口，不因结构完整而判为论证充分

### Requirement: Style transformation preserves meaning
系统 SHALL 允许玩家在直接、委婉、分析、提问、协商、总结、认可等风格之间改述同一观点，并核对事实、立场与不确定性是否保留。

#### Scenario: More decisive wording changes uncertainty
- **WHEN** 玩家把尚未核实的风险改述为确定事实
- **THEN** 反馈标出事实强度变化并提示重新表达

### Requirement: Independent focused exercises
系统 SHALL 提供听懂别人、发现问题、形成观点、高质量提问、结构化表达、应对质疑、发言风格、会议总结、即兴发言九类专项，可从训练大厅或历史片段进入；第一阶段 SHALL 先交付理解、发现问题、提问和结构化表达四类，第二阶段补齐九类。

#### Scenario: Enter an exercise from a meeting fragment
- **WHEN** 玩家从历史片段选择“发现问题”专项
- **THEN** 练习保留该片段来源，先收集玩家回答再展示反馈，原会议记录不变

### Requirement: Player review of AI participants
第二阶段 SHALL 允许玩家选择 AI 角色的发言，先引用原话独立点评或替其改述，再查看教练对照；教练 SHALL 区分对论证质量的判断与对角色立场的赞同。

#### Scenario: Critique a role's evidence
- **WHEN** 玩家指出角色将同源消息当成两份独立证据并尝试改述
- **THEN** 教练核对原话与当时材料，说明合理质疑和玩家新增推断各是什么

### Requirement: Review provenance for personalized content
定制会议的复盘 SHALL 显示使用的模板版本、个人覆盖配置和熟悉材料标记；任何角色设定或未公开配置 SHALL 不被当成玩家当时应知事实。

#### Scenario: Customized role motive was private
- **WHEN** 玩家会前修改一名角色的私有动机但会议中该动机未披露
- **THEN** 对其他未获知该动机的参与身份，复盘不以该设定作为正确回答依据
