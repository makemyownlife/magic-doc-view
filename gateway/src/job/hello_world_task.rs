use tokio_cron_scheduler::{Job, JobScheduler};

/// 启动 Hello World 定时任务
/// cron: cron 表达式，默认 "0 */30 * * * *" （每 30 分钟）
pub fn start_hello_world_job(cron: Option<&str>) {
    let cron_expr = cron.unwrap_or("0 */30 * * * *").to_string();

    log::info!("Hello World 定时任务已安排 (cron: {})", cron_expr);

    tokio::spawn(async move {
        if let Err(e) = run_task(&cron_expr).await {
            log::error!("Hello World 定时任务启动失败: {}", e);
        }
    });
}

async fn run_task(cron: &str) -> anyhow::Result<()> {
    let sched = JobScheduler::new().await?;

    let job = Job::new_async(cron, |_uuid, _lock| {
        Box::pin(async move {
            log::info!("[hello_world_task] hello, courage");
        })
    })?;

    sched.add(job).await?;
    sched.start().await?;

    log::info!("Hello World 定时任务已启动 (cron: {})", cron);

    loop {
        tokio::time::sleep(tokio::time::Duration::from_secs(60)).await;
    }
}
