from .services import permissions


def roles(request):
    u = request.user
    if not u.is_authenticated:
        return {}
    return {"role": permissions.role_of(u), "can_write": permissions.can_write(u), "can_delete": permissions.can_delete(u)}
