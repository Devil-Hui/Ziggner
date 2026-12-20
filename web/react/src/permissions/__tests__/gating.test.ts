/**
 * ops 只读入口的前端契约测试。
 *
 * 后端不变量（backend/apps/rbac/constants.py + apps/rbac/services.py）：
 *   1. ops 是只读角色，只能持有 *.read 权限点；
 *   2. services.get_role_perms() 会把只读角色的非 read 权限点过滤掉；
 *   3. 角色矩阵写入侧拒绝给只读角色授予写权限点。
 *
 * 前端必须与之一致：只读角色看不到任何写按钮。
 */
import { describe, it, expect } from 'vitest'
import {
  buildActionGate,
  effectivePermissions,
  isReadPerm,
  isReadonlyRole,
  READONLY_ROLES,
} from '../gating'
import { PERM } from '../perms'

/** 后端 constants._OPS_PERMS 的镜像（只读权限点全集） */
const OPS_READ_PERMS = [
  PERM.RBAC_MATRIX_READ,
  PERM.RBAC_USER_READ,
  PERM.RBAC_AUDIT_READ,
  PERM.USERS_EMAIL_TEMPLATE_READ,
  PERM.GOODS_SPU_READ,
  PERM.GOODS_STATS_READ,
  PERM.ORDER_READ,
  PERM.CS_CONVERSATION_READ,
  PERM.SUPPORT_TICKET_READ,
]

describe('只读角色识别', () => {
  it('只读角色名单只有 ops', () => {
    expect([...READONLY_ROLES]).toEqual(['ops'])
    expect(isReadonlyRole('ops')).toBe(true)
    expect(isReadonlyRole('superadmin')).toBe(false)
    expect(isReadonlyRole('admin_leader')).toBe(false)
    expect(isReadonlyRole('admin_member')).toBe(false)
  })

  it('只读权限点 = 以 .read 结尾的权限码', () => {
    expect(isReadPerm(PERM.GOODS_SPU_READ)).toBe(true)
    expect(isReadPerm(PERM.GOODS_SPU_WRITE)).toBe(false)
    expect(isReadPerm(PERM.ORDER_SHIP)).toBe(false)
    expect(isReadPerm(PERM.RBAC_MATRIX_WRITE)).toBe(false)
  })
})

describe('effectivePermissions：只读角色夹掉写权限码', () => {
  it('ops 的写权限码被夹掉（即便后端返回了脏数据）', () => {
    const dirty = [...OPS_READ_PERMS, PERM.GOODS_SPU_WRITE, PERM.ORDER_SHIP]
    expect(effectivePermissions('ops', dirty)).toEqual(OPS_READ_PERMS)
  })

  it('非只读角色权限码原样保留', () => {
    const perms = [...OPS_READ_PERMS, PERM.GOODS_SPU_WRITE]
    expect(effectivePermissions('admin_member', perms)).toEqual(perms)
    expect(effectivePermissions('superadmin', perms)).toEqual(perms)
  })
})

describe('buildActionGate：ops 全部写操作为 false', () => {
  const gate = buildActionGate('ops', OPS_READ_PERMS)

  it('只读标记为 true', () => {
    expect(gate.isReadonly).toBe(true)
  })

  it('业务写操作全部关闭', () => {
    expect(gate.canWriteProduct).toBe(false)
    expect(gate.canAuditProduct).toBe(false)
    expect(gate.canShip).toBe(false)
    expect(gate.canCancel).toBe(false)
    expect(gate.canAfterSaleReview).toBe(false)
    expect(gate.canWriteEmailTemplate).toBe(false)
    expect(gate.canTakeoverConversation).toBe(false)
    expect(gate.canCloseConversation).toBe(false)
    expect(gate.canSendMessage).toBe(false)
    expect(gate.canActAsAgent).toBe(false)
    expect(gate.canBroadcastNotification).toBe(false)
    expect(gate.canWriteMatrix).toBe(false)
    expect(gate.canAssignRoles).toBe(false)
    expect(gate.canCreateAdminUser).toBe(false)
  })

  it('即使 permissionCodes 里混入了写权限码也不放行', () => {
    const dirty = buildActionGate('ops', [...OPS_READ_PERMS, PERM.GOODS_SPU_WRITE, PERM.RBAC_MATRIX_WRITE])
    expect(dirty.canWriteProduct).toBe(false)
    expect(dirty.canWriteMatrix).toBe(false)
  })
})

describe('buildActionGate：其他角色不受影响', () => {
  it('admin_member 有商品写权限、无矩阵写权限', () => {
    const gate = buildActionGate('admin_member', [
      PERM.GOODS_SPU_WRITE,
      PERM.CS_CONVERSATION_READ,
      PERM.ORDER_READ,
    ])
    expect(gate.isReadonly).toBe(false)
    expect(gate.canWriteProduct).toBe(true)
    expect(gate.canWriteMatrix).toBe(false)
    expect(gate.canAssignRoles).toBe(false)
    // 客服员工身份：有 cs.conversation.read 且非只读
    expect(gate.canActAsAgent).toBe(true)
  })

  it('superadmin 全开（含建号这种 IsSuperAdmin 守卫的操作）', () => {
    const all = Object.values(PERM) as string[]
    const gate = buildActionGate('superadmin', all, true)
    expect(gate.canWriteProduct).toBe(true)
    expect(gate.canWriteMatrix).toBe(true)
    expect(gate.canAssignRoles).toBe(true)
    expect(gate.canCreateAdminUser).toBe(true)
    expect(gate.canActAsAgent).toBe(true)
  })

  it('admin_leader 有客服接权限与售后审核权', () => {
    const gate = buildActionGate('admin_leader', [
      PERM.CS_CONVERSATION_TAKEOVER,
      PERM.CS_CONVERSATION_CLOSE,
      PERM.ORDER_AFTERSALE_REVIEW,
    ])
    expect(gate.canTakeoverConversation).toBe(true)
    expect(gate.canCloseConversation).toBe(true)
    expect(gate.canAfterSaleReview).toBe(true)
  })
})
