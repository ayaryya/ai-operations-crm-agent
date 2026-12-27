import csv
from datetime import date
from decimal import Decimal
from pathlib import Path
from sqlalchemy import func, select
from app.database import SessionLocal
from app.models.account import AccountModel
from app.models.employee import EmployeeModel
from app.models.product import ProductModel
from app.models.opportunity import OpportunityModel

BASE_DIR = Path(__file__).resolve().parent.parent
RAW_DATA_DIR = BASE_DIR / "data" / "raw"


def clean_text(value: str | None) -> str | None:
    if value is None:
        return None

    value = value.strip()

    if not value:
        return None

    return value


PRODUCT_NAME_ALIASES = {
    "GTXPro": "GTX Pro",
}
SECTOR_ALIASES = {
    "technolgy": "technology",
}
VALID_DEAL_STAGES = {
    "Prospecting",
    "Engaging",
    "Won",
    "Lost",
}


def normalize_product_name(
    value: str | None,
) -> str | None:
    value = clean_text(value)
    if value is None:
        return None
    return PRODUCT_NAME_ALIASES.get(
        value,
        value,
    )


def normalize_sector(value: str | None) -> str | None:
    value = clean_text(value)
    if value is None:
        return None
    return SECTOR_ALIASES.get(value, value)


def parse_int(value: str | None) -> int | None:
    value = clean_text(value)
    if value is None:
        return None
    return int(value.replace(",", ""))


def parse_decimal(value: str | None) -> Decimal | None:
    value = clean_text(value)
    if value is None:
        return None

    cleaned = value.replace(",", "").replace("$", "")
    return Decimal(cleaned)


def parse_date(value: str | None) -> date | None:
    value = clean_text(value)
    if value is None:
        return None
    return date.fromisoformat(value)


def read_csv(filename: str) -> list[dict[str, str]]:
    path = RAW_DATA_DIR / filename
    with path.open(
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as file:
        return list(csv.DictReader(file))


# Safety
def ensure_core_tables_are_empty(db) -> None:
    models = (
        AccountModel,
        EmployeeModel,
        ProductModel,
        OpportunityModel,
    )
    for model in models:
        count = db.scalar(select(func.count()).select_from(model))
        if count:
            raise RuntimeError(
                f"Import aborted: table "
                f"{model.__tablename__!r} "
                f"already contains {count} row(s)."
            )


def import_accounts(db) -> int:
    rows = read_csv("accounts.csv")
    accounts_by_name: dict[str, AccountModel] = {}

    # First pass: Create companies without parent relationships.
    for row in rows:
        name = clean_text(row["account"])
        if name is None:
            raise RuntimeError("Account row has no account name.")

        account = AccountModel(
            name=name,
            sector=normalize_sector(row["sector"]),
            year_established=parse_int(row["year_established"]),
            revenue=parse_decimal(row["revenue"]),
            employee_count=parse_int(row["employees"]),
            office_location=clean_text(row["office_location"]),
            parent_account_id=None,
        )

        db.add(account)
        accounts_by_name[name] = account
    db.flush()

    # Second pass: Connect subsidiaries to parent companies.
    for row in rows:
        company_name = clean_text(row["account"])
        parent_name = clean_text(row["subsidiary_of"])

        if company_name is None or parent_name is None:
            continue

        company = accounts_by_name[company_name]
        parent = accounts_by_name.get(parent_name)
        if parent is None:
            raise RuntimeError(f"Parent account not found: {parent_name!r}")

        company.parent_account_id = parent.id
    return len(rows)


def import_products(db) -> int:
    rows = read_csv("products.csv")
    for row in rows:
        name = clean_text(row["product"])
        if name is None:
            raise RuntimeError("Product row has no product name.")

        price = parse_decimal(row["sales_price"])

        if price is None:
            raise RuntimeError(f"Product {name!r} has no price.")

        db.add(
            ProductModel(
                name=name,
                series=clean_text(row["series"]),
                sales_price=price,
            )
        )

    db.flush()

    return len(rows)


def import_employees(db) -> int:
    rows = read_csv("sales_teams.csv")
    manager_regions: dict[str, str | None] = {}

    # Collect the six managers first.
    for row in rows:
        manager_name = clean_text(row["manager"])
        if manager_name is None:
            raise RuntimeError("Sales team row has no manager.")

        region = clean_text(row["regional_office"])
        existing_region = manager_regions.get(manager_name)
        if (
            existing_region is not None
            and region is not None
            and existing_region != region
        ):
            raise RuntimeError(f"Manager {manager_name!r} appears in multiple regions.")

        manager_regions[manager_name] = region
    managers_by_name: dict[
        str,
        EmployeeModel,
    ] = {}

    # Create managers.
    for manager_name, region in manager_regions.items():
        manager = EmployeeModel(
            name=manager_name,
            role="manager",
            regional_office=region,
            manager_id=None,
            is_active=True,
        )
        db.add(manager)
        managers_by_name[manager_name] = manager
    db.flush()

    # Create sales agents.
    for row in rows:
        agent_name = clean_text(row["sales_agent"])
        manager_name = clean_text(row["manager"])
        if agent_name is None or manager_name is None:
            raise RuntimeError("Invalid sales team row.")

        manager = managers_by_name[manager_name]
        db.add(
            EmployeeModel(
                name=agent_name,
                role="sales_agent",
                regional_office=clean_text(row["regional_office"]),
                manager_id=manager.id,
                is_active=True,
            )
        )
    db.flush()

    return len(rows) + len(manager_regions)


def import_opportunities(db) -> int:
    rows = read_csv("sales_pipeline.csv")
    employees = db.scalars(select(EmployeeModel)).all()
    products = db.scalars(select(ProductModel)).all()
    accounts = db.scalars(select(AccountModel)).all()
    employees_by_name = {employee.name: employee for employee in employees}
    products_by_name = {product.name: product for product in products}
    accounts_by_name = {account.name: account for account in accounts}

    for row in rows:
        external_id = clean_text(row["opportunity_id"])
        employee_name = clean_text(row["sales_agent"])
        product_name = normalize_product_name(row["product"])
        account_name = clean_text(row["account"])
        deal_stage = clean_text(row["deal_stage"])
        if deal_stage not in VALID_DEAL_STAGES:
            raise RuntimeError(
                f"Invalid deal stage for opportunity {external_id!r}: {deal_stage!r}"
            )
        if external_id is None:
            raise RuntimeError("Opportunity has no ID.")

        if employee_name not in employees_by_name:
            raise RuntimeError(f"Unknown employee: {employee_name!r}")

        if product_name not in products_by_name:
            raise RuntimeError(f"Unknown product: {product_name!r}")

        account_id = None

        if account_name is not None:
            account = accounts_by_name.get(account_name)
            if account is None:
                raise RuntimeError(f"Unknown account: {account_name!r}")

            account_id = account.id

        db.add(
            OpportunityModel(
                external_id=external_id,
                employee_id=(employees_by_name[employee_name].id),
                product_id=(products_by_name[product_name].id),
                account_id=account_id,
                deal_stage=deal_stage,
                engage_date=parse_date(row["engage_date"]),
                close_date=parse_date(row["close_date"]),
                close_value=parse_decimal(row["close_value"]),
            )
        )

    return len(rows)


# Main import
def run_import() -> None:
    db = SessionLocal()
    try:
        ensure_core_tables_are_empty(db)
        account_count = import_accounts(db)
        product_count = import_products(db)
        employee_count = import_employees(db)
        opportunity_count = import_opportunities(db)
        db.commit()

        print("CRM_DATA_IMPORT: PASS")
        print(f"Accounts: {account_count}")
        print(f"Products: {product_count}")
        print(f"Employees: {employee_count}")
        print(f"Opportunities: {opportunity_count}")

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


if __name__ == "__main__":
    run_import()
