"""
动态 Cookie Domain 中间件。

问题背景：
- 本地开发（localhost / 127.0.0.1 / 内网 IP）访问时，若 CSRF / SESSION cookie 被设置
  ``Domain=.ziggner.com``，浏览器会因「域名不匹配」而拒绝存储该 cookie，导致：
    * 浏览器拿不到 csrftoken → 所有 CSRF 校验的写请求 403
      （CSRF cookie not set / CSRF token missing），登录等写操作直接失败；
    * 登录 / 会话 cookie 无法写入 → 无法正常登录。
- 而经 Cloudflare Tunnel 以 *.ziggner.com 访问时，又必须带 ``Domain=.ziggner.com`` 才能让
  admin / www / shop 等子域共享同一 csrftoken（否则前端域读不到 → 同样 403）。

本中间件按「请求实际 Host」动态调整出站 Set-Cookie 的 Domain，一处修好两种场景：
- Host 属于配置的后缀域（如 .ziggner.com）→ Domain=<该后缀域>
- 其它（localhost / IP / 其它）              → 去掉 Domain（host-only，浏览器才会接受）

父域来自 settings.COOKIE_PARENT_DOMAIN（部署配置唯一所有者），不再在代码里写死
.ziggner.com —— 否则换域名部署时中间件会与 prod.py 的 Cookie 域配置打架。

仅在响应对象上改写，不修改全局 settings，线程安全。
"""
from django.conf import settings
from django.utils.deprecation import MiddlewareMixin


def _parent_domain() -> str:
    """跨子域 Cookie 父域（含前导点），空串表示不做跨子域共享。"""
    return (getattr(settings, 'COOKIE_PARENT_DOMAIN', '') or '').strip().lower()


class DynamicCookieDomainMiddleware(MiddlewareMixin):
    def process_response(self, request, response):
        parent = _parent_domain()
        host = (request.get_host() or '').split(':')[0].lower()
        if parent:
            bare = parent.lstrip('.')
            if host == bare or host.endswith(parent):
                domain = parent
            else:
                domain = None  # host-only：localhost / IP 等场景浏览器才接受
        else:
            domain = None

        cookies = getattr(response, 'cookies', None)
        if not cookies:
            return response
        for morsel in cookies.values():
            if domain is None:
                if 'domain' in morsel:
                    del morsel['domain']
            else:
                morsel['domain'] = domain
        return response
