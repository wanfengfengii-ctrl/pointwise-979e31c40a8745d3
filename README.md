# 榆桥触读展图工作台

制图员整理展陈草图，校样员核对行走路线和接法，制作人员复领已经签出的触读试样。一个工作日从导入展图开始，依次查线、暂并接点、编辑与核校、打开撤并校样、选案确认、出样，最后按号领取打印页。

## 运行

需要 Python 3.11，使用标准库和 SQLite。在项目根目录执行。

```sh
python3 -B -m web.server --db workbench.sqlite3 --port 8000
python3 -B check_project.py
python3 -B -m web.server --demo
```

第一条命令在 `127.0.0.1:8000` 打开工作台并保留本地数据库。完整回归入口为 `check_project.py`。演示使用独立临时数据库，实际计算接法、签发试样并打印结果。可用 `--no-seed` 启动空工作台。常规启动首次导入 `samples/gallery.json`，以后继续使用现存演示展图，包括用户已做的修改和历史。`samples/broken-route.json` 可导入为另一张图，用于看逆向行走和真正的断点。

## 导入、编辑与查线

首页可导入 JSON。`title` 为标题，`nodes` 项为 `id,name`，`leads` 项为 `id,name,start,end`，可选 `routes` 项为 `id,name,start,leads`。其中路线的 `leads` 是按行走顺序列出的引线号数组。空图可保存。引线的两个端点必须存在。路线中无法使用的引线引用会在查线时定位。显示名可以重复。引线可双向行走，平行引线各用自己的编号，线端 `0` 和 `1` 分别是清单中的 `start` 和 `end`。

现图页有编辑与暂并表单。编辑命令示例如下，每次提交一条。

```json
{"op":"title","title":"新入口"}
```

```json
{"op":"add_lead","id":"p","name":"引线 p","start":"J","end":"X"}
```

```json
{"op":"put_route","id":"p-q","name":"新引线校核","start":"X","leads":["p","q"]}
```

其他命令为 `add_node`（`id,name`）、`rename_node`（`id,name`）、`remove_node`（`id`）、`remove_lead`（`id`）、`move_end`（`id,side,node`）与 `remove_route`（`id`）。编号重用时新引线具有独立的生存期。暂并期间保留两个原点编号，暂并接点保持存在。整图重新导入须待当前暂并结清。

在路线核校页选择具名路线和所核接处，系统列出该路线在该处引用的线端，再选择两端、同接或分接，并填写出处。例如将 A、B 暂并到 J 后，用 `add_lead` 分别新增 `p` 从 J 到 X、`q` 从 J 到 Y，再建立上例路线，便可在 J 核定 `p[0]` 和 `q[0]` 分接。网页将给出 A、B 和 B、A 两套候选。

## 校样和试样

撤并页每项是一套完整接法。选定后可只确认，也可在一次办理中确认并出样。已存在的原线端按原归属恢复，独立编辑保留，已删除的线不会重新出现。核校比较的是接点编号。候选按线号、端位和原点号排列。没有待归位线端时，若事实相容，页面仍有一项明确的恢复选项。相互矛盾时显示相关事实的出处。

确认根据提交时的正式状态核对原选。仅改标题等无关编辑时，原选可用。原选失效时，页面保留其原样并列出可重选项。成功确认后也可单独为该固定版出样。试样打印页显示签出时的标题、点线、接法、编号及出处。后续改图和重开服务后，原号仍返回原件。

## HTTP 接口

所有写请求使用 UTF-8 的 `application/x-www-form-urlencoded`。表单中的编号可直接从页面取得。

| 入口 | 字段和结果 |
| --- | --- |
| `GET /`、`GET /drawing` | 首页或 `drawing` 指定的展图，可加 `revision` 查看固定版。 |
| `POST /import` | `drawing,document`。导入已有展图另交 `base`。成功显示固定导入版。 |
| `POST /edit` | `drawing,base,command`。`command` 是上文的 JSON 编辑命令。 |
| `POST /merge` | `drawing,base,left,right,junction,name`。保存暂并版及逐端原归属。 |
| `GET /inspect` | `drawing`，可加 `revision`，`route,at` 用于打开相应线端表单。 |
| `POST /observe` | `drawing,revision,route,at,left,right,relation,source`。`left/right` 为 JSON `[引线号,端位]`，关系为 `same` 或 `different`。 |
| `GET /proof` | `drawing,change`。显示这次在办暂并的候选或冲突。 |
| `POST /confirm` | 原校样表单的 `drawing,change,proof,choice,mode`。`mode` 为 `confirm` 或 `issue`，`choice` 采用表单给出的完整值。 |
| `POST /issue` | `drawing,revision,confirmation,source`。返回打印页及试样号。 |
| `GET /sample` | `number` 指定试样号，返回固定打印页。 |

成功读取为 200，新建结果为 201。未知图、版或试样为 404，失效基础版、已结暂并或失效原选为 409，缺字段、无效引用、资格不符或非法接法为 422。冲突校样可正常打开，页面会给出依据。历史图与试样可独立读取。

## 扶边夹持联测

在普通试样页选定一个线端和一条在固定图版上走得通的具名路线，开放一次联测。夹台报实夹、实解，校样桌报实际起步、完成，两台各用独立数据库和本台实记号，没有共同台钟，馆台只凭请求互通。仅当能证明同一次实夹覆盖本趟实走的起步、完成及全程时才可签页；起步前重夹并保持到核定可签，走线中实解后同位重夹仍算中断。夹台可暂缓解夹，解夹待办只在实解后改报已解夹。

| 方法和地址 | 字段和结果 |
| --- | --- |
| `GET /hold-proof/open`、`POST /hold-proof/open` | GET 为开放表单；POST 交 `sample,lead,side,route`，成功返回联测页（201）。 |
| `GET /hold-proof` | `attempt`。显示原样、冻结图版、夹台与校样桌实况、现场办理表单和签发资格。 |
| `POST /hold-proof/station` | `attempt,station,action,subject,operation`，经馆台向对应台端办理实夹/实解或起步/完成。 |
| `POST /hold-proof/cancel` | `attempt`。取消未签联测，同一原样另开使用新联测号。 |
| `POST /hold-proof/issue` | `attempt`。可签则出联测签页（201）；欠证、中断、取消、串用或每件原样超签返回 409 并回显现况且不出件。同号重签复领原件。 |
| `GET /hold-proof/status.json` | `attempt`。同口径 JSON，含 `clamp`、`walk`、`status`（`waiting/interrupted/eligible/cancelled/issued`）和 `number`。 |
| `GET /hold-proof/receipt`、`GET /hold-proof/receipt.json` | `number`。凭签页号取打印页或同件 JSON，含冻结图版、线端、路线、实夹与实走任次及整程依据。 |

台端原始入口 `POST /record`（字段 `operation,action,subject`）与 `POST /release-pending`（夹台暂缓解夹）仍可在练习台直接使用；原始操作同号同参可复查原实记，同号异参返回 409。台端不可达时馆台把相关实况标为未核实，相关办理返回 503。每件普通原样至多签一张联测签页，原有普通试样签发与领取不受影响。
