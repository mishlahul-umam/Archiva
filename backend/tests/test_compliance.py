"""GET /compliance/stats is for SuperAdmin only: every other role is refused with 403, not a server error."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from models import UserRole
from routers import compliance


@pytest.mark.parametrize("role", [role for role in UserRole if role is not UserRole.SUPERADMIN])
def test_roles_other_than_superadmin_are_refused(role):
    with pytest.raises(HTTPException) as refused:
        asyncio.run(compliance.get_compliance_stats(current_user=SimpleNamespace(role=role), db=None))
    assert refused.value.status_code == 403
