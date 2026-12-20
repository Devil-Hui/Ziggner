import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { adminAPI } from '../api/admin'
import { get } from '../api/request'

/**
 * 后台身份 —— **唯一真源是后端** `GET /api/v1/rbac/me`。
 *
 * 该端点返回当前登录用户的**有效**角色与权限点（与后端 HasPerm 判定同源：
 * 同一个 services.get_user_perms）。前端不再自行推断角色，也不再维护
 * 第二套权限码表 —— 那是两套枚举漂移的根源（实测前端 10 处 hasPermission
 * 调用用的码在后端 33 个注册权限点里命中 0 个）。
 *
 * 角色命名与后端一致：
 *   superadmin / ops / admin_leader / admin_member / customer
 * 前端历史用的 'leader' / 'member' 是别名，已全部改为后端真名。
 */
export type AdminRole =
  | 'superadmin'
  | 'ops'
  | 'admin_leader'
  | 'admin_member'
  | 'customer'
  | 'none'

interface AdminUser {
  id: number
  username: string
  is_superuser: boolean
  is_group_leader: boolean
  is_group_member: boolean
  group_name: string | null
  group_id: number | null
}

interface AdminAuthContextType {
  adminUser: AdminUser | null
  role: AdminRole
  isAuthenticated: boolean
  isLoading: boolean
  isSuperAdmin: boolean
  isOps: boolean
  isGroupLeader: boolean
  isGroupMember: boolean
  /** 当前管理员的有效权限码（后端 /rbac/me 返回，与后端鉴权同源） */
  permissionCodes: string[]
  /** 权限判定：hasPermission('goods.spu.write')。前端显隐用，后端仍须二次鉴权。 */
  hasPermission: (code: string) => boolean
  login: (email: string, verifyId?: string, verifyCode?: string, turnstileToken?: string, password?: string, username?: string) => Promise<boolean>
  logout: () => void
}

const AdminAuthContext = createContext<AdminAuthContextType>({
  adminUser: null, role: 'none', isAuthenticated: false, isLoading: true,
  isSuperAdmin: false, isOps: false, isGroupLeader: false, isGroupMember: false,
  permissionCodes: [], hasPermission: () => false,
  login: async () => false, logout: () => undefined,
})

/** 后端角色 → 前端角色枚举（同名直传，此处仅做类型收窄） */
function toAdminRole(role: string | undefined): AdminRole {
  if (
    role === 'superadmin' ||
    role === 'ops' ||
    role === 'admin_leader' ||
    role === 'admin_member' ||
    role === 'customer'
  ) {
    return role
  }
  return 'none'
}

interface RbacMe {
  roles: string[]
  permissions: string[]
  is_superadmin: boolean
  is_ops: boolean
  is_admin_leader: boolean
  is_admin_member: boolean
}

export function AdminAuthProvider({ children }: { children: ReactNode }) {
  const [adminUser, setAdminUser] = useState<AdminUser | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [rbacMe, setRbacMe] = useState<RbacMe | null>(null)

  const fetchUser = useCallback(async (attempt = 0): Promise<AdminUser | null> => {
    try {
      const user = await get<AdminUser>('/users/me/')
      setAdminUser(user)
      setIsLoading(false)
      return user
    } catch (error) {
      const status = (error as { response?: { status?: number } })?.response?.status
      if (status === 401 || status === 403) {
        setAdminUser(null)
        setIsLoading(false)
        return null
      }
      if (attempt < 2) {
        await new Promise((resolve) => setTimeout(resolve, 1000 * (attempt + 1)))
        return fetchUser(attempt + 1)
      }
      setIsLoading(false)
      return null
    }
  }, [])

  useEffect(() => { void fetchUser() }, [fetchUser])

  // 权限与角色一律取自后端 /rbac/me —— 不在前端推断角色，也不拉整张矩阵。
  // （旧实现拉 /rbac/matrix + /rbac/users，这两个端点要求 rbac.matrix.read /
  //  rbac.user.read，只有 ops/superadmin 有 → 组长/组员取不到任何权限码。）
  useEffect(() => {
    if (!adminUser) {
      setRbacMe(null)
      return
    }
    let alive = true
    void (async () => {
      try {
        const me = await adminAPI.getRbacMe()
        if (!alive) return
        setRbacMe({
          roles: me.roles ?? [],
          permissions: me.permissions ?? [],
          is_superadmin: !!me.is_superadmin,
          is_ops: !!me.is_ops,
          is_admin_leader: !!me.is_admin_leader,
          is_admin_member: !!me.is_admin_member,
        })
      } catch {
        // best-effort：取不到就按无权限处理（default-deny），后端鉴权仍兜底
        if (alive) setRbacMe(null)
      }
    })()
    return () => { alive = false }
  }, [adminUser])

  const role: AdminRole = rbacMe
    ? toAdminRole(
        rbacMe.is_superadmin
          ? 'superadmin'
          : rbacMe.is_admin_leader
            ? 'admin_leader'
            : rbacMe.is_admin_member
              ? 'admin_member'
              : rbacMe.is_ops
                ? 'ops'
                : rbacMe.roles[0],
      )
    : 'none'

  const permissionCodes = useMemo(() => rbacMe?.permissions ?? [], [rbacMe])

  const hasPermission = useCallback(
    (code: string) => permissionCodes.includes(code),
    [permissionCodes],
  )

  const login = useCallback(async (email: string, verifyId?: string, verifyCode?: string, turnstileToken?: string, password?: string, username?: string) => {
    try {
      const result = await adminAPI.login(email, verifyId, verifyCode, turnstileToken, password, username)
      if (!result?.authenticated) return false
      const user = await fetchUser()
      if (!user) return false
      return true
    } catch (err) {
      // 透传后端具体错误（验证码过期/安全验证失败/非管理员等），由调用方展示 detail
      throw err
    }
  }, [fetchUser])

  const logout = useCallback(() => {
    void adminAPI.logout().catch(() => undefined)
    setAdminUser(null)
    setRbacMe(null)
  }, [])

  return (
    <AdminAuthContext.Provider value={{
      adminUser, role,
      // 已是后台管理员（有有效后台角色）即视为已认证
      isAuthenticated: role !== 'none' && role !== 'customer',
      isLoading,
      isSuperAdmin: role === 'superadmin',
      isOps: role === 'ops',
      isGroupLeader: role === 'admin_leader',
      isGroupMember: role === 'admin_member',
      permissionCodes, hasPermission, login, logout,
    }}>
      {children}
    </AdminAuthContext.Provider>
  )
}

export function useAdminAuth() { return useContext(AdminAuthContext) }
