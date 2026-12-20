# 真实版本当前入口

- 本地和 GitHub Actions 回归见 [自动化测试与覆盖率](docs/stage-ci/ReadMe.md)。在仓库根目录用测试虚拟环境运行 `python scripts/ci_tests.py backend`、`python scripts/ci_tests.py frontend` 和 `npm run build --prefix frontend/web`。后端测试按用例创建临时 SQLite，历史交接中的 D 盘路径不适用于此入口。

- 本机开发从核对过的 `main` 新建独立分支。提交和推送前按第六节确认，由其他成员审查合并。未合并代码不部署到线上。
- 2026-12-18 本地核对基线为 `6ffc290`，已包含空间治理、Vue 前端迁移和弹窗深拷贝修复。文档中的发布状态按记录日期理解，核对当前分支时以 Git 历史、实际代码和测试为准。远程跟踪分支可能未合并。
- 先读 `docs/ReadMe.md`、`docs/后续功能待办.md`、`docs/stage21/实施与验收.md`、`docs/stage21/openapi.json` 和 `frontend/web/README.md`，再查对应阶段设计与 API。
- 既有交接入口包括 `docs/stage16/ReadMe.md`、`docs/stage15/实施进度与交接.md`、`docs/stage14/实施进度与交接.md`、`docs/stage13/实施进度与交接.md`、`docs/stage12/运行与验收.md`、`docs/stage7/实施进度与交接.md` 和 `docs/stage8/运行与验收.md`。历史机器、账号和验收结果仅供追溯。
- 控制端在 `backend`，采用 FastAPI 模块化单体。Worker 在 `worker` 独立运行。先更新架构、数据、API 和规范再编码。保留 8765 原型。
- 真实前端入口为 `frontend/web`，复用 `frontend/live` 和 `frontend/styles`。后端优先提供 `frontend/web/dist`，缺少构建入口时回退到 `frontend/live`。修改前端后重新构建并核对实际加载的页面。
- 软件工程 Word 文档（`.docx`、`.doc`）逐份审核，只纳入每份最终版。草稿、副本和导出件留在本地。开发过程的 Markdown、API 和运行索引照常维护。

# 一、开发环境

## Windows 本地开发（2026-12-18 核对）

- 本机仓库位于 `D:\group2`，文档目录为 `docs`。使用 PowerShell 7.6.9、Python 3.13.2（`D:\python.exe`）、Node.js 24.15.0（`D:\node.exe`）、npm 11.12.1（`D:\npm.cmd`）。换机器后重新核对，勿沿用个人环境记录。
- 运行目录为 `D:\model-training-demo\backend-runtime`。后端使用其中的 `.venv\Scripts\python.exe` 和 `backend/requirements.lock.txt`。本机 SQLite 文件为 `platform.sqlite3`，正式部署使用 PostgreSQL。日常测试无需 Docker Compose。
- 临时文件、安装缓存、测试证据和日志放在 D 盘独立目录。运行参数只在对应进程设置，保持系统 PATH、全局 Python 和其他项目环境不变。运行数据、密钥、依赖目录和构建产物不入库。
- 本机开发只连接回环服务，不访问历史服务器。服务器 SSH 由团队成员手动操作。默认不启动 Worker、GPU、训练任务或外部模型。其他机器的 CLI 配置与外发授权不适用于本机。

## 本机运行

以下命令从仓库根目录执行。首次启动使用已安装好依赖的独立环境。迁移前核对运行目录和目标数据库，已有数据先备份。只在本机空库首次创建管理员时加 `-EnableBrowserSetup`。

```powershell
.\backend\scripts\run_backend.ps1 -BackendAction migrate
.\backend\scripts\run_backend.ps1 -BackendAction serve -EnableBrowserSetup
```

浏览器打开 <http://127.0.0.1:8000/>，自行设置本地管理员。后续运行用 `.\backend\scripts\run_backend.ps1 -BackendAction serve`，前台运行用 Ctrl+C 停止。检查 `/healthz` 和 `/readyz` 确认服务及数据库就绪。

前端在 `frontend/web` 按 `package-lock.json` 安装依赖后执行 `npm.cmd run build`。前端测试在 `frontend` 执行 `node --test --test-isolation=none`，其中弹窗回归用例需要 `frontend/web/node_modules` 内的 Vue。

后端完整测试入口为 `.\backend\scripts\run_backend.ps1 -BackendAction test`。Windows 下单独核对 `backend/tests/test_stage20b1_deploy_hardening.py` 的 5 个 Bash 用例。传入 Bash 的路径用正斜杠，脚本和合成清单使用 LF 换行。已复现 CRLF 清单会使相同行数的比对失败。分开记录原生测试、适配检查与 Linux 专用跳过项，不改全局 Git 换行配置。

# 二、工作流程

全程中文对话。

1. **先查后动**：改代码前先找相关文档，不确定就调查清楚或直接问用户
2. **先说再做**：编码前描述方案等批准，需求不明先澄清
3. **用户决策**：尽可能对于任何不清楚的需求或者设计要求，都要询问用户，直到完全搞明白为止才允许继续，可以和用户多轮对话，一定要刨根问底，完全确认清楚之后才能动工
4. **拆大为小**：改动超 3 个文件的任务先分解
5. **参考先例**：实现功能优先去 GitHub 搜参考代码
6. **写完必跑**：代码完成后验证通过再交付，同时对照编码规范等完成前端、后端检查与测试。
7. **收尾检查**：完成后列出潜在问题；发现 bug 先写复现测试再修

## 确认机制

- **重大变更须确认**：文件结构增删、新功能、新页面UI、核心算法、新依赖、API 定义——先提方案问"您同意吗？"，批准后再动
- **局部优化可自主**：函数内部重构、命名优化等不影响外部调用的可以直接做，报告里说明即可

## 遇到问题必须停

命令报错、测试不过、发现逻辑漏洞——立即停止，报告：遇到了什么、原计划是什么、建议怎么办。

# 三、编码规范

如无必要，勿增实体（指不必要的复杂度和重复代码；可复用的公共组件应积极创建）。

遵循 KISS、YAGNI、DRY、SOLID。编码风格与代码库保持一致，优先复用已有函数。

前端界面必须遵循以下要求：

- 前端界面任何重要的设计、布局都要与用户讨论确认，如有必要可以新建临时目录用纯前端制作demo，可以多方案给用户对比，你多干一点活用户就能少让你返工几次
- 前端界面保持界面统一性，需要遵从用户的指令，不要任何炫彩、紫色等炫酷的颜色，我们做的系统不需要炸裂的视觉效果，尽可能方便使用。
- 前端设计时需要注意响应式布局等问题，不要在某些地方堆积过多文字，你需要自行检查前端界面在不同尺寸与环境下会不会出现文字被迫换行、模块挤压等等的前端严重问题。
- 前端要一个干净的界面，用户有独立自主使用系统的能力，不需要你写任何冗余的介绍、说明文字到系统上面，这点尤其要检查，不要把说明书写到系统上面，尤其注意这种多余的语句以及重复的话，只有极其必要的地方才加入大量的解释文字。
- 前端参照用户的要求，菜单与分类需要明确，不能过于冗余或过于简单。
- 用户实现的所有功能如果只是前端demo实现，必须在“待完成任务”文档中标明哪些部分哪些功能只有前端界面，并不完整，尽可能在设计的时候不要做这样的demo，除非用户强烈要求，比如想要参考前端界面时。
- 圆角不要过大，也不要过小，符合正常人类的编码习惯，参考apple官网、国内大厂类似系统的前端界面。
- 配色不要过于单一，也不要过于复杂。
- **后面用户经常提到的前端设计问题，你也要记录在这里！！！**
- 视觉方案需要先交付可浏览的多方案样例和真实页面截图供用户选择；不同方案应体现信息层级和业务布局的差异，避免仅更换配色、统一套用大圆角卡片。未经采纳，独立样例保留，不覆盖现有原型。
- 多方案审查必须同时设计主体组件：正文、标题、任务名称、表头、行高、按钮、选择框、表单、状态、图表与弹窗均需给出体系规则。参考真实云控制台和官方组件资料，记录项目方案值；每套内部统一，跨方案通过实际尺寸和页面截图核对差异。
- 用户偏好紧凑的云管控主体，不宜为了制造方案差异过度放大字号、行高和统计数字。主色应可快捷试选；状态避免默认套用彩色小圆点或胶囊。多区块页面按业务内容分区，标题、标签和筛选保持开放布局，相关内容共享局部面板，避免整页大边框和重复小卡片。
- 已采纳云管控型导航框架：完整原型使用深青绿主操作、8px 面板、6px 控件及 10px 弹窗圆角。侧栏隐藏可见长条滚动条但保留滚动；收窄后仅显示图标，彻底隐藏文字与二级列表，保留分组状态和滚动位置。列表状态使用圆形外圈与内部语义符号，默认仅显示图标，悬停或键盘聚焦查看中文状态。详情可保留状态文字。
- 主体采用中性色，主色集中用于主操作、导航选中、当前标签、焦点和少量关键曲线。正文、任务名、统计数字、分类标识与普通组件不统一染成主题色；成功、运行、等待、失败、停止使用独立语义色。复用规则见 `docs/stage4/云管控型前端模板提示词.md`。
- 参考用户提供的阿里云 PAI 界面：可进入详情的实体名称使用加粗蓝色，静态名称保持黑灰；独立项目、模型或资源可用白色内容区与浅灰底部区域的卡片。保留已确认菜单和状态交互，不引入参考图的橙色品牌、紫色装饰或冗余宣传文字。
- 所有位置取消解释小字，尤其禁止“大字加灰色小字”“名称下面再加小号说明”的模式。正文、表头、标签、菜单、表单与操作不低于 14px。配额合成说明、重复导语、卡片中的格式长描述写到文档；短任务类型、版本、训练方式可改为标签框。邮箱、模型等有效业务信息保留为独立表格列或明确字段。安全警示、必填限制和错误反馈用正常字号保留，不靠隐藏样式清理文案。

# 四、文档规范

所有文档放在`docs`文件夹下面，设计总体设计的部分放在该文件夹下。后续每一个步骤开发时，应该新建一个`docs/stage[x]`文件夹，并交付本阶段说明与部署说明markdown文档，文档均需保持索引放在docs/ReadMe.md。

对于需要交付的“软工”类文档，一个是需要满足当前系统真实的设计或者实现，另外要按照真实系统的文档制作，不要引用本地任何的中间文档，不要有任何“课程要求”、“软件分析”、“用户的输入要求”等等的口径。同时需要满足软件工程的规范。这类文档还有一些语言的要求：

- 禁止大量使用反驳式语句，比如“xxx不是xxx，而是xxx”，有话直接用正常的语气讲明白即可，不要靠这个显得很有逻辑，每次完成文档务必检查。
- 不要大量使用相同的markdown格式，比如连着好几个章节都是列表或者表格，满足规范的条件下不要那么像ai
- 段落间减少重复的结构，章节间不要每个章节都是同样的段落数量以及长度，仅可能有变化，最好不同章节分开思考、交给不同的agents去做
- 语言使用正常人的词汇，不要把两个不相关的字凑到一起组成新的词，这一点在每次软工类文档完成后必须仔细检查
- **后面用户经常提到的软工文档写作问题，你也要记录在这里！！！**
- 答辩 PPT 先完成逐页内容与要求覆盖设计，再按用户模板制作。平台调研逐一说明具体发现、借鉴和限制，问卷回到原始计数核算。成员与实际 AI 使用情况可留填写页；按用户要求预留 CodeArts 插图框，不编造人员、采访、硬件实测或训练结果。文字减少重复的否定式总结，检查图表坐标范围、中文标点和英文名称换行。
- PPT 必须有清晰的章节组织，按内容选用不同版式，避免连续大量页面套用“标题、导语、表格、底部总结”同一种结构。删除口号、重复结论及制作过程说明；操作提示与提交待办放到使用说明，正文保留具体研究发现、数据、业务规则及必要限制。统一模板的品牌元素，章节过渡与正文排版分别设计。
- 调研 PPT 适当加入团队资料中的真实平台截图和问卷统计图片，保留可辨认的关键字段。来源记录放在制作核对文档；PPT 正文与备注不写本地材料文件名、页码、图片编号、提取过程、统计纠错过程和“不能据此声称”等制作提醒。原始统计报告、问卷网页截图和重新绘制的统计图要准确区分；图片中的选项名称、人数必须与文字和图表逐项核对，不用演示截图冒充调研证据。
- 平台调研以 BML 业务流程为主展开，其他平台保留有依据的差异。答辩 PPT 设置任务书目标与平台需求、需求模型/规约与验收的对应位置，不只罗列功能；ModelArts 的任务书指定调研范围仍需覆盖。成员分工和实际 AI 使用情况留真实填写字段。
- 需求调研开篇详细说明调研方式，可复用原方法页；团队分工与时间规划放在内容后面。正文删除所有灰色辅助小字，页标题按调查的业务主题命名，BML 与其他平台的发现放在具体内容中，适当使用团队已有的华为真实界面图。问卷先说明样本与调查范围，精选关键数据并解释采用决定；所有页面使用直接陈述，避免反驳式语句。
- 对明确可以复用的现有 PPT 页面，优先整页复制，保留原文与原排版；未经要求，不重复改写和重排。
- 第二阶段为需求建模，主线是总体需求分解、用例/活动/状态模型与核心 SPEC、非功能需求。业务类图和关键用例时序图属于第三阶段需求分析，不能混入第二阶段主讲范围。需求建模 PPT 同样删除灰色辅助小字、重复章名、空泛导语和页底总结，保留可读的业务条件及验收目标。
- UML 模型图片使用黑白论文风格，白底黑线，不使用彩色填充、阴影或装饰。动作、判定、合并、守卫条件、责任泳道与结束节点按 UML 2.5.1 核对；节点、标签和连线保持足够间距。先编译并逐张视觉验收，再插入文档检查分页与最终字号。

> 以上只针对软工类文档，即课程要求提交的文档（不确定是不是可以检查课程要求或者问用户，这种文档一定仔细对待），其他的中间文档、设计、计划等等可以不用那么复杂。

所有文档引用的图片等资源使用相对路径。

# 五、项目其他要求

- 开工前必读：`docs/ReadMe.md`，里面包含项目介绍和已有文档索引，若没创建则新创建，尤其是根据课程要求补上项目介绍以及进度
- 新增前端/后端/功能设计需要写到文档里，需要通过文件夹分类文档，并添加到索引中
- 遇到问题多查文档库，解决后也往文档库里记录
- 任何接下来需要用户自己做的事情都要写好完整文档，包括编译、后端部署等，尽可能完成你可以完成的所有功能。
- 用户明确说"之后再做"的功能不要只留在对话里，必须记录到 `docs/后续功能待办.md`，不要写散在某个 stage 文档里。
- 所有代码新的设计都要服从高内聚低耦合的设计理念，严禁形成单个代码文件上千行，严格遵守项目结构，提高代码的可扩展性与简洁性、可维护性。
- 所有代码的必要位置请使用中文注释，不要太多，只在必要位置使用。
- 其他的编程要求也参考课程要求pdf
- 如果用户给出一个pdf或者文字类的图片时，请在同目录下转为同样名字的markdown文件并索引，pdf工具也请记录到开发环境中

# 六、高风险操作（须确认）

以下操作执行前必须告知用户并获得确认：

| 类别     | 示例                                  |
| -------- | ------------------------------------- |
| 文件系统 | 删除文件/目录、批量修改、覆盖系统文件 |
| 版本控制 | git commit / push / reset --hard      |
| 系统配置 | 环境变量、全局配置、权限变更          |
| 数据操作 | 删数据、改表结构、批量更新            |
| 网络请求 | 含敏感数据的请求、调用生产环境 API    |
| 包管理   | 全局安装/卸载、更新核心依赖           |

补充要求：

- 凡是安装开发环境、修改环境变量、修改系统路径前，必须先展示将要修改的具体内容，征得用户同意。
- 执行前必须做好备份，并明确告诉用户备份位置或回滚方式。
- 优先采用影响范围最小的方式，避免破坏用户已有命令与环境。

确认格式：

> ⚠️ 危险操作：[操作内容]，影响范围：[说明]，风险：[后果]。确认执行？



# Other Requirement

若与上面有冲突，以上面为主。

Behavioral guidelines to reduce common LLM coding mistakes. Merge with project-specific instructions as needed.

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:

- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:

- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:

- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:

- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:

```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

---

**These guidelines are working if:** fewer unnecessary changes in diffs, fewer rewrites due to overcomplication, and clarifying questions come before implementation rather than after mistakes.
