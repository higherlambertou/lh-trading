// 高低點一覽（發現 91）點價位 → 帶進下單面板的限價。只填欄位：方向、口數不動，仍由使用者選方向、按送出。
// 期貨三個合約（微台／小台／大台）是同一個指數，價位通用；選擇權模式會切回期貨。

export const FILL_PRICE_EVENT = "lh:fill-price";

export interface FillPrice {
  price: number;
  label: string;          // 例「前日低」：面板上顯示帶入的是哪一個價位
}

/** 價位要是正的整數點（台指期跳動 1 點）；不合格回 null，不送事件。 */
export function fillRequest(price: number, label: string): FillPrice | null {
  if (!Number.isFinite(price) || price <= 0) return null;
  return { price: Math.round(price), label };
}

export function requestFillPrice(price: number, label: string): boolean {
  const req = fillRequest(price, label);
  if (!req || typeof window === "undefined") return false;
  window.dispatchEvent(new CustomEvent<FillPrice>(FILL_PRICE_EVENT, { detail: req }));
  return true;
}
