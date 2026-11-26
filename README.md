# 节点加入证明与隔离解除庭

# 项目生成提示词：节点加入证明与隔离解除庭

面向集群节点管理员与受限工作负载负责人实现独立可运行的云原生控制面素材源项目。新节点申请加入集群，云实例身份、启动测量、维护窗口和隔离复核必须共同决定其是否可承载敏感工作负载；迟到证明不可覆盖新启动代际。边界：合成节点证明与本地签名摘要，无真实 TPM、云账号或 Kubernetes 调用。

技术栈：Python 3.11+ 标准库、SQLite、unittest；`python -m nodeproof` 单命令启动。所有写操作采用 SQLite IMMEDIATE 事务，业务请求按对象 UID、代际与内容摘要幂等；冲突、乱序、部分失败与迟到回执保留原始证据。



## 业务入口与持久状态

| 子系统 | 对象与决定 | 持久实体 |

| --- | --- | --- |

| 实例归属庭 | 云实例与节点 UID及其关联业务凭据：裁定实例是否仍属允许的集群和租户 | instances, owner_grants, instance_revisions |

| 启动证明庭 | 启动测量与证明挑战及其关联业务凭据：裁定该启动代际是否符合受限池测量基线 | challenges, measurements, attestations |

| 隔离复归庭 | 节点隔离和人工复核及其关联业务凭据：裁定节点何时可重新接收敏感工作负载 | quarantine_cases, review_votes, placement_grants |



## 离线运行

在项目根目录执行以下命令。所有输入均为合成样例，SQLite 数据库由命令首次运行时初始化。

`python -m nodeproof instance --db state.sqlite --fixture fixtures/instance_normal.json`

`python -m nodeproof instance --db state.sqlite --fixture fixtures/instance_failure.json`

`python -m nodeproof attest --db state.sqlite --fixture fixtures/attest_normal.json`

`python -m nodeproof attest --db state.sqlite --fixture fixtures/attest_failure.json`

`python -m nodeproof quarantine --db state.sqlite --fixture fixtures/quarantine_normal.json`

`python -m nodeproof quarantine --db state.sqlite --fixture fixtures/quarantine_failure.json`

`python -m nodeproof demo --db demo.sqlite`

`python -m nodeproof replay --db demo.sqlite`

`python -m unittest discover -s tests -v`



正常与失败 fixture 可按上述顺序在同一数据库中执行。demo 按完整业务依赖顺序加载 `fixtures/path.json`；建议对 demo 使用空数据库路径。

每条命令必须有唯一 `event_id`。同一编号及内容重试返回原结果；同一编号不同内容返回 `event_identity_conflict`。事件输入、结果与业务表在一个 `BEGIN IMMEDIATE` 事务中写入。

replay 从原始事件重建独立内存数据库，比较每条决定和所有业务表；它校验的是本地确定性，不代表已接入真实 Kubernetes、云平台或硬件。



## 运行边界

合成节点证明与本地签名摘要，无真实 TPM、云账号或 Kubernetes 调用。
