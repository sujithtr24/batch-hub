from rest_framework.permissions import SAFE_METHODS, BasePermission

MANAGER_ROLES = {"tech_head", "lead"}


def role_of(user):
    if not user or not user.is_authenticated:
        return None
    if user.is_superuser:
        return "tech_head"
    profile = getattr(user, "profile", None)
    return profile.role if profile else "faculty"


def is_manager(user):
    """Technical Head and Faculty Operational Lead (and superusers) manage batches, people and holidays."""
    return role_of(user) in MANAGER_ROLES


def can_work_in(user, batch):
    """Managers can work in any batch; a faculty only in their own."""
    return is_manager(user) or (batch.faculty_id is not None and batch.faculty_id == user.id)


class ManagerWritesOnly(BasePermission):
    """Anyone signed in may read; only managers may create/change/delete."""

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        return request.method in SAFE_METHODS or is_manager(request.user)
