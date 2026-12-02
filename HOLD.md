# 扶边夹持与走线联测

制作人员从已经签出的普通试样选择一个线端，校样员用同一试样上的具名路线走线。路线按原试样固定图版判断是否走通。线端沿用原工作台的引线编号及端位，确认后以原试样为准。一次尝试只涉及这一个线端和这一条路线。

## 办理入口

馆台的新增写入沿用 README 的 UTF-8 表单。提交值从原样页或联测页取得。

| 方法和地址 | 参数和用途 |
| --- | --- |
| `POST /hold-proof/open` | `sample,lead,side,route`。凭普通试样号开放联测，在结果页取得联测号与两台办理入口。 |
| `GET /hold-proof?attempt=` | 查询联测页，显示原样、线路对象、夹台实况、校样桌实况及签发资格。 |
| `POST /hold-proof/cancel` | `attempt`。取消这次尚未签出的尝试，按同一原样另开时使用新联测号。 |
| `POST /hold-proof/issue` | `attempt`。签页或复领。拒签时回显此联测的现况和原因。 |
| `GET /hold-proof/status.json?attempt=` | 按联测号取得同口径查验结果。 |
| `GET /hold-proof/receipt?number=` 与 `GET /hold-proof/receipt.json?number=` | 凭签页号取得打印页或同一签件的 JSON。 |

查验 JSON 包含 `attempt`、`sample`、`lead`、`side`、`route`、`clamp`、`walk`、`status` 和 `number`。`clamp` 和 `walk` 分别说明各台已确认的实际状态，未核实的事实须明确标记。`status` 用 `waiting`、`interrupted`、`eligible`、`cancelled`、`issued` 区分待核、已证中断、可签、已取消、已签。`number` 为实际签页号，未签时为 `null`。签件 JSON 包含 `number`、`attempt`、`sample`、`drawing`、`revision`、`lead`、`side`、`route`、`clamp`、`walk`、`evidence`。其中 `clamp` 和 `walk` 能指明实际夹持与走线任次，`evidence` 可查整程依据。台端动作的具体表单从联测页进入后取得。

两台各用自己的库。其他台和馆台通过请求了解实况，各台的本地顺序只在本台有意义。演练以台端实际受理并持久记录的动作代替实物动作，点击表单和收到回件的时间均不能代替动作实际发生的时点。实解后同位复夹产生另一次夹持。欠证与已证中断在馆台分别显示，均不能作为签页依据。

## 样件与现场演练

用演示厅图 `gallery`，先把 A、B 暂并为 J，打开撤并校样，选唯一一套恢复接法并确认出样。用同一恢复版和原核准号再签一张普通试样。在新库中两张试样分别为 #1 和 #2，各自按原号可领，内容相同。扶边路线 `r-c` 从 X 逆行 `r` 到 A，再沿 `c` 到 Z。取线端 `c[0]`。`field_exercise.originals` 可通过原有网页请求准备这对原样。

- 在同一未起步的尝试中实解后重新夹紧 `c[0]`，实际走完 `r-c`，并一直保持新实夹到核定。应可签出，签件记新实夹和这趟走线。重签复领原签页号。重开馆台后，打印和 JSON 都可核对原出处。
- 另用未签的原样安排起步后的解夹。若实际上已经解夹，再夹回 `c[0]` 也不能补足已经中断的走线，签发返回 409。若解夹仍待办，则现场须继续由原实夹承托，可以按实际全程核定，核定后可以办实解。
- 留住馆台尚未收到、也不能另行查实的走线依据，馆台显示待核且签发返回 409。取消尝试并另开后，迟交旧件或使用另一张普通试样的同线路实据均不能让新尝试成为可签。新尝试取得自己的整程依据后可以办理。对照普通试样仍可以按原号领取。

## 练习台和运行

练习台可分别启动。以下命令分别运行在三个终端，两个台端各有自己的数据库。

```sh
python3.11 -B field_stations.py clamp --db hold-clamp.sqlite3 --port 8101
python3.11 -B field_stations.py walk --db hold-walk.sqlite3 --port 8102
HOLD_CLAMP_URL=http://127.0.0.1:8101 HOLD_WALK_URL=http://127.0.0.1:8102 python3.11 -B field_exercise.py start 127.0.0.1 8000
```

练习台已有 `/` 原始动作表单和 `/state` 本台实况。`POST /record` 使用 `operation,action,subject`，夹台动作是 `grip` 和 `release`，校样桌动作是 `start` 和 `finish`。`subject` 是演练用的现场标签，例如 `1:c[0]` 或 `1:r-c`。实况中的 `seq` 为本台实记号，`cycle` 为本次实夹或实走的开端实记号。原始操作同号同参可复查原实记，同号异参返回 409。这些是夹具入口，联测时应通过交付后的现场办理页进行业务操作。

`ReplyGate` 可以暂停选定的原始动作请求或暂停已办动作的回件。释放后可投递或模拟失答。`python3.11 -B field_exercise.py demo` 办理原出样并通过台端网页演练起步前换夹和走线中换夹。`python3.11 -B field_exercise.py verify` 运行原完整回归，并核对练习台的时序对照、回件失答及重开复查。两条命令使用各自的演练库，断言失败返回非零。

运行清单 `.pointwise-runtime.json` 为版本 1 的 Web 清单。`setup` 是参数数组列表，`start`、`verify`、`demo` 是参数数组。启动经 `${POINTWISE_HOST}` 和 `${POINTWISE_PORT}` 传入监听地址与端口，仅监听 `127.0.0.1`，`readiness_path` 为工作台首页。若未指定台端地址，启动入口会同时打开练习台。交付后的核验应覆盖实际联测办理和原回归，演示应展示真实签页及其依据。原工作台入口仍可使用。
