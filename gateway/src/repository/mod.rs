//! 数据访问层（Repository）
//!
//! 封装全部数据库查询与 ActiveModel 构造，service 层只保留业务逻辑。
//! 规范：service 禁止直接使用 Sea-ORM Entity/ActiveModel，数据库访问一律走 repository。

pub mod doc_task;
pub mod schema;
