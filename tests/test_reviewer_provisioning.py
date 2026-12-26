import pytest

from bd_master.auth.entra import ReviewerAuthorizationError
from bd_master.auth.provisioning import provision_reviewer, revoke_reviewer


@pytest.mark.parametrize("legacy_entrypoint", [provision_reviewer, revoke_reviewer])
def test_legacy_caller_supplied_maker_identity_entrypoints_are_disabled(legacy_entrypoint):
    with pytest.raises(ReviewerAuthorizationError, match="persisted maker request"):
        legacy_entrypoint(
            object(), object(), maker_principal_id=("issuer", "maker"),
            target_subject="target", idempotency_key="legacy-request-key-0001",
        )
