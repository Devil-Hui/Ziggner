/** Payment type definitions. */

/** 与后端 PaymentMethod.values 一致；mock 仅供后端测试，不暴露给前端 */
export type PaymentMethodType = 'stripe' | 'paypal' | 'creem';

export type PaymentStatus = 'pending' | 'success' | 'failed' | 'refunded' | 'cancelled';

export interface PaymentSession {
  payment_no: string;
  pay_url: string;
  client_secret?: string;
}

export interface PaymentStatusResult {
  paid: boolean;
  status: PaymentStatus | null;
  method: PaymentMethodType | null;
  payment_no: string | null;
  amount: number | null;
  currency: string | null;
}
