from django.urls import path

from apps.rbac.views import (
    MyPermissionsView,
    RoleMatrixView,
    UserRoleDetailView,
    UserRoleListView,
)

urlpatterns = [
    path('matrix', RoleMatrixView.as_view(), name='rbac-matrix'),
    path('users', UserRoleListView.as_view(), name='rbac-user-list'),
    path('users/<int:user_id>/roles', UserRoleDetailView.as_view(),
         name='rbac-user-roles'),
    # 当前用户的有效角色与权限点 —— 前端权限判定的唯一真源
    path('me', MyPermissionsView.as_view(), name='rbac-me'),
]
