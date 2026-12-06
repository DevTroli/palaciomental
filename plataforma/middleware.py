from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponseForbidden, HttpResponseNotFound
from django.urls import resolve, Resolver404
from django.shortcuts import redirect, render
from .models import MembroOrganizacao, Organizacao, DominioOrganizacao
from .validators import CORES_SEMANTICAS
from .health import HEALTH_PATHS


class TenantResolutionMiddleware:
    """Resolve o tenant pelo host sem permitir fallback silencioso entre organizações."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.base_domain = settings.PALACIO_BASE_DOMAIN.lower().strip(".")
        self.reserved_hosts = set(getattr(settings, "TENANT_RESERVED_HOSTS", ()))
        self.dev_cookie_name = "pm_dev_tenant"
        self.dev_query_param = getattr(settings, "DEV_TENANT_QUERY_PARAM", "tenant")

    def __call__(self, request):
        if request.path in HEALTH_PATHS:
            return self.get_response(request)
        hostname = self._hostname(request)
        dev_organizacao = self._resolve_development_tenant(request)
        organizacao = dev_organizacao or self._resolve_organization(hostname)
        is_dev_tenant = dev_organizacao is not None

        if organizacao is None:
            if self._is_tenant_host(hostname):
                return HttpResponseNotFound("Ambiente institucional não encontrado.")
            return self.get_response(request)

        request.organizacao = organizacao
        request.tenant = organizacao
        # Uma rota inexistente não deve virar um fluxo de autenticação.
        try:
            resolve(request.path_info)
        except Resolver404:
            return self.get_response(request)

        if self._is_public_auth_path(request.path):
            return self._finish(request, self.get_response(request), is_dev_tenant)

        if not request.user.is_authenticated:
            return self._finish(request, redirect_to_login(request.get_full_path(), settings.LOGIN_URL), is_dev_tenant)

        from . import rls
        # O acesso ao tenant é decidido antes do middleware RLS das views.
        # Limita esta consulta à organização já resolvida pelo domínio.
        with rls.rls_context(rls.MODE_TENANT, organizacao.pk, user_id=request.user.pk):
            affiliation = MembroOrganizacao.objects.filter(
                organizacao=organizacao,
                usuario=request.user,
                status=MembroOrganizacao.STATUS_ATIVA,
            ).first()
        if affiliation is None:
            return self._finish(
                request,
                render(
                    request,
                    "institutional/access_denied.html",
                    {
                        "organizacao": organizacao,
                        "identidade": getattr(organizacao, "identidade", None),
                        "titulo": "Acesso restrito",
                        "mensagem": "Sua conta não possui afiliação ativa neste ambiente institucional.",
                        "tenant_primary_color": CORES_SEMANTICAS.get(getattr(getattr(organizacao, "identidade", None), "cor_primaria", ""), CORES_SEMANTICAS["roxo-institucional"]),
                        "tenant_accent_color": CORES_SEMANTICAS.get(getattr(getattr(organizacao, "identidade", None), "cor_destaque", ""), CORES_SEMANTICAS["verde-institucional"]),
                        "tenant_background_color": CORES_SEMANTICAS.get(getattr(getattr(organizacao, "identidade", None), "cor_fundo", ""), CORES_SEMANTICAS["bege-claro"]),
                        "global_home_url": self._global_home_url(request),
                    },
                    status=403,
                ),
                is_dev_tenant,
            )

        request.membro_organizacao = affiliation
        return self._finish(request, self.get_response(request), is_dev_tenant)

    def _global_home_url(self, request):
        hostname = self._hostname(request)
        if hostname.endswith(".app.github.dev"):
            return f"{request.scheme}://{hostname}/"
        public_url = getattr(settings, "PUBLIC_APP_URL", "").strip().rstrip("/")
        if public_url and "localhost" not in public_url:
            return f"{public_url}/"
        return f"{request.scheme}://{settings.PALACIO_BASE_DOMAIN}/"

    def _hostname(self, request):
        return request.get_host().split(":", 1)[0].lower().rstrip(".")

    def _resolve_organization(self, hostname):
        if self._is_reserved_host(hostname) or hostname == self.base_domain:
            return None
        return (
            Organizacao.objects.filter(
                status=Organizacao.STATUS_ATIVA,
                dominios__hostname=hostname,
                dominios__status_verificacao="ativo",
            )
            .distinct()
            .first()
        )

    def _resolve_development_tenant(self, request):
        """Permite testar um tenant no Codespaces sem simular DNS de produção."""
        if not settings.DEBUG:
            return None
        slug = (request.GET.get(self.dev_query_param) or request.COOKIES.get(self.dev_cookie_name) or "").strip().lower()
        if not slug:
            return None
        return Organizacao.objects.filter(slug=slug, status=Organizacao.STATUS_ATIVA).first()

    def _finish(self, request, response, is_dev_tenant):
        if is_dev_tenant and settings.DEBUG:
            slug = request.GET.get(self.dev_query_param) or request.COOKIES.get(self.dev_cookie_name)
            response.set_cookie(self.dev_cookie_name, slug, max_age=86400, httponly=True, samesite="Lax")
        return response

    def _is_tenant_host(self, hostname):
        return hostname.endswith(f".{self.base_domain}") and hostname != self.base_domain

    def _is_reserved_host(self, hostname):
        return hostname in self.reserved_hosts or hostname.split(".", 1)[0] in self.reserved_hosts

    @staticmethod
    def _is_public_auth_path(path):
        if path.startswith(("/entrar/", "/cadastrar/", "/sair/", "/static/", "/favicon", "/convites/grupos/", "/convites/organizacao/")):
            return True
        return False


class RowLevelSecurityMiddleware:
    """Define o escopo de RLS da requisição e o restaura ao terminar.

    Deve ficar depois de TenantResolutionMiddleware e de
    InternalAdminAccessMiddleware: usa ``request.organizacao`` e só concede o
    escopo ``system`` ao Django Admin da equipe interna no host global.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path in HEALTH_PATHS:
            return self.get_response(request)
        from . import rls
        from .admin_access import is_internal_admin

        organizacao = getattr(request, "organizacao", None)
        if organizacao is not None:
            mode, tenant_id = rls.MODE_TENANT, organizacao.pk
        elif request.path.startswith("/admin/") and request.user.is_authenticated and is_internal_admin(request.user):
            mode, tenant_id = rls.MODE_SYSTEM, None
        else:
            mode, tenant_id = rls.MODE_GLOBAL, None

        with rls.rls_context(mode, tenant_id, user_id=request.user.pk if request.user.is_authenticated else None):
            return self.get_response(request)
