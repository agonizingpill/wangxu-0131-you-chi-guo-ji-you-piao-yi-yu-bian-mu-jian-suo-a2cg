# 邮齿 · 国际邮票异语编目检索

虚构的野堤邮品交换会有三名编目员，以及轮班接待台。接待员先收藏家的外语标签、实测横纵齿孔，再翻不同国别的纸目录。三位编目员曾把同面值异版、德语重音拼写和转置的齿孔测量混为一条。服务接收发行台账、核对词条和纸质目录页。交换会的核签员把最终编号及其来源交给摊位。

查询围绕跨语邮票发行及齿孔变体，交付携实测齿孔方向和目录修订链的同版邮品判定。单轴颠倒、歧义译名和已作废目录页触发待查，原回执可复核。

## 启动和复盘

需要 Python 3.11.2。以下命令在仓库根目录运行。

```sh
python3 -m app seed
python3 -m app demo
python3 -m app call compare-perforations --role viewer --body '{"country":"SC","h":14.25,"v":13.5}'
python3 -m unittest
docker compose up -d --build --wait
curl http://127.0.0.1:19810/health
```

服务 HTTP 的 `POST /session` 接受 `role` 和 `password` 并发放短期令牌。以 `Authorization: Bearer` 提交到 `POST /commands/<命令>`。`GET /commands` 列出当前权限范围。演示账号为 `admin`、`operator`、`viewer`，默认密码分别为 `admin-demo`、`operator-demo`、`viewer-demo`。

## 业务命令

| 模块 | 命令 | 用途 |
|---|---|---|
| 发行齿孔台账 | `compare-perforations` | 按发行地及版印核查横纵齿孔，保留两轴残差。 |
| 邮商异语题签 | `find-collector-name` | 重音折叠后按语种优先和覆盖率查题签，屏蔽撤回的发行。 |
| 异语同版桥接 | `inspect-language-bridge` | 仅接受同发行且双方词条修订仍一致的异语桥接。 |
| 印本目录编次 | `catalog-number` | 用可引用版次和异语桥接形成在线目录回报，撤页实时生效。 |
| 邮摊同版核签 | `check-inspection-receipt` | 用实测齿孔复验在线目录，拒绝引用已替换的印本页。 |
| 异语对读卡 | `open-reading-card` | 报卡号和起止题签号开卡，固化发卡时的选路结果，同卡号重试不重复发卡。 |
| 异语对读卡 | `check-in-reading-card` | 读者读完一站凭卡号报到，只能沿当前路线逐站前进。 |
| 异语对读卡 | `reroute-reading-card` | 撤票或题签改动让前方失效后，从当前站续读选路，已报到的站不再去。 |
| 异语对读卡 | `get-reading-card` | 凭卡号查发卡时原路线、当前路线、逐段同版/泛指定性和已报到各站。 |

在线算法采用语种优先词元覆盖、按轴齿孔邻域和版次 disambiguation。有效记录、修订证据和操作回执经 SQLite WAL 持久化；命令执行和审计提交在同一事务。接口可用相应 `get-*`、`browse-*` 和 `revisions-*` 命令复核旧值与修订来源。

对读卡把每张题签当作一站、把仍有效的同版（`same`）或泛指（`broad`）桥接当作无向边，两个方向都认。任一端题签撤票、撤发行或词条修订前移都会让整条边过期，与该题签登记在记录的左侧还是右侧无关。选路先压泛指段数、再压总段数（翻题签次数），并保证不绕回旧站；同成本时按桥接编码给出确定结果。发卡即把原路线快照入库，晚到的撤票或题签改动只影响后续续读，发卡时的原路线和已报到各站始终可查；续读从当前站重选，已报到的站作为禁走站，有路给一条到终点的路线，无路则置 `blocked` 报走不通。在 68 份桥接记录上连续开五张法文到中文的卡，报号到查到整条路线的中位耗时在毫秒级（上限 35 毫秒）。

`fixtures/day.json` 包含虚构业务样例、操作和预期响应。第二次运行 `seed` 保留在线修订。`demo` 使用独立临时数据库并逐步输出 JSON。

容器包含 API、HTTP 网关、后台检查、SQLite 一致性备份与审计处理。默认数据库为 `data/service.sqlite3`。本地操作与容器的配置方法见 [运行手册](docs/operating.md)。项目采用 [MIT License](LICENSE)。
