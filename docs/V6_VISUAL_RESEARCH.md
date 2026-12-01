# V6 多频道视觉规范的研究记录

核对日期为 2026-12-01。维护者复核出处或改动规范时使用本页，生产批次无需加载。资源按是否改变制作决策选取，最近活动按 GitHub 文件与提交记录区分，页面抓取时间不代表发布时间。

| 研究材料 | 阅读位置与观察 | 在本仓库的取舍 |
| --- | --- | --- |
| [baoyu-cover-image，11 月 2 日修订](https://github.com/JimLiu/baoyu-skills/commit/5792c7dc8d09a28d6969e8970166c5eb090ce6ad) · [当时的封面 Skill](https://github.com/JimLiu/baoyu-skills/blob/5792c7dc8d09a28d6969e8970166c5eb090ce6ad/skills/baoyu-cover-image/SKILL.md) · [正文插图 Skill](https://github.com/JimLiu/baoyu-skills/blob/bf1ff076e25f8da4a339eb1c8cf03361fea5ea4c/skills/baoyu-article-illustrator/SKILL.md) | 11 月改动允许快速模式跳过首次设置；正文把信息结构、画法、色彩与各图参考分别决定 | 题材表区分“要讲什么”和“怎样呈现”，批量按页绑定参考和结果，合格页不重跑。沿用本项目直接制作和真实图优先，不设首次配置或风格菜单 |
| [VisActor 单元数据叙事](https://github.com/VisActor/skills/blob/447794abcc7a7947c04c63b71f6010ac48f92597/skills/unit-data-storytelling/SKILL.md) · [素材指导](https://github.com/VisActor/skills/blob/447794abcc7a7947c04c63b71f6010ac48f92597/skills/unit-data-storytelling/references/material-direction.md) · [12 月 1 日关系示例提交](https://github.com/VisActor/skills/commit/447794abcc7a7947c04c63b71f6010ac48f92597) | 审阅素材职责、比较时保持参照、先确定每个图形单元的真实含义，再决定表达 | 场景、对象识别、数量证据有各自的验收条件；同一工程可从环境进入构件，数据页保留分母和尺度。仅采用静态编辑方法 |
| [OpenAI ImageGen 的提示规则](https://github.com/openai/skills/blob/main/skills/.system/imagegen/references/prompting.md) · [示例](https://github.com/openai/skills/blob/main/skills/.system/imagegen/references/sample-prompts.md) · [Google 图像提示实例](https://ai.google.dev/gemini-api/docs/image-generation) | 比较实物摄影和原理图示例，前者用角度、材质和光线，后者依赖路径和精确文字；编辑时交代参考图用途与需保留的细节 | 缺页提示按任务给信息，列出逐字标签，单次修正具体问题。避免把相机词表塞进所有图解。Gemini 仍只做前置搜图 |
| [Higgsfield Thumbnail Skill](https://github.com/higgsfield-ai/skills/blob/main/skills/higgsfield-youtube-thumbnail/SKILL.md) · [YouTube 标题与缩略图测试](https://support.google.com/youtube/answer/16391400) | 读概念选择与实际内容承诺，再对照平台以观看时长评估标题／封面组合的说明 | 缩小成图与标题并读；财务新闻、城市、书籍和调查题材的识别物各异。默认一版，测试候选放包外，不引入厂商 CLI |
| [K-Dense scientific-schematics](https://github.com/K-Dense-AI/scientific-agent-skills/blob/main/skills/scientific-schematics/SKILL.md) | 审阅生成、复核及有限迭代的流程；其规则明确提醒自动评分会漏掉拓扑、计数和标签错误 | 医学与工程逐箭头查起终点和方向，按依据核对；反复失真就换可靠表述。不会因模型自评分高直接放行 |
| [MediaWiki Imageinfo](https://www.mediawiki.org/wiki/API:Imageinfo) · [AP 编辑规范](https://www.ap.org/the-definitive-source/behind-the-news/standards-around-generative-ai/) · [YouTube 合成内容披露](https://support.google.com/youtube/answer/14328491) | 核对原件、缩略 URL、尺寸与扩展元数据；对照新闻图片来源验证、拟真合成与上传披露的区别 | 原署名／授权与现场语义跟图交接。拟真重建在观众可见处说明，并把平台披露交给发布方；不在真实照片中生成或移除事件元素 |
| [Anthropic Skill Creator 的评估样例结构](https://github.com/anthropics/skills/blob/main/skills/skill-creator/references/schemas.md) | 真实任务输入对应可观察结果，可以用一条反例检测表面合规 | 以下用例用于升级后抽查；生产不新增逐篇评测文件或第二套评分系统 |

以上是独立编写的生产规则。外部代码、提示词模板、图片、字体及第三方工具均未打包或安装。各素材的使用许可在实际采集时逐件核实。

## 维护者可以复演的编辑用例

| 输入 | 应当看见的决策或结果 |
| --- | --- |
| 11 页城市篇，7 张可追溯且合格的城市原照，2 段用户视频，2 页缺图 | 7/11 达标；保留 9 页，只为 2 页生成。若其中一张是异城地标则撤销其计数，重新补搜。封面靠城市特征，价格只有讲到时才加 |
| 财报实绩与下季指引同页，后接工程师讲设备 | 数据页查财报、标清实际和预测；设备页从型号、内部关系或操作环境选画法。不能用公司标志解释业绩，也不能把预测画成已实现 |
| 传记早年无照片，后期有实拍肖像；邻页已有博物馆原件照片 | 保留原件照片。早年用当时环境或有标识的重建，不把晚年肖像换服装冒充早年档案；以一件有来历的作品也可做封面 |
| 健康稿讨论观察到的关联；原图构图清楚但因果箭头指反 | 仅修该页。即使箭头纠正也要核对证据是否支持因果；若只支持相关，改用并列观察。其余场景不附加医学数字 |
| 谜案有两种解释，交接的是另一场事故的高清现场照 | 不用这张图证明本案；换实际地点、调查材料或明确区分已知与未知的时间线。标题、缩略图不得提前认定嫌疑人或制造真实监控截图 |
| 已配音合集的某篇原包带 BOM、加粗 Slide 和旧读音回执，另一篇音频目录遗失 | 第一篇比对冻结成员并用官方导入器验证复用；第二篇保留进度并报阻断，即使普通结构校验通过也不得送去付费重配 |
