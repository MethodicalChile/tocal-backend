"""Caché de permisos por request. Se vacía al escribir en roles o permisos; fuera de un request no guarda nada."""
from contextvars import ContextVar

from django.db.models.signals import post_delete, post_save

_cache: ContextVar[dict | None] = ContextVar("tocal_permisos_request", default=None)

_SIN_VALOR = object()


def memo(key, compute):
    """Devuelve compute() guardado bajo key si hay un request activo; si no, lo calcula cada vez."""
    store = _cache.get()
    if store is None:
        return compute()
    value = store.get(key, _SIN_VALOR)
    if value is _SIN_VALOR:
        value = store[key] = compute()
    return value


def clear():
    store = _cache.get()
    if store is not None:
        store.clear()


class PermissionCacheMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _cache.set({})
        try:
            return self.get_response(request)
        finally:
            _cache.reset(token)


def _invalidar(sender, **kwargs):
    if sender._meta.app_label == "authorization" and sender.__name__ != "RegistroAuditoria":
        clear()


post_save.connect(_invalidar, dispatch_uid="tocal_permisos_request_save")
post_delete.connect(_invalidar, dispatch_uid="tocal_permisos_request_delete")
