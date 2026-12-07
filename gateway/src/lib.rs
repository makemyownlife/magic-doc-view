pub mod core;
pub mod controller;
pub mod domain;
pub mod job;
pub mod repository;
pub mod service;

// 使核心模块公开可见（供测试使用）
pub use domain::result_enum::{CommonResult, ErrorCode};
