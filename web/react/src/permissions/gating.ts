/**
 * 后台写操作 gating —— 与后端 `backend/apps/rbac/constants.py` 同一套规则。
 *
 * 为什么需要这一层：
 *   后端 `get_role_perms()` 已经把只读角色（ops）的非 `*.read` 权限点过滤掉，
 *   写接口也一律 403。但前端若只看"权限码列表里有没有 goods.spu.write"，
 *   一旦后端因历史脏数据返回了写权限码，前端就会放出写按钮 —— 前后端判定矛盾
 *   （用户填完表单提交才被拒）。这里按同一规则再夹一次，保证 UI 与后端一致。
 *
 * 规则（与后端 constants.py 一一对应）：
 *   1. 只读角色 = ops（后端 READONLY_ROLES）；
 *   2. 只读角色可持有的权限点 = 所有以 `.read` 结尾的权限码（后端 READ_PERM_CODES）；
 *   3. 其余角色的权限点原样生效（后端是角色并集语义）。
 *
 * 判定入口：useAdminAuth() → { role, permissionCodes } → buildActionGate()。
 */
import { PERM } from './perms'

/** 后端 constants.READONLY_ROLES 的前端镜像。 */
export const READONLY_ROLES = ['ops'] as const

export type ReadonlyRole = (typeof READONLY_ROLES)[number]

/** 该角色是否为只读角色（只能持有 *.read 权限点）。 */
export function isReadonlyRole(role: string): boolean {
  return (READONLY_ROLES as readonly string[]).includes(role)
}

/** 该权限码是否为只读权限点（后端 READ_PERM_CODES 的判定方式）。 */
export function isReadPerm(code: string): boolean {
  return code.endsWith('.read')
}

/**
 * 用户最终生效的权限码。
 * 只读角色在此处夹掉非 read 权限码 —— 与后端 services._apply_readonly_guard 同规则。
 */
export function effectivePermissions(
  role: string,
  permissionCodes: string[],
): string[] {
  if (!isReadonlyRole(role)) return [...permissionCodes]
  return permissionCodes.filter(isReadPerm)
}

/** 后台各写操作的可执行性。键名与后端权限点一一对应，避免"按钮名 ↔ 权限码"错位。 */
export interface ActionGate {
  /** 当前是否为只读角色（ops）—— 只读角色看不到任何客服/业务写按钮。 */
  isReadonly: boolean
  /** 商品：新建 / 编辑 / 上下架（goods.spu.write） */
  canWriteProduct: boolean
  /** 商品：审核（goods.spu.audit） */
  canAuditProduct: boolean
  /** 订单：发货（order.ship） */
  canShip: boolean
  /** 订单：取消（order.cancel） */
  canCancel: boolean
  /** 订单：售后审核（order.aftersale.review） */
  canAfterSaleReview: boolean
  /** 邮件模板：编辑（users.email_template.write） */
  canWriteEmailTemplate: boolean
  /** 客服：接管会话（cs.conversation.takeover） */
  canTakeoverConversation: boolean
  /** 客服：关闭会话（cs.conversation.close） */
  canCloseConversation: boolean
  /** 客服：发送消息（cs.message.write） */
  canSendMessage: boolean
  /**
   * 客服员工身份 —— 可执行「认领会话 / 关闭会话 / 标记已回复」这类客服侧操作。
   * 对应后端 views._is_cs_staff：非只读运维 且 拥有 cs.conversation.read。
   */
  canActAsAgent: boolean
  /** 通知：广播（notification.broadcast） */
  canBroadcastNotification: boolean
  /** 权限域：改矩阵（rbac.matrix.write） */
  canWriteMatrix: boolean
  /** 权限域：分配用户角色（rbac.user.assign） */
  canAssignRoles: boolean
  /** 权限域：建后台账号（仅超管，后端 IsSuperAdmin 守卫） */
  canCreateAdminUser: boolean
}

function makeGate(
  role: string,
  codes: string[],
  superadmin: boolean,
): ActionGate {
  const has = (code: string) => codes.includes(code)
  const readonly = isReadonlyRole(role)
  return {
    isReadonly: readonly,
    canWriteProduct: has(PERM.GOODS_SPU_WRITE),
    canAuditProduct: has(PERM.GOODS_SPU_AUDIT),
    canShip: has(PERM.ORDER_SHIP),
    canCancel: has(PERM.ORDER_CANCEL),
    canAfterSaleReview: has(PERM.ORDER_AFTERSALE_REVIEW),
    canWriteEmailTemplate: has(PERM.USERS_EMAIL_TEMPLATE_WRITE),
    canTakeoverConversation: has(PERM.CS_CONVERSATION_TAKEOVER),
    canCloseConversation: has(PERM.CS_CONVERSATION_CLOSE),
    canSendMessage: has(PERM.CS_MESSAGE_WRITE),
    // 后端 _is_cs_staff：非只读运维 且 拥有 cs.conversation.read
    canActAsAgent: !readonly && has(PERM.CS_CONVERSATION_READ),
    canBroadcastNotification: has(PERM.NOTIFICATION_BROADCAST),
    canWriteMatrix: has(PERM.RBAC_MATRIX_WRITE),
    canAssignRoles: has(PERM.RBAC_USER_ASSIGN),
    // 建号后端是 IsSuperAdmin（不是权限点），故额外用角色判定
    canCreateAdminUser: superadmin || role === 'superadmin',
  }
}

/**
 * 依据角色与权限码构建写操作 gating。
 *
 * @param role            当前角色（后端 /rbac/me 口径）
 * @param permissionCodes 当前用户的有效权限码（后端 /rbac/me 返回）
 * @param isSuperAdmin    是否为超管（建号等 IsSuperAdmin 守卫的操作需要）
 */
export function buildActionGate(
  role: string,
  permissionCodes: string[],
  isSuperAdmin = false,
): ActionGate {
  const effective = effectivePermissions(role, permissionCodes)
  return makeGate(role, effective, isSuperAdmin)
}
