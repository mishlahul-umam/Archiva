from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from datetime import timedelta
from typing import Optional, List

# Backport for Python < 3.9
try:
    from typing import Annotated
except ImportError:
    from typing_extensions import Annotated

from database import get_db
from models import User
from schemas import Token, UserResponse, UserCreate, UserUpdate
from auth import verify_password, create_access_token, get_password_hash, ACCESS_TOKEN_EXPIRE_MINUTES, SECRET_KEY, ALGORITHM
from jose import JWTError, jwt
from services.audit_service import log_action

router = APIRouter(tags=["Authentication"])

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")

async def get_current_user(token: Annotated[str, Depends(oauth2_scheme)], db: AsyncSession = Depends(get_db)):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        raise credentials_exception

    # The id and not "sub": a username can change and be taken by someone else, an id is never reused.
    # type() and not isinstance(): True is an int too, and equal to 1.
    user_id = payload.get("id")
    if type(user_id) is not int:
        raise credentials_exception

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalars().first()
    if user is None or not user.is_active:
        raise credentials_exception
    return user

@router.post("/token", response_model=Token)
async def login_for_access_token(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(User).where(User.username == form_data.username))
    user = result.scalars().first()
    
    if not user or not verify_password(form_data.password, user.hashed_password):
        # We can't log failed attempts easily without a user_id, 
        # unless we log against a "System" user or try to find user by username.
        # For now, let's skip failed login logging or log by username if found.
        if user:
             await log_action(db, user.id, "LOGIN_FAILED", "Incorrect password")
             await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Checked after the password, so that the state is not revealed to someone who does not know it
    if not user.is_active:
        raise HTTPException(status_code=403, detail="User is inactive")
    
    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": user.username, "role": user.role, "id": user.id}, expires_delta=access_token_expires
    )
    
    await log_action(db, user.id, "LOGIN", "User logged in successfully")
    await db.commit()
    
    return {"access_token": access_token, "token_type": "bearer"}

async def email_is_taken(db: AsyncSession, email: str) -> bool:
    """The email column is unique, so a second user with the same email would fail at commit."""
    return await db.scalar(select(User.id).where(User.email == email)) is not None

@router.post("/users", response_model=UserResponse)
async def create_user(
    user: UserCreate, 
    current_user: User = Depends(get_current_user), # Require auth
    db: AsyncSession = Depends(get_db)
):
    # Only SuperAdmin and Admin can create users
    if current_user.role not in ["SuperAdmin", "Admin"]:
        raise HTTPException(status_code=403, detail="Not authorized to create users")

    # Admin cannot create SuperAdmin
    if current_user.role == "Admin" and user.role == "SuperAdmin":
        raise HTTPException(status_code=403, detail="Admins cannot create Super Admins")

    result = await db.execute(select(User).where(User.username == user.username))
    db_user = result.scalars().first()
    if db_user:
        raise HTTPException(status_code=400, detail="Username already registered")
    if await email_is_taken(db, user.email):
        raise HTTPException(status_code=400, detail="Email already registered")

    hashed_password = get_password_hash(user.password)
    new_user = User(
        username=user.username,
        email=user.email,
        first_name=user.first_name,
        last_name=user.last_name,
        hashed_password=hashed_password,
        role=user.role.value
    )
    db.add(new_user)
    await log_action(db, current_user.id, "CREATE_USER", f"Created user {user.username}")
    await db.commit()
    await db.refresh(new_user)
    return new_user

@router.get("/users/me", response_model=UserResponse)
async def read_users_me(current_user: Annotated[User, Depends(get_current_user)]):
    return current_user

@router.get("/users", response_model=List[UserResponse])
async def list_users(
    skip: int = 0,
    limit: int = 100,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    if current_user.role not in ["SuperAdmin", "Admin"]:
        raise HTTPException(status_code=403, detail="Not authorized to list users")

    result = await db.execute(select(User).order_by(User.id.asc()).offset(skip).limit(limit))
    users = result.scalars().all()
    return users

async def deactivate(db: AsyncSession, current_user: User, user_id: int):
    """DELETE and PUT with is_active false both come here, so that their rules cannot drift apart.
    The row is kept: the documents, cabinets and audit entries of the user refer to it."""
    if current_user.role not in ["SuperAdmin", "Admin"]:
        raise HTTPException(status_code=403, detail="Not authorized to deactivate users")

    if current_user.id == user_id:
        raise HTTPException(status_code=400, detail="Cannot deactivate yourself")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # Admin cannot deactivate SuperAdmin
    if current_user.role == "Admin" and user.role == "SuperAdmin":
        raise HTTPException(status_code=403, detail="Admins cannot deactivate Super Admins")

    if user.is_active:
        user.is_active = False
        await log_action(db, current_user.id, "DEACTIVATE_USER", f"Deactivated user {user.username}")

@router.put("/users/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: int,
    user_update: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    # Only Admin can update other users, or user can update themselves
    if current_user.role not in ["SuperAdmin", "Admin"] and current_user.id != user_id:
         raise HTTPException(status_code=403, detail="Not authorized to update this user")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # Admin cannot update SuperAdmin
    if current_user.role == "Admin" and user.role == "SuperAdmin":
        raise HTTPException(status_code=403, detail="Admins cannot update Super Admins")

    # Checked before any field is changed. Sending the current role again is not a change.
    if user_update.role and user_update.role != user.role:
        if current_user.id == user_id:
            raise HTTPException(status_code=403, detail="Cannot change your own role")
        if current_user.role == "Admin" and user_update.role == "SuperAdmin":
            raise HTTPException(status_code=403, detail="Admins cannot assign the Super Admin role")

    if user_update.is_active is False:
        # 403 as for the role. DELETE keeps its 400 for this.
        if current_user.id == user_id:
            raise HTTPException(status_code=403, detail="Cannot deactivate yourself")
        await deactivate(db, current_user, user_id)
    elif user_update.is_active and not user.is_active:
        user.is_active = True
        await log_action(db, current_user.id, "REACTIVATE_USER", f"Reactivated user {user.username}")

    # Handle username update
    if user_update.username and user_update.username != user.username:
        # Check uniqueness
        result_existing = await db.execute(select(User).where(User.username == user_update.username))
        existing_user = result_existing.scalars().first()
        if existing_user:
             raise HTTPException(status_code=400, detail="Username already taken")
        user.username = user_update.username

    if user_update.email and user_update.email != user.email:
        if await email_is_taken(db, user_update.email):
            raise HTTPException(status_code=400, detail="Email already registered")
        user.email = user_update.email
    if user_update.first_name:
        user.first_name = user_update.first_name
    if user_update.last_name:
        user.last_name = user_update.last_name
    if user_update.password:
        user.hashed_password = get_password_hash(user_update.password)
    if user_update.role:
        user.role = user_update.role.value
    
    # Changing is_active has its own audit entries
    if user_update.model_fields_set != {"is_active"}:
        await log_action(db, current_user.id, "UPDATE_USER", f"Updated user {user_id} ({user.username})")
    await db.commit()
    await db.refresh(user)
    return user

@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_user(
    user_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    await deactivate(db, current_user, user_id)
    await db.commit()
    return None
