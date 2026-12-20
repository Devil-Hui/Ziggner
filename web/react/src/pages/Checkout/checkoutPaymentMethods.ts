export type CheckoutPaymentMethod = 'paypal' | 'stripe' | 'creem'

/** 与后端 PaymentMethod.values 严格一致；mock 仅供后端测试，不进入结算页 */
const BACKEND_PAYMENT_METHODS = ['paypal', 'stripe', 'creem'] as const

export function getCheckoutPaymentMethods(creemEnabled: boolean): CheckoutPaymentMethod[] {
  return creemEnabled
    ? [...BACKEND_PAYMENT_METHODS]
    : ['paypal', 'stripe']
}
