from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from backend.app.auth import get_current_user
from backend.app.db.models import User
from backend.app.db.session import get_db


DbSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]