## ADDED Requirements

### Requirement: Versioned meeting templates
系统 SHALL 将会议目标、议程、角色阵容、公共事实、私有线索、披露条件、事件、结束条件、互动规则和训练关注点保存为可校验的版本化模板；每次入会 SHALL 固定模板版本、事实变体和个人覆盖配置。

#### Scenario: New meeting uses a saved revision
- **WHEN** 内容作者发布新模板版本，玩家用该版本入会
- **THEN** 场次记录该版本与配置快照，后续模板修改不改变已完成场次

### Requirement: Three initial meetings and fact variants
第一阶段 SHALL 提供《西游记·如何解救唐僧》《水浒传·生辰纲议事》《项目上线评审》三场会议，每场三组自洽事实变体；新增身份或练习分支不计为新增会议场景。

#### Scenario: Select an initial scenario
- **WHEN** 玩家从会议大厅选择任一首批主题和身份
- **THEN** 系统使用该主题的一组事实变体生成简报，且只显示该身份获授权的线索

### Requirement: Role cards control speech behavior
每个 AI 角色 SHALL 有可配置的目标、立场、性格、语言风格、称呼、句长、追问方式及禁用表达；生成发言 SHALL 结合已听对话执行约束，且事实权限和已发生事件优先于风格约束。

#### Scenario: Customized speaker style
- **WHEN** 玩家在个人副本中把一名角色改为简短、委婉并要求先澄清再质疑，然后进入会议
- **THEN** 该角色按新约束回应公开内容，其他角色沿用各自配置，任何角色均不补造未获知事实

### Requirement: Configurable character visuals and voice
第一阶段 SHALL 允许在个人副本中逐角色选择或上传图像、设置基础表情与动作映射、选择普通话音色和语速并预览；素材不支持动作时 SHALL 明确展示静态头像及基础口型的退化效果。

#### Scenario: Preview a character with missing layers
- **WHEN** 玩家选择只有静态图像的角色素材并预览发言
- **THEN** 预览显示该图像、音色及可用的基础口型，不表现不存在的手势图层

### Requirement: Scoped personal customization
第一阶段 SHALL 允许玩家复制模板并编辑角色性格、语言风格、发言约束、图像、基础动作和音色；会议事实、议程和互动规则由内容作者配置。第二阶段 SHALL 允许玩家在个人副本中调整议程、阵容、授权材料、动作映射和互动参数并复用该副本。

#### Scenario: Edit a template without changing the original
- **WHEN** 玩家复制默认模板并保存角色卡修改
- **THEN** 系统创建个人副本，默认模板和其他玩家的会议配置不变

#### Scenario: Customize a full meeting in phase two
- **WHEN** 玩家调整个人副本的议程、角色阵容与材料权限并通过校验
- **THEN** 新场次按该配置开始，原场次继续引用旧配置快照

### Requirement: Configuration validation and preview
系统 SHALL 在发布或使用配置前检查必填字段、冲突约束、私有线索权限、文本长度和素材引用；自由文本约束 SHALL 作为受限角色数据处理。预览 SHALL 仅使用操作者可见的事实。

#### Scenario: Conflicting or invalid configuration
- **WHEN** 玩家输入冲突的发言约束、超长文本或缺失素材引用并尝试保存
- **THEN** 系统标明无效字段或明确退化方案，未经处理的指令不进入角色生成

### Requirement: Customized material has evaluation provenance
系统 SHALL 记录谁编辑了隐藏线索或评价参考项；玩家亲自编辑过这些内容的场次 SHALL 标记为熟悉材料，不计为陌生场景下的独立表现。

#### Scenario: Player edits a private clue
- **WHEN** 玩家编辑私有线索后参加该个人定制会议
- **THEN** 会后记录显示熟悉材料标记，成长页不将该场次并入陌生主题首次表现
