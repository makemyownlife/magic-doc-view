# Worker 架构决策

## 结论

当前 Worker 使用“有界消费线程 + 任务级独立 LibreOffice 进程”，暂不引入
`unoserver` 常驻进程池，也不直接照搬 kkFileView 的 JODConverter 模式。

```text
WorkerApplication
├── RedisComponent
├── TranscodeConsumer × N
├── TranscodeTaskService
│   └── ConverterFactory
│       ├── PdfPassthroughConverter
│       └── LibreOfficeConverter
└── OfficeComponent
    └── LibreOfficeComponent（当前实现）
```

业务层只依赖 `OfficeComponent` 接口。后续可以增加 UNO 常驻池或远程转换服务，
而不修改任务消费者和任务编排。

## 为什么不直接照搬 magic-translate

参考项目中有值得复用的结构：应用生命周期、核心组件、消费者、工厂和业务实现
分层。但其文档消费者仍使用 `BLPOP + 进程内 Queue`，存在消息先出 Redis、再在
本地排队的问题；停止逻辑也可能被永久阻塞的 `Queue.get()` 拖住。

本项目采用每个工作线程“空闲后再 BLPOP”的模型，不设置第二层无界任务缓存：

```text
错误模型：Redis -> dispatcher -> 本地 Queue -> worker
当前模型：Redis -> 空闲 worker
```

## 为什么暂不采用 unoserver

对 `unoserver 3.7` 的实现和发布说明进行核对后，确认它适合提供一个 UNO RPC
服务，但不是完整的 JODConverter `OfficeManager` 替代品：

- LibreOffice 崩溃后，unoserver 不负责重启，需要 Supervisor 等外部进程管理器；
- 多实例没有内置负载均衡，每个实例要独立管理 XML-RPC 和 UNO 两组端口；
- RPC 端口没有认证，不应暴露到非可信网络；
- 服务端必须使用能加载 PyUNO 的 LibreOffice Python 环境；
- 转换超时后仍需定义实例销毁、任务失败和实例重建语义；
- 增加常驻状态后，还需要健康检查、任务数回收和内存阈值回收。

当前并发量没有证据表明 soffice 冷启动已经成为瓶颈。此时引入常驻 UNO 会先
增加运维和故障恢复成本，而收益尚未被压测证明。

## 当前 LibreOffice 策略

`LibreOfficeComponent` 的 `pool_size` 是并发槽位，不是常驻实例数：

```text
Office slot 1 -> 任务到达时启动 soffice -> 转换 -> 退出
Office slot 2 -> 任务到达时启动 soffice -> 转换 -> 退出
```

每个任务具备：

- 独立 `UserInstallation=file:///...` profile；
- 独立 `HOME` 和 `TMPDIR`；
- 独立进程组；
- 转换超时和 SIGTERM/SIGKILL 两阶段终止；
- stdout/stderr 尾部诊断信息；
- PDF 魔数校验；
- 临时文件到最终文件的原子替换。

这个模型的主要代价是每个任务都有 LibreOffice 冷启动。优点是文档间状态不复用，
某个任务发生崩溃、泄漏或卡死后不会污染下一任务。

## 什么时候升级常驻进程池

只有压测同时满足以下条件，才实现新的 `OfficeComponent` 后端：

1. soffice 启动时间占 Office 任务 P95 耗时的显著比例；
2. CPU 和内存仍允许保留多个常驻实例；
3. 单机吞吐确实受冷启动限制，而不是受大文件下载或实际排版耗时限制；
4. 已有稳定的任务确认和超时恢复机制。

升级后建议采用固定槽位模型，而非所有线程共享一个 UNO 实例：

```text
UnoOfficeComponent
├── slot-0: 独立端口 + 独立 profile + 串行任务
└── slot-1: 独立端口 + 独立 profile + 串行任务
```

每个槽位需要实现：启动就绪探测、最大任务数回收、最大存活时间、RSS 阈值、转换
超时后强制销毁和自动重建。可以使用 unoserver 作为 UNO 通信层，但槽位调度和进程
恢复仍由本项目管理。

## 比 LibreOffice 池更优先的工作

当前系统最重要的可靠性缺口仍是 Redis List：`BLPOP` 后 Worker 如果被强杀，消息
已经从队列删除。应优先把 Gateway 和 Worker 一起迁移到 Redis Streams consumer
group，使用 `XACK` 和 `XAUTOCLAIM` 恢复未确认任务。

推荐顺序：

1. Redis Streams 和任务幂等；
2. Worker 下载重定向逐跳 SSRF 校验；
3. LibreOffice 容器资源与网络隔离；
4. 真实 DOCX/XLSX/PPTX 基准测试；
5. 根据指标决定是否实现常驻 UNO 池。
