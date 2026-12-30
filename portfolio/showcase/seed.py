"""Made-up people, companies and deals for screenshots and the demo video. Runs once on an empty database."""
import os
import random
from datetime import datetime, timedelta, timezone

import app.model_registry  # noqa: F401
from sqlalchemy import func, select

from app.config import start_of_today
from app.database import SessionLocal
from app.models.account import AccountModel
from app.models.appointment import AppointmentModel, AppointmentStatus, CalendarSyncStatus
from app.models.employee import EmployeeModel
from app.models.lead import LeadModel, LeadSource, LeadStatus
from app.models.opportunity import OpportunityModel
from app.models.outbound_email import OutboundEmailModel, OutboundEmailStatus
from app.models.product import ProductModel
from app.models.user import UserModel, UserRole
from app.security.passwords import PasswordHasher

from sqlalchemy import text
from app.database import engine

if engine.url.host != 'demo-db' or engine.url.database != 'crm_showcase' or os.getenv('CRM_SYNTHETIC_ONLY') != 'yes':
    raise RuntimeError('Only run inside the isolated showcase')
with engine.begin() as conn:
    for login, key in [('demo_app','APP_PASS'),('demo_reader','REPORT_PASS')]:
        value = os.environ[key]
        if not value.isalnum() or len(value) < 32:
            raise RuntimeError('Use generated demo credentials')
        if not conn.scalar(text('SELECT 1 FROM pg_roles WHERE rolname=:name'), {'name':login}):
            conn.exec_driver_sql(f"CREATE ROLE {login} LOGIN PASSWORD '{value}'")
    conn.exec_driver_sql('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO demo_app')
    conn.exec_driver_sql('REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM demo_app')
    conn.exec_driver_sql('GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO demo_app')
    conn.exec_driver_sql('GRANT SELECT ON opportunities, employees, products, accounts TO demo_reader')
    conn.exec_driver_sql('ALTER ROLE demo_reader SET default_transaction_read_only = on')

random.seed(7)
db = SessionLocal()
if db.scalar(select(func.count()).select_from(UserModel)):
    raise SystemExit(0)
now, today = datetime.now(timezone.utc), start_of_today()
password = PasswordHasher().hash(os.environ['DEMO_PASSWORD'])


def add(row):
    db.add(row)
    db.flush()
    return row


maya = add(EmployeeModel(name='Maya Collins', role='manager', regional_office='Head office'))
team = [add(EmployeeModel(name=name, role='sales_agent', regional_office=office, manager_id=maya.id)) for name, office in (('Daniel Reyes', 'North'), ('Priya Nair', 'West'), ('Tom Becker', 'South'), ('Lina Haddad', 'East'))]
manager = add(UserModel(email=os.environ['DEMO_EMAIL'], password_hash=password, role=UserRole.SALES_MANAGER, employee_id=maya.id))
add(UserModel(email='admin@example.test', password_hash=password, role=UserRole.ADMIN))
for person in team:
    add(UserModel(email=person.name.split()[0].lower() + '@northwind-demo.example', password_hash=password, role=UserRole.SALES_AGENT, employee_id=person.id))
products = [add(ProductModel(name=name, sales_price=price)) for name, price in (('Starter Plan', 1200), ('Growth Plan', 4800), ('Enterprise Plan', 18500), ('Onboarding Pack', 2500))]
accounts = [add(AccountModel(name=name, sector=sector, office_location=city)) for name, sector, city in (
    ('Brightleaf Foods', 'retail', 'Austin'), ('Harbor & Pine', 'hospitality', 'Seattle'), ('Kestrel Logistics', 'logistics', 'Denver'), ('Lumen Dental Group', 'healthcare', 'Chicago'),
    ('Orchid Interiors', 'design', 'Miami'), ('Summit Fitness Co', 'fitness', 'Boston'), ('Tidewater Marine', 'manufacturing', 'Norfolk'), ('Violet Studio', 'marketing', 'Portland'))]

N, C, Q, D, X = LeadStatus.NEW, LeadStatus.CONTACTED, LeadStatus.QUALIFIED, LeadStatus.DISQUALIFIED, LeadStatus.CONVERTED
leads = {}
for i, (name, company, status, owner, contacted, follow, source, notes) in enumerate((
    ('Victor Lang', 'Lang & Sons Plumbing', D, None, 20, None, 'other', 'No budget this year.'),
    ('Hannah Brooks', 'Tidewater Marine', X, 1, 12, None, 'referral', 'Moved to a deal.'),
    ('Marcus Webb', 'Webb Auto Care', C, None, 6, -1, 'website', 'Asked for a price list.'),
    ('Isabel Moreno', 'Orchid Interiors', Q, 3, 4, 0, 'website', 'Wants to start in January.'),
    ('Owen Park', 'Parkside Clinic', Q, None, 3, 2, 'email', 'Needs three users to start.'),
    ('Chloe Bennett', 'Violet Studio', Q, 1, 3, 0, 'referral', 'Interested in the Growth Plan.'),
    ('Samuel Ortiz', 'Kestrel Logistics', Q, 0, 2, 1, 'website', 'Comparing two vendors.'),
    ('Grace Kim', 'Lumen Dental Group', Q, 2, 1, 3, 'referral', 'Asked for a short demo.'),
    ('Ethan Wright', 'Summit Fitness Co', C, 0, 1, 2, 'email', 'Call back after the holidays.'),
    ('Nadia Rahman', 'Brightleaf Foods', Q, 2, 1, 4, 'website', 'Two locations, one contract.'),
    ('Julia Stone', 'Stone Bakery', N, None, None, None, 'website', 'Came from the contact form.'),
    ('Leo Fischer', 'Harbor & Pine', N, None, None, None, 'website', 'Asked about onboarding.'),
), 1):
    first, last = name.lower().split()
    leads[name] = add(LeadModel(full_name=name, company_name=company, email=f'{first}.{last}@example.com', phone=f'+1 555 01{i:02d}', status=status, source=LeadSource(source), notes=notes,
                                assigned_employee_id=None if owner is None else team[owner].id, created_by_user_id=manager.id, created_at=now - timedelta(days=24 - i),
                                last_contacted_at=None if contacted is None else now - timedelta(days=contacted), next_follow_up_at=None if follow is None else today + timedelta(days=follow, hours=9)))

number = 1040
stages = ['Won'] * 26 + ['Lost'] * 14 + ['Engaging'] * 9 + ['Prospecting'] * 7
random.shuffle(stages)
for i, stage in enumerate(stages):
    closed = stage in ('Won', 'Lost')
    product = random.choice(products)
    end = (today - timedelta(days=random.choice((1, 3, 6, 9, 14, 20, 26, 35, 48, 60, 75, 90)))).date() if closed else None
    add(OpportunityModel(external_id=f'D-{number + i}', employee_id=random.choice(team).id, product_id=product.id, account_id=random.choice(accounts).id, deal_stage=stage,
                         engage_date=(end or today.date()) - timedelta(days=random.randint(8, 40)), close_date=end, close_value=None if not closed else 0 if stage == 'Lost' else round(float(product.sales_price) * random.uniform(.85, 1.1), -1)))

S, F, M = AppointmentStatus.SCHEDULED, AppointmentStatus.COMPLETED, AppointmentStatus.NO_SHOW
for name, owner, day, hour, length, status, notes in (
    ('Chloe Bennett', 1, 0, 10, 30, S, 'Growth Plan walkthrough'), ('Samuel Ortiz', 0, 0, 13, 45, S, 'Answer security questions'), ('Isabel Moreno', 3, 0, 16, 30, S, 'Agree on the start date'),
    ('Grace Kim', 2, 1, 11, 30, S, 'Short demo for the front desk team'), ('Nadia Rahman', 2, 2, 12, 60, S, 'Contract for two locations'), ('Samuel Ortiz', 0, -1, 15, 30, S, 'First call'),
    ('Nadia Rahman', 2, -4, 12, 30, F, 'Discovery call'), ('Hannah Brooks', 1, -9, 14, 45, F, 'Final offer'), ('Isabel Moreno', 3, -6, 10, 30, M, 'Intro call')):
    start = today + timedelta(days=day, hours=hour)
    row = add(AppointmentModel(lead_id=leads[name].id, employee_id=team[owner].id, scheduled_start=start, scheduled_end=start + timedelta(minutes=length), status=status, notes=notes, created_by_user_id=manager.id,
                               calendar_sync_status=CalendarSyncStatus.SYNCED, calendar_sync_operation='create'))
    row.google_event_id = f'demo{row.id}'

W, T, R = OutboundEmailStatus.PENDING_APPROVAL, OutboundEmailStatus.SENT, OutboundEmailStatus.REJECTED
for name, days, status, subject, body in (
    ('Hannah Brooks', 11, T, 'Your offer', 'Hi Hannah,\n\nThank you for your time today. The offer is attached to your account.\n\nBest regards,\nPriya'),
    ('Marcus Webb', 6, R, 'Checking in', 'Hi Marcus,\n\nJust checking in.'),
    ('Nadia Rahman', 1, T, 'Next steps for two locations', 'Hi Nadia,\n\nIt was good to talk. I will prepare one contract that covers both locations.\n\nBest regards,\nTom'),
    ('Marcus Webb', 0, W, 'Do you need anything from us?', 'Hi Marcus,\n\nI wanted to check whether you need anything from us before you decide. If a short call would help, tell me which day suits you.\n\nBest regards,\nMaya Collins'),
    ('Isabel Moreno', 0, W, 'Planning your January start', 'Hi Isabel,\n\nI hope your week is going well. If you would like to go over the start date or the setup, I am happy to help. Is there anything you need from us?\n\nBest regards,\nLina Haddad'),
    ('Chloe Bennett', 0, W, 'Before our call today', 'Hi Chloe,\n\nIs there anything you would like me to prepare before we speak today? Send me your questions and I will have the answers ready.\n\nBest regards,\nPriya Nair')):
    sent = now - timedelta(days=days, minutes=20)
    add(OutboundEmailModel(lead_id=leads[name].id, recipient_email=leads[name].email, subject=subject, body=body, status=status, created_by_user_id=manager.id, created_at=sent, sent_at=sent if status == T else None))
db.commit()
print('demo data ready')
