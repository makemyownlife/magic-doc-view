/**
 * 简单签名工具（与兄弟项目 douyin-assistant 的 simple-sign.ts 同款）
 *
 * 请求头：clientId + timestamp（毫秒）+ signature
 * 签名算法：Base64(HMAC-SHA256(clientId + timestamp, clientSecret))
 *
 * 用 crypto-js（纯 JS）而非 WebCrypto：后者仅在 secure context（https/localhost）
 * 可用，内网经 http://<内网IP>:8094 访问时会直接失效。
 *
 * 防护定位：证明调用方持有约定 secret，挡第三方/爬虫滥用。
 * secret 打包在前端产物里，属"防君子不防小人"。
 */
import HmacSHA256 from 'crypto-js/hmac-sha256'
import Base64 from 'crypto-js/enc-base64'

const HEADER_CLIENT_ID = 'clientId'
const HEADER_TIMESTAMP = 'timestamp'
const HEADER_SIGNATURE = 'signature'

/** 计算签名：Base64(HMAC-SHA256(clientId + timestamp, clientSecret)) */
export function calculateSimpleSignature(
  clientId: string,
  timestamp: string,
  clientSecret: string
): string {
  return Base64.stringify(HmacSHA256(`${clientId}${timestamp}`, clientSecret))
}

/** 构建签名请求头（每次调用生成新时间戳） */
export function buildSignatureHeaders(
  clientId: string,
  clientSecret: string
): Record<string, string> {
  if (!clientId || !clientSecret) {
    throw new Error(
      '签名配置不完整：clientId/clientSecret 不能为空（检查 .env 的 VITE_CLIENT_ID/VITE_CLIENT_SECRET）'
    )
  }
  const timestamp = Date.now().toString()
  return {
    [HEADER_CLIENT_ID]: clientId,
    [HEADER_TIMESTAMP]: timestamp,
    [HEADER_SIGNATURE]: calculateSimpleSignature(clientId, timestamp, clientSecret),
  }
}
