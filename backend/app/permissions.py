from fastapi import Depends, HTTPException
from app.auth import current_identity

PERMISSIONS = {
    "admin": frozenset({"organization:read", "modules:read", "modules:write", "members:read", "members:write", "artists:read", "artists:write", "works:read", "works:write", "licenses:read", "licenses:write", "licenses:approve", "billing:read", "billing:write", "distribution:read", "distribution:write", "payout:create", "payout:review", "field:read", "field:write", "field:mission", "field:device", "field:sign", "field:resolve", "media:read", "media:write", "media:review", "media:sources", "media:forecast", "media:corpus", "analytics:read", "dw:read", "dw:run", "exchange:read", "exchange:write", "interop:admin", "security:read", "security:write", "security:admin", "ops:read", "ops:write", "commerce:read", "commerce:write", "commerce:admin", "documents:read", "documents:write", "documents:archive","documents:admin","legal:read","legal:write","legal:decide","rights:read","rights:write","rights:decide","finance:read","finance:write","finance:close","finance:reconcile","payments:read","payments:write","payments:execute","payments:reconcile"}),
    "manager": frozenset({"organization:read", "modules:read", "artists:read", "artists:write", "works:read", "works:write", "licenses:read", "licenses:write", "billing:read", "distribution:read", "payout:create", "field:read", "field:write", "field:mission", "field:device", "field:sign", "field:resolve", "media:read", "media:write", "media:review", "media:sources", "media:forecast", "media:corpus", "analytics:read", "dw:read", "dw:run", "exchange:read", "exchange:write", "interop:admin", "security:read", "security:write", "ops:read", "ops:write", "commerce:read", "commerce:write", "documents:read", "documents:write","documents:admin","legal:read","legal:write","rights:read","rights:write","finance:read","finance:write","finance:close","finance:reconcile","payments:read","payments:write","payments:execute","payments:reconcile"}),
    "auditor": frozenset({"organization:read", "modules:read", "artists:read", "works:read", "licenses:read", "billing:read", "distribution:read", "payout:review", "field:read", "media:read", "analytics:read", "dw:read", "exchange:read", "security:read", "ops:read", "commerce:read", "documents:read","legal:read","rights:read","finance:read","finance:reconcile","payments:read","payments:reconcile"}),
    "agent": frozenset({"organization:read", "field:read", "field:write", "field:mission", "field:device", "field:sign"}),
    "artist": frozenset({"organization:read"}),
}

def require_permission(permission: str):
    def check(identity=Depends(current_identity)):
        if identity["role"] == "admin" and not identity.get("mfa_enabled", False):
            raise HTTPException(status_code=403, detail="MFA enrollment required")
        if permission not in PERMISSIONS.get(identity["role"], frozenset()):
            raise HTTPException(status_code=403, detail="Permission denied")
        return identity
    return check
