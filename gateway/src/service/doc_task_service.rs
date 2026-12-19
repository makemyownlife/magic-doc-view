//! 文档转码任务业务逻辑：创建（校验→复用查找→入库→入队）与查询（DB+Redis 惰性同步）
//!
//! 同一 file_url 的转码结果按 URL 的 SHA-256 复用：产物文件名、复用键都是这个 hash，
//! 调用方传 force=true 可跳过复用强制重转（文件原地更新后的刷新手段）。

use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::path::PathBuf;
use std::sync::Arc;

use crate::core::config_component::Doc;
use crate::core::redis_component::RedisClient;
use crate::domain::doc_task_dto::{
    CreateTaskReqDto, CreateTaskRespDto, TaskStatusRespDto,
};
use crate::domain::result_enum::{
    CommonResult, ErrorCode, ErrorCodeConstants, doc_view_error_code_constants as doc_err,
};
use crate::repository::doc_task::{self, DocTaskRepository};
use crate::service::preview_sign_service;
use crate::service::url_validator::{self, UrlError};

/// 服务层错误：(错误码, 错误消息)，由 controller 转成 CommonResult
pub type SvcError = (i32, String);

type SvcResult<T> = Result<T, SvcError>;

/// worker 状态回写 JSON（契约见 worker/component/status_component.py）
#[derive(Debug, Deserialize)]
struct WorkerStatus {
    status: String,
    #[serde(default)]
    preview_path: String,
    #[serde(default)]
    error_msg: String,
}

pub struct DocTaskService {
    repo: DocTaskRepository,
    redis: Arc<RedisClient>,
    doc: Arc<Doc>,
}

impl DocTaskService {
    pub fn new(repo: DocTaskRepository, redis: Arc<RedisClient>, doc: Arc<Doc>) -> Self {
        Self { repo, redis, doc }
    }

    /// 创建转码任务：URL 校验 → 复用查找（force 可跳过）→ 入库(pending) → 入队
    ///
    /// 同一 file_url 已有可用任务（转码完成或在途）时直接复用：返回原任务的
    /// task_id，已完成则附带签发的 preview_url，不再重复下载转码。文件被原地
    /// 更新后，调用方传 force=true 强制重转并覆盖旧产物。
    /// 入队失败时把 DB 记录置为 failed（error_msg=入队失败）并返回 500。
    pub async fn create_task(&self, req: CreateTaskReqDto) -> SvcResult<CreateTaskRespDto> {
        // 1. URL 校验（含 SSRF 防护与扩展名白名单）：保持在复用查找之前，
        //    收紧 allow_exts / SSRF 黑名单对命中缓存的请求同样生效
        let checked = url_validator::validate_with_dns(&req.file_url, &self.doc.allow_exts)
            .await
            .map_err(to_svc_error)?;
        let source_url = req.file_url.trim().to_string();
        let sha = url_sha256(&source_url);

        // 2. 复用查找：同 URL 已有可用任务则直接返回（不新建行）
        if !req.force {
            if let Some(hit) = self.find_reusable(&sha).await.map_err(|e| {
                (ErrorCodeConstants::INTERNAL_SERVER_ERROR.code, format!("复用查找失败: {e}"))
            })? {
                log::info!(
                    "复用转码结果: task_id={} url_sha256={} status={}",
                    hit.task_id,
                    sha,
                    hit.status
                );
                let data = self.to_status_data(&hit)?;
                return Ok(CreateTaskRespDto {
                    task_id: data.task_id,
                    status: data.status,
                    preview_url: data.preview_url,
                });
            }
        }

        // 3. 生成 task_id 并入库
        let task_id = uuid::Uuid::new_v4().simple().to_string();
        let now = crate::core::time_util::now_cn();
        let file_name = req.file_name.unwrap_or(checked.file_name);
        self.repo
            .insert(&task_id, &sha, &source_url, &file_name, &checked.file_ext, &now)
            .await
            .map_err(|e| (ErrorCodeConstants::INTERNAL_SERVER_ERROR.code, format!("任务入库失败: {e}")))?;

        // 4. 直通（PDF/OFD/XLSX）：不入转码队列，创建即 success（无产物，files 接口按
        //    pdf_passthrough 模式反代/302 回源；OFD 由前端 cnofd、xlsx 由前端
        //    Luckysheet+LuckyExcel 渲染原文件，均参考 kkFileView）。see config.doc.pdf_passthrough
        if self.doc.pdf_passthrough != "off" && is_passthrough_ext(&checked.file_ext) {
            if let Err(e) = self
                .repo
                .update_status(&task_id, doc_task::status::SUCCESS, "", "", &now)
                .await
            {
                let msg = format!("直通任务（{ext}）状态回写失败", ext = checked.file_ext);
                log::error!("task_id={task_id} {msg}");
                return Err((ErrorCodeConstants::INTERNAL_SERVER_ERROR.code, msg));
            }
            log::info!("直通任务创建即成功: ext={} task_id={} url_sha256={}", checked.file_ext, task_id, sha);
            let preview_url =
                Some(self.preview_url_with_hint(&task_id, &checked.file_ext, true));
            return Ok(CreateTaskRespDto {
                task_id,
                status: doc_task::status::SUCCESS.to_string(),
                preview_url,
            });
        }

        // 5. 入队（payload 契约：改动需同步 worker/domain/task.py）
        let payload = serde_json::json!({
            "task_id": task_id,
            "source_url": source_url,
            "file_name": file_name,
            "file_ext": checked.file_ext,
            "url_sha256": sha,
            "created_at": now,
        });
        if let Err(e) = self.redis.rpush(&self.doc.transcode_queue, &payload.to_string()).await {
            let msg = format!("任务入队失败: {e}");
            log::error!("task_id={task_id} {msg}");
            // best-effort 置失败，失败只打日志（DB 不可用时不应掩盖入队错误本身）
            if let Err(e2) = self
                .repo
                .update_status(&task_id, doc_task::status::FAILED, "", &msg, &crate::core::time_util::now_cn())
                .await
            {
                log::error!("task_id={task_id} 入队失败后状态回写也失败: {e2}");
            }
            return Err((ErrorCodeConstants::INTERNAL_SERVER_ERROR.code, msg));
        }

        Ok(CreateTaskRespDto {
            task_id,
            status: doc_task::status::PENDING.to_string(),
            preview_url: None,
        })
    }

    /// 查询任务状态：DB 为主，非终态时读 Redis 补实时状态并惰性回写 DB
    pub async fn query_task(&self, task_id: &str) -> SvcResult<TaskStatusRespDto> {
        let model = self.repo.get_by_task_id(task_id).await.map_err(|e| {
            (ErrorCodeConstants::INTERNAL_SERVER_ERROR.code, format!("任务查询失败: {e}"))
        })?;

        let model = match model {
            Some(m) => m,
            None => return Err((doc_err::DOC_NOT_FOUND.code, doc_err::DOC_NOT_FOUND.msg.to_string())),
        };

        let model = self.sync_terminal_from_worker(model).await;
        self.to_status_data(&model)
    }

    /// 按 task_id 解析产物在磁盘上的路径（流式下发用）
    ///
    /// 任务不存在或产物缺失时返回 None。产物命名见 [`artifact_name`]。
    pub async fn artifact_path(&self, task_id: &str) -> anyhow::Result<Option<PathBuf>> {
        let model = self.repo.get_by_task_id(task_id).await?;
        Ok(match model {
            Some(m) => self.resolve_artifact(&m).await,
            None => None,
        })
    }

    /// 取任务行 + 产物路径（流式下发用）：产物缺失时路径为 None，
    /// 由调用方按直通模式回源或返回 404
    pub async fn task_with_artifact(
        &self,
        task_id: &str,
    ) -> anyhow::Result<Option<(doc_task::Model, Option<PathBuf>)>> {
        let model = self.repo.get_by_task_id(task_id).await?;
        Ok(match model {
            Some(m) => {
                // 无产物的直通行不查盘上产物：一律按回源模式取原文件。
                // 同 URL 可能残留旧版本 xlsx 转码期的 {sha}.html 产物，若被捞出来
                // 下发，前端会拿到 HTML 却按 &ext=xlsx 提示解析，直接报「非 zip 文件」
                // （提示与下发判定一致：行上有 preview_path 才按产物走）
                let artifact = if is_passthrough_task(&m) && m.preview_path.is_empty() {
                    None
                } else {
                    self.resolve_artifact(&m).await
                };
                Some((m, artifact))
            }
            None => None,
        })
    }

    /// 非终态任务读 worker 写的 Redis 实时状态，终态则惰性回写 DB（best-effort）
    ///
    /// Redis 不可用/无记录时静默保持 DB 值。查询接口与复用查找共用——存在
    /// 「worker 已转完但没人查询过」的行，复用前必须先同步。
    async fn sync_terminal_from_worker(&self, mut model: doc_task::Model) -> doc_task::Model {
        if model.status != doc_task::status::SUCCESS && model.status != doc_task::status::FAILED {
            let key = format!("{}{}", self.doc.task_status.key_prefix, model.task_id);
            if let Ok(Some(raw)) = self.redis.get_value(&key).await {
                if let Ok(worker_status) = serde_json::from_str::<WorkerStatus>(&raw) {
                    let terminal = worker_status.status == doc_task::status::SUCCESS
                        || worker_status.status == doc_task::status::FAILED;
                    if terminal {
                        // 惰性回写 DB（best-effort，失败只打日志）
                        if let Err(e) = self
                            .repo
                            .update_status(
                                &model.task_id,
                                &worker_status.status,
                                &worker_status.preview_path,
                                &worker_status.error_msg,
                                &crate::core::time_util::now_cn(),
                            )
                            .await
                        {
                            log::error!("task_id={} Redis 终态回写 DB 失败: {e}", model.task_id);
                        }
                        model.status = worker_status.status;
                        model.preview_path = worker_status.preview_path;
                        model.error_msg = worker_status.error_msg;
                    }
                }
            }
        }
        model
    }

    /// Model → 查询响应：failed 走错误信封，success 且有产物时签发预览地址
    fn to_status_data(&self, model: &doc_task::Model) -> SvcResult<TaskStatusRespDto> {
        // 任务失败统一走错误信封（code != 0，msg=失败原因），不再占用 data.error_msg：
        // 调用方按顶层 code 分支即可，与"任务不存在"等其它错误的处理路径一致。
        // 失败原因以 DB/worker 回写的 error_msg 为准，为空时退回常量默认文案。
        if model.status == doc_task::status::FAILED {
            let msg = if model.error_msg.is_empty() {
                doc_err::DOC_TRANSCODE_FAILED.msg.to_string()
            } else {
                model.error_msg.clone()
            };
            return Err((doc_err::DOC_TRANSCODE_FAILED.code, msg));
        }

        let preview_url = if model.status == doc_task::status::SUCCESS
            && (!model.preview_path.is_empty() || is_passthrough_task(model))
        {
            // 渲染提示与 files 端下发用同一判定：行上有 preview_path（转码产物）→
            // 按 html/ofd 提示、下发盘上产物；行上无 preview_path 的直通行 →
            // xlsx 提示 &ext=xlsx、files 端同判回源原文件（见 task_with_artifact）。
            // 旧版本 xlsx 转码行带 preview_path，升级后仍按 HTML 复用，天然兼容
            Some(self.preview_url_with_hint(
                &model.task_id,
                &model.file_ext,
                is_passthrough_task(model) && model.preview_path.is_empty(),
            ))
        } else {
            None
        };

        Ok(TaskStatusRespDto {
            task_id: model.task_id.clone(),
            status: model.status.clone(),
            preview_url,
        })
    }

    /// 按 URL hash 找可复用的任务（建任务时调用）
    ///
    /// 候选按 id 倒序逐条检查：先同步 worker 实时状态；success 须产物仍在盘上
    /// （文件可能被人工清理，缺失当未命中继续下一条）；在途任务直接挂靠等结果；
    /// failed 跳过。
    async fn find_reusable(&self, sha: &str) -> anyhow::Result<Option<doc_task::Model>> {
        let in_flight_since =
            crate::core::time_util::now_cn_minus_secs(self.doc.reuse.in_flight_ttl_secs as i64);
        let candidates = self.repo.find_reusable_by_url_sha256(sha, &in_flight_since).await?;
        for model in candidates {
            let model = self.sync_terminal_from_worker(model).await;
            match model.status.as_str() {
                doc_task::status::SUCCESS => {
                    // PDF 直通任务无盘上产物，success 即可复用（回源方式见 files 接口）
                    if self.resolve_artifact(&model).await.is_some() || is_passthrough_task(&model) {
                        return Ok(Some(model));
                    }
                }
                // pending/transcoding：挂靠到同一个在途任务上等结果
                doc_task::status::PENDING | doc_task::status::TRANSCODING => return Ok(Some(model)),
                _ => {}
            }
        }
        Ok(None)
    }

    /// 解析任务产物在磁盘上的路径；产物不存在时返回 None
    ///
    /// 优先按 url_sha256 命名（新任务），缺失回退 `{task_id}.pdf`（历史任务，
    /// 以及 gateway 已升级、worker 仍按旧命名产出的混部窗口期）。
    async fn resolve_artifact(&self, model: &doc_task::Model) -> Option<PathBuf> {
        let output_dir = std::path::Path::new(&self.doc.output_dir);
        for name in [
            artifact_name(&model.task_id, &model.url_sha256, &model.file_ext),
            format!("{}.pdf", model.task_id),
        ] {
            let path = output_dir.join(name);
            if tokio::fs::metadata(&path).await.map(|m| m.is_file()).unwrap_or(false) {
                return Some(path);
            }
        }
        None
    }
}

/// 直通扩展名：pdf 正常预览、ofd 由前端 cnofd 渲染、xlsx 由前端 Luckysheet+LuckyExcel
/// 渲染（kkFileView 同款），均无需服务端转码。xls/et 是老格式（BIFF/WPS），
/// LuckyExcel 不支持，仍走 LibreOffice → HTML 转码链路（见 docs/06）
pub fn is_passthrough_ext(ext: &str) -> bool {
    matches!(ext.to_ascii_lowercase().as_str(), "pdf" | "ofd" | "xlsx")
}

/// 直通任务判定：success 且源文件是直通扩展名（无盘上产物，由 files 接口回源）。
/// 注意 docx 等转码型任务永远不命中——它们 success 必有产物
pub fn is_passthrough_task(model: &doc_task::Model) -> bool {
    model.status == doc_task::status::SUCCESS && is_passthrough_ext(&model.file_ext)
}

/// 源文件 URL 的 SHA-256（小写 hex）：转码结果复用的键、产物文件名
///
/// 对 trim 后的原始串整体计算，不做任何规范化——去查询串会让同一下载端点
/// 背后的不同资源互相命中；调用方传带时效签名的 URL 时自然不会命中缓存。
pub fn url_sha256(source_url: &str) -> String {
    format!("{:x}", Sha256::digest(source_url.as_bytes()))
}

/// 产物扩展名：xls/xlsx/et 源转 HTML、ofd 原样直通（worker 同款规则），其余转 PDF
///
/// 只描述**盘上产物**扩展名（worker 契约，artifact_name/resolve_artifact 用），
/// 与 preview_url 的渲染提示是两回事——xlsx 直通时不产 HTML，提示走 preview_hint_ext
pub fn artifact_ext(file_ext: &str) -> &'static str {
    match file_ext.to_ascii_lowercase().as_str() {
        "xls" | "xlsx" | "et" => "html",
        "ofd" => "ofd",
        _ => "pdf",
    }
}

/// preview_url 的渲染提示 ext（不参与验签，仅提示前端渲染方式）：
/// 直通 xlsx → "xlsx"（前端 Luckysheet 渲染原文件）；xls/et 及 off 模式
/// 回退转码的 xlsx → "html"；ofd → "ofd"；其余（pdf/office 文档）无提示。
/// passthrough 由调用方按任务实际管线传入——create_task 直通分支恒 true，
/// 查询路径按行判定 is_passthrough_task（开关切换后旧行天然兼容）
pub fn preview_hint_ext(file_ext: &str, passthrough: bool) -> Option<&'static str> {
    if passthrough && file_ext.eq_ignore_ascii_case("xlsx") {
        return Some("xlsx");
    }
    match artifact_ext(file_ext) {
        "html" => Some("html"),
        "ofd" => Some("ofd"),
        _ => None,
    }
}

impl DocTaskService {
    /// 签发预览地址并按源类型附带渲染提示（直通 xlsx → &ext=xlsx、xls/xlsx/et 转码
    /// 产物 → &ext=html、ofd → &ext=ofd）。
    /// 建任务（直通创建即 success）与查询两条路径都必须走这里——漏掉 ext 提示会让
    /// 前端按 pdf.js 渲染 OFD/HTML，首建任务即渲染失败、复用命中才恢复正常。
    /// ext 不参与验签（sign 只覆盖 task_id.expires），仅作渲染方式提示
    fn preview_url_with_hint(&self, task_id: &str, file_ext: &str, passthrough: bool) -> String {
        let url = preview_sign_service::issue_preview_url(
            &self.doc.preview.sign_secret,
            task_id,
            self.doc.preview.url_ttl_secs,
        );
        match preview_hint_ext(file_ext, passthrough) {
            Some("html") => format!("{url}&ext=html"),
            Some("ofd") => format!("{url}&ext=ofd"),
            Some("xlsx") => format!("{url}&ext=xlsx"),
            _ => url,
        }
    }
}

/// 任务产物文件名：URL hash 合法时按 hash 命名（跨任务复用同一份文件），
/// 否则按 task_id（历史行 / 未写入 hash 的行）；扩展名按源文件类型分派
///
/// hash 由 gateway 自己计算入库，这里只做格式把关；不接受 worker 回写的
/// preview_path 参与路径拼接，避免把可写路径的控制权交给外部输入。
pub fn artifact_name(task_id: &str, url_sha256: &str, file_ext: &str) -> String {
    let is_sha = url_sha256.len() == 64
        && url_sha256.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'));
    let ext = artifact_ext(file_ext);
    if is_sha {
        format!("{url_sha256}.{ext}")
    } else {
        format!("{task_id}.{ext}")
    }
}

/// URL 校验错误 → 服务层错误
fn to_svc_error(err: UrlError) -> SvcError {
    match &err {
        UrlError::Invalid(_) => (ErrorCodeConstants::BAD_REQUEST.code, err.message()),
        UrlError::UnsupportedFormat(_) => (doc_err::DOC_FORMAT_UNSUPPORTED.code, err.message()),
    }
}

/// 统一的服务层错误 → CommonResult（controller 使用）
pub fn to_common_result_error(code: i32, msg: String) -> CommonResult<()> {
    CommonResult::error(code, &msg)
}

/// 把 ErrorCode 常量转成带自定义消息的 SvcError
pub fn err_with(code: &ErrorCode, msg: &str) -> SvcError {
    (code.code, msg.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_worker_status_json_contract() {
        // 与 worker/infrastructure/status_component.py 字段对齐
        let raw = r#"{"task_id":"t-1","status":"success","preview_path":"t-1.pdf","error_code":0,"error_msg":"","finished_at":"2026-12-08 15:05:30"}"#;
        let parsed: WorkerStatus = serde_json::from_str(raw).unwrap();
        assert_eq!(parsed.status, "success");
        assert_eq!(parsed.preview_path, "t-1.pdf");

        let raw = r#"{"task_id":"t-2","status":"failed","error_code":1000700002,"error_msg":"文档格式不支持：exe"}"#;
        let parsed: WorkerStatus = serde_json::from_str(raw).unwrap();
        assert_eq!(parsed.status, "failed");
        assert_eq!(parsed.error_msg, "文档格式不支持：exe");
    }

    #[test]
    fn test_url_sha256_known_vectors() {
        // SHA-256 标准向量
        assert_eq!(
            url_sha256(""),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        );
        assert_eq!(
            url_sha256("abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
        let sha = url_sha256("https://javayong.cn/pics/1.pptx");
        assert_eq!(sha.len(), 64);
        assert!(sha.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f')));
    }

    #[test]
    fn test_is_passthrough_task() {
        let mk = |status: &str, ext: &str| doc_task::Model {
            id: 1,
            task_id: "t-1".into(),
            source_url: "https://example.com/a.pdf".into(),
            file_name: "a.pdf".into(),
            file_ext: ext.into(),
            status: status.into(),
            preview_path: String::new(),
            error_msg: String::new(),
            created_at: String::new(),
            updated_at: String::new(),
            url_sha256: String::new(),
        };
        // PDF + success → 直通
        assert!(is_passthrough_task(&mk("success", "pdf")));
        // OFD + success → 直通（前端 cnofd 渲染）
        assert!(is_passthrough_task(&mk("success", "ofd")));
        // XLSX + success → 直通（前端 Luckysheet 渲染原文件）
        assert!(is_passthrough_task(&mk("success", "xlsx")));
        assert!(is_passthrough_task(&mk("success", "XLSX")));
        // 扩展名大小写不敏感
        assert!(is_passthrough_task(&mk("success", "PDF")));
        // xls/et 是老格式（LuckyExcel 不支持），success 也不直通，仍走转码
        assert!(!is_passthrough_task(&mk("success", "xls")));
        assert!(!is_passthrough_task(&mk("success", "et")));
        // 非 pdf/ofd/xlsx（转码型）success 必有产物，绝不命中直通
        assert!(!is_passthrough_task(&mk("success", "docx")));
        // 非 success 不命中
        assert!(!is_passthrough_task(&mk("pending", "pdf")));
        assert!(!is_passthrough_task(&mk("failed", "xlsx")));
    }

    #[test]
    fn test_preview_hint_ext() {
        // 直通 xlsx → 提示 xlsx（前端 Luckysheet 渲染原文件）
        assert_eq!(preview_hint_ext("xlsx", true), Some("xlsx"));
        assert_eq!(preview_hint_ext("XLSX", true), Some("xlsx"));
        // off 模式回退转码的 xlsx → 产物是 HTML，提示 html
        assert_eq!(preview_hint_ext("xlsx", false), Some("html"));
        // xls/et 无论开关都走转码 → html
        assert_eq!(preview_hint_ext("xls", true), Some("html"));
        assert_eq!(preview_hint_ext("et", false), Some("html"));
        // ofd → ofd；pdf / 其他 office 文档 → 无提示（前端默认按 pdf.js 渲染）
        assert_eq!(preview_hint_ext("ofd", false), Some("ofd"));
        assert_eq!(preview_hint_ext("pdf", true), None);
        assert_eq!(preview_hint_ext("docx", false), None);
    }

    #[test]
    fn test_artifact_name() {
        let sha = "84a5c5a8b591df2c66748839653f8995c861fef748c5355ef1b9452eee21a9d6";
        // 合法 hash → 按 hash 命名（产物跨任务复用）；xls/xlsx 源 → .html
        assert_eq!(artifact_name("t-1", sha, "docx"), format!("{sha}.pdf"));
        assert_eq!(artifact_name("t-1", sha, "xlsx"), format!("{sha}.html"));
        assert_eq!(artifact_name("t-1", sha, "XLS"), format!("{sha}.html"));
        // 空 / 历史行 → 按 task_id
        assert_eq!(artifact_name("t-1", "", "docx"), "t-1.pdf");
        assert_eq!(artifact_name("t-1", "", "xlsx"), "t-1.html");
        // 非法值（大写、63 位、路径穿越、带分隔符）一律回退 task_id，绝不参与路径拼接
        assert_eq!(artifact_name("t-1", &sha.to_uppercase(), "docx"), "t-1.pdf");
        assert_eq!(artifact_name("t-1", &sha[..63], "docx"), "t-1.pdf");
        assert_eq!(artifact_name("t-1", "../x", "docx"), "t-1.pdf");
        assert_eq!(artifact_name("t-1", "a/b%2F..cd", "docx"), "t-1.pdf");
        assert_eq!(artifact_name("t-1", "../x", "xlsx"), "t-1.html");
    }
}
