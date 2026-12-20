import { type ReactNode } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAdminAuth } from '../../store/AdminAuthContext'

/**
 * 基础权限守卫：检查用户是否已认证
 * 支持两种使用方式：
 * 1. 作为 layout route element（使用 <Outlet />）: <ProtectedRoute />
 * 2. 作为 wrapper（使用 children）: <ProtectedRoute><Component /></ProtectedRoute>
 */
export function ProtectedRoute({ children }: { children?: ReactNode }) {
  const { isAuthenticated, isLoading } = useAdminAuth()
  const location = useLocation()

  if (isLoading) {
    return (
      <div style={{
        display: 'flex', justifyContent: 'center', alignItems: 'center',
        height: '100vh', fontSize: '1.2rem', color: '#666',
      }}>
        Loading...
      </div>
    )
  }

  if (!isAuthenticated) {
    return <Navigate to="/admin/login" state={{ from: location }} replace />
  }

  return children ? <>{children}</> : <Outlet />
}

/**
 * 路由 → 允许的角色列表。
 *
 * 角色名与**后端 RBAC 枚举一致**（superadmin / ops / admin_leader / admin_member），
 * 不再使用前端自造的 'leader' / 'member' 别名 —— 两套命名必然漂移。
 *
 * 角色只决定"能不能进这个页面"。页面内具体操作的可见性用
 * useAdminAuth().hasPermission(权限码) 判定，权限码来自后端 /rbac/me。
 */
const ROUTE_PERMISSIONS: Record<string, string[]> = {
  // 后端守卫：goods.spu.read / goods.spu.write
  '/admin/products': ['superadmin', 'ops', 'admin_leader', 'admin_member'],
  // 后端守卫：goods.category.write（仅超管与组长；分类是组长+超管双层审批）
  '/admin/categories': ['superadmin', 'admin_leader'],
  // 后端守卫：goods.brand.write / goods.tag.write —— 仅超管（品牌/标签为全局资源）
  '/admin/brands': ['superadmin'],
  '/admin/tags': ['superadmin'],
  // 后端守卫：order.read
  '/admin/orders': ['superadmin', 'ops', 'admin_leader', 'admin_member'],
  // 后端守卫：cs.conversation.read
  '/admin/chat': ['superadmin', 'ops', 'admin_leader', 'admin_member'],
  // 后端守卫：users.email_template.read —— 仅运维与超管（邮件模板属系统配置）
  '/admin/email-templates': ['superadmin', 'ops'],
  '/admin/notifications': ['superadmin', 'ops', 'admin_leader', 'admin_member'],
  // 后端守卫：goods.application.review（待审）/ goods.spu.write（我的申请）
  '/admin/applications': ['superadmin', 'admin_leader', 'admin_member'],
  // 后端守卫：promotion.coupon.write
  '/admin/coupons': ['superadmin', 'admin_leader'],
  // 后端守卫：promotion.activity.write
  '/admin/activities': ['superadmin', 'admin_leader'],
  // 后端守卫：goods.spu.read（商品审计日志）/ rbac.audit.read（操作日志）
  '/admin/audit-logs': ['superadmin', 'ops', 'admin_leader'],
  // 后端守卫：goods.recycle.restore
  '/admin/recycle-bin': ['superadmin', 'admin_leader'],
  // 后端守卫：goods.group.write（建组改组）/ goods.spu.read（成员列表）
  '/admin/groups': ['superadmin', 'admin_leader'],
  // 后端守卫：goods.spu.read
  '/admin/tasks': ['superadmin', 'ops', 'admin_leader', 'admin_member'],
  // 后端守卫：rbac.matrix.read —— 运维与超管
  '/admin/rbac': ['superadmin', 'ops'],
  // 工作台：所有管理角色可见（验收默认首页，此前未注册导致 default-deny 误伤而不可达）
  '/admin/dashboard': ['superadmin', 'ops', 'admin_leader', 'admin_member'],
  // 后端守卫：goods.import.execute
  '/admin/import': ['superadmin', 'admin_leader'],
  // 优惠券推广码详情页（coupons 下的子路由），此前未注册导致不可达
  '/admin/coupons/promo': ['superadmin', 'admin_leader'],
}

/**
 * 角色权限守卫：在 ProtectedRoute 基础上增加角色检查
 * 根据用户角色限制可访问的 admin 路由
 */
export function RoleProtectedRoute({ children }: { children?: ReactNode }) {
  const { role, isLoading } = useAdminAuth()
  const location = useLocation()

  if (isLoading) {
    return (
      <div style={{
        display: 'flex', justifyContent: 'center', alignItems: 'center',
        height: '100vh', fontSize: '1.2rem', color: '#666',
      }}>
        Loading...
      </div>
    )
  }

  // 未登录或没有任何管理角色 -> 退回登录页
  // （修复旧逻辑把 'none' 角色重定向到 /admin/products 自身造成的死循环）
  if (role === 'none' || role === 'customer') {
    return <Navigate to="/admin/login" state={{ from: location }} replace />
  }

  const currentPath = location.pathname

  // 检查是否有匹配的权限规则
  let matched = false
  for (const [routePattern, allowedRoles] of Object.entries(ROUTE_PERMISSIONS)) {
    if (currentPath === routePattern || currentPath.startsWith(routePattern + '/')) {
      matched = true
      if (!allowedRoles.includes(role)) {
        // 角色无权限 -> 退回其默认可访问的产品列表页
        return <Navigate to="/admin/products" replace />
      }
      break
    }
  }

  // 安全加固：对于 /admin/ 路径但未在 ROUTE_PERMISSIONS 中注册的，默认拒绝访问
  // 超管默认放行（未注册的非敏感管理页也不应被误伤）；普通角色保持 default-deny
  if (!matched && currentPath !== '/admin/login' && currentPath.startsWith('/admin/')) {
    if (role === 'superadmin') {
      return children ? <>{children}</> : <Outlet />
    }
    return <Navigate to="/admin/products" replace />
  }

  return children ? <>{children}</> : <Outlet />
}

/**
 * 导出菜单权限过滤器，供 AdminLayout 使用
 * 返回当前用户可访问的菜单项路径列表
 */
export function useAllowedMenuPaths(): string[] {
  const { role } = useAdminAuth()

  return Object.entries(ROUTE_PERMISSIONS)
    .filter(([, allowedRoles]) => allowedRoles.includes(role))
    .map(([path]) => path)
}