// 初始化日志系统（使用 log4rs）
// 使用固定窗口滚筒，文件名带日期前缀

use log4rs::{
    append::{
        console::{ConsoleAppender, Target},
        rolling_file::{
            policy::compound::{
                roll::fixed_window::FixedWindowRoller,
                trigger::size::SizeTrigger,
                CompoundPolicy,
            },
            RollingFileAppender,
        },
    },
    config::{Appender, Config, Root},
    encode::pattern::PatternEncoder,
};

/// 初始化日志系统
///
/// 支持的功能：
/// - 控制台输出
/// - 文件输出（按大小自动轮转，保留 30 个文件）
pub fn setup_logging() -> anyhow::Result<()> {
    // 确保 logs 目录存在
    std::fs::create_dir_all("logs")?;

    // 控制台输出
    let stdout = ConsoleAppender::builder()
        .target(Target::Stdout)
        .encoder(Box::new(PatternEncoder::new(
            "{d(%Y-%m-%d %H:%M:%S%.3f)}[{h({l})}] {m}{n}",
        )))
        .build();

    // 文件轮转策略：按大小轮转（每个文件 200MB）
    let trigger = SizeTrigger::new(200 * 1024 * 1024); // 200MB
    // 使用固定窗口滚筒，保留 30 个日志文件
    let roller = FixedWindowRoller::builder()
        .build("logs/doc-view-gateway.{}.log", 30)?;

    let policy = CompoundPolicy::new(Box::new(trigger), Box::new(roller));

    // 文件输出（带轮转）
    let logfile = RollingFileAppender::builder()
        .encoder(Box::new(PatternEncoder::new(
            "{d(%Y-%m-%d %H:%M:%S%.3f)}[{l}] {m}{n}",
        )))
        .build("logs/doc-view-gateway.log", Box::new(policy))?;

    // 构建配置
    let config = Config::builder()
        .appender(Appender::builder().build("stdout", Box::new(stdout)))
        .appender(Appender::builder().build("logfile", Box::new(logfile)))
        .build(Root::builder().appender("stdout").appender("logfile").build(log::LevelFilter::Info))?;

    // 初始化 log4rs
    log4rs::init_config(config)?;

    log::info!("日志系统初始化成功（使用 log4rs）");
    log::info!("日志文件: logs/doc-view-gateway.log");
    log::info!("日志轮转: 按大小分割（200MB/文件），保留 30 个文件");

    Ok(())
}
