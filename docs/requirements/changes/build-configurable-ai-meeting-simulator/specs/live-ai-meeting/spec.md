## ADDED Requirements

### Requirement: Browser meeting with identity-specific briefing
玩家 SHALL 能在电脑浏览器选择会议、身份与当期可用的训练设置，阅读公共资料和本身份获授权的线索，经麦克风检查后参加中文语音会议；玩家扮演的角色席位 SHALL 由玩家接替。

#### Scenario: Join as a named character
- **WHEN** 玩家选择扮演已有角色并进入会议
- **THEN** 简报只显示该角色可见资料，会议中不再出现同名 AI 参会者

### Requirement: Dynamic agenda and turn management
主持人 SHALL 根据配置的目标和议程推进讨论；角色 SHALL 根据已听内容回应玩家、提出异议、修正立场或承认未知；玩家沉默时会议 SHALL 继续，结束时记录决定、分歧与待确认事项。

#### Scenario: Player offers an unexpected reasonable proposal
- **WHEN** 玩家提出模板未预写但与事实相容的建议
- **THEN** 角色回应其内容并按议程继续讨论，不强制回到固定台词

### Requirement: Actual-played-content boundary
系统 SHALL 以实际播放的 AI 语音及相应字幕作为角色已说内容；插话或停播后，未播放的文字 SHALL 不进入转写、后续角色引用或复盘依据。

#### Scenario: Interrupt generated speech
- **WHEN** 玩家在 AI 角色发言中插话，角色还有半句未播
- **THEN** 语音、字幕与口型同步停止，后续讨论只引用已播部分

### Requirement: Robust speech turn finalization
系统 SHALL 支持自动断句、手动结束和主动插话，使用同一回合标识只结算首个有效结束信号；转写碎片 SHALL 不被误计为多个发言回合。

#### Scenario: Competing end signals
- **WHEN** 自动断句和手动结束几乎同时到达同一回合
- **THEN** 该回合仅进入会议状态一次，统计只增加一轮发言

### Requirement: Synchronized two-dimensional participants
浏览器 SHALL 按角色配置呈现姓名、发言标记、图像、表情、动作和口型；口型及字幕 SHALL 跟随真实播放进度，在时间信息不可用时退化到音量驱动的近似表现。

#### Scenario: Voice lacks word timestamps
- **WHEN** 合成语音未提供可用的字级时间信息
- **THEN** 会议仍显示当前发言人并用音量近似口型，插话时同步停播

### Requirement: Context-grounded understanding questions
系统 SHALL 仅从玩家当时已听到的完整原话中选择理解提问，按配置的频率和难度决定是否、何时、由谁提问；玩家 SHALL 能回答、请求重述、说明不确定或跳过，系统 SHALL 分别记录这些状态。

#### Scenario: Question about unstated motive
- **WHEN** 原发言人只说“再等等”而未说明原因
- **THEN** 提问不能把私有动机当标准答案，玩家指出“他还没解释”可以被接受

### Requirement: Natural expression clarification
角色 SHALL 只在玩家意图、结论、依据、方法或指代确有影响讨论的歧义时自然追问，并 SHALL 区分表达不清、证据质疑与单纯立场分歧；会中不显示分数或表达模型提示。

#### Scenario: Direct and clear question
- **WHEN** 玩家明确问“90% 包含测试吗？”
- **THEN** 角色按信息权限回答口径，不要求玩家补齐结构化表达模型

### Requirement: Independent training pressure settings
第二阶段 SHALL 提供真实、标准、强化、专项四种理解提问频率和友好、真实、挑战、高压四级会议压力；理解难度按六级表现调整，频率、难度与压力 SHALL 独立生效。第一阶段默认标准频率、真实压力。

#### Scenario: Difficulty rises without more interruptions
- **WHEN** 玩家理解难度提升而提问频率保持标准
- **THEN** 问题可更复杂，但提问次数不因难度升级自动增加
