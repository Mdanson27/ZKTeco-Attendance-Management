"""GAZ identity is verified server-side against Neon Auth; never trust client claims."""
from fastapi import Header
from .dashboard import subject
OWNER_EMAIL = "automindsafrica@gmail.com"
GAZ_ORG = "6a4f879b-994d-44f6-a3fd-551f7c8dc191"
async def gaz_subject(authorization: str=Header(default="")):
    return await subject(authorization)