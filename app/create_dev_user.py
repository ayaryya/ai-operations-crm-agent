from getpass import getpass
from sqlalchemy import select
from app.database import SessionLocal
from app.models.employee import EmployeeModel
from app.models.user import UserRole
from app.repositories.user_repository import (
    UserRepository,
)
from app.security.passwords import (
    PasswordHasher,
)


def main():
    email = input("Email: ").strip().lower()
    password = getpass("Password: ")
    role_text = (
        input("Role [admin/sales_manager/sales_agent/employee]: ").strip().lower()
    )

    if not email:
        raise ValueError("Email cannot be empty.")

    if not password:
        raise ValueError("Password cannot be empty.")

    try:
        role = UserRole(role_text)

    except ValueError as exc:
        raise ValueError("Invalid user role.") from exc

    db = SessionLocal()

    try:
        repository = UserRepository(db)
        existing_user = repository.get_by_email(email)
        if existing_user is not None:
            print("A user with this email already exists.")
            return

        employee_id = None

        if role in {
            UserRole.SALES_AGENT,
            UserRole.SALES_MANAGER,
        }:
            employee_name = input("Employee name to link: ").strip()
            if employee_name:
                statement = select(EmployeeModel).where(
                    EmployeeModel.name.ilike(employee_name)
                )

                employee = db.scalar(statement)

                if employee is None:
                    print("Employee not found.")
                    return

                employee_id = employee.id

        password_hasher = PasswordHasher()
        password_hash = password_hasher.hash(password)

        user = repository.create(
            email=email,
            password_hash=password_hash,
            role=role,
            employee_id=employee_id,
        )

        print("\nUser created successfully.")
        print(f"ID: {user.id}")
        print(f"Email: {user.email}")
        print(f"Role: {user.role.value}")
        print(f"Employee ID: {user.employee_id}")

    finally:
        db.close()


if __name__ == "__main__":
    main()
