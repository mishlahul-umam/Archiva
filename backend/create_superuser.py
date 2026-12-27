import asyncio
from getpass import getpass
from email_validator import validate_email
from database import AsyncSessionLocal
from models import User
from auth import get_password_hash
from sqlalchemy.future import select

MIN_PASSWORD_LENGTH = 8

# The checks return the value to store. They raise ValueError with the reason if it is refused
# (EmailNotValidError is a ValueError too).

def check_username(username):
    username = username.strip()
    if not username:
        raise ValueError("The username is empty.")
    return username

def check_email(email):
    """Same rules and same normalized form as EmailStr, which the API uses for new users."""
    return validate_email(email.strip(), check_deliverability=False).normalized

def check_password(password, repeated):
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"The password needs at least {MIN_PASSWORD_LENGTH} characters.")
    if password != repeated:
        raise ValueError("The two passwords are different.")
    return password

async def find_duplicate(session, username, email):
    """Return "username" or "email" if another user has it (both columns are unique), or None."""
    for column, value in ((User.username, username), (User.email, email)):
        if await session.scalar(select(User.id).where(column == value)) is not None:
            return column.key
    return None

def ask(read):
    """Repeat the question until the answer is accepted."""
    while True:
        try:
            return read()
        except ValueError as error:
            print(f"Error: {error}")

async def create_superuser():
    async with AsyncSessionLocal() as session:
        username = ask(lambda: check_username(input("Enter Superuser Username: ")))
        email = ask(lambda: check_email(input("Enter Superuser Email: ")))
        password = ask(lambda: check_password(
            getpass("Enter Superuser Password: "), getpass("Repeat Superuser Password: ")
        ))
        
        duplicate = await find_duplicate(session, username, email)
        if duplicate:
            print(f"Error: {duplicate.capitalize()} already exists.")
            return

        hashed_password = get_password_hash(password)
        
        new_user = User(
            username=username,
            email=email,
            hashed_password=hashed_password,
            role="SuperAdmin",
            is_active=True
        )
        
        session.add(new_user)
        await session.commit()
        print(f"Superuser '{username}' created successfully!")

if __name__ == "__main__":
    asyncio.run(create_superuser())
