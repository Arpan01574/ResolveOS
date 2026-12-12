from uuid import UUID

import pytest

from resolveos.memory.core import WorkingMemory
from resolveos.memory.store import Store


@pytest.fixture
def stores(ctx, issue):
    def scoped(name="admin"):
        org = ctx.other if name == "outside" else ctx.org
        return Store(ctx.db, org.id, ctx.users[name].id, UUID(issue.split("/")[-1]))

    return scoped


@pytest.fixture
async def core(stores):
    service = WorkingMemory(stores())
    await service.initialize()
    return service
