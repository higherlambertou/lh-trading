// 用 .mjs 而不是 .ts：Next 16 讀 next.config.ts 要先轉譯 TypeScript，Node 21（Homebrew 預設）會因此報
// 「Failed to load next.config.ts … SyntaxError: Unexpected token 'export'」而 build／start 都起不來（2026-11-24 實際發生）。
// .mjs 由 Node 直接讀，任何 Node ≥ 20.9 都行，不依賴 swc。型別用 JSDoc 標。

/** @type {import("next").NextConfig} */
const nextConfig = {
  // 用非 localhost（如 Tailscale IP / 區網 IP）存取 dev server 時，Next.js 16 預設會
  // 擋掉跨來源的 dev 資源（字型、HMR 等），導致整頁變成沒樣式的純文字。
  // 放行各機器常用來源即可；正式 build（npm run build/start）不受此限。
  allowedDevOrigins: [
    "100.97.169.26",   // Windows 開發機 Tailscale IP
    "100.127.125.13",  // Mac 家機 Tailscale IP
    "192.168.0.125",   // 區網 IP（DHCP 會變，連不到再補當下的）
  ],
};

export default nextConfig;
