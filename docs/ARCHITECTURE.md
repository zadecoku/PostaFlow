# Architecture

PostaFlow uses a Flask application factory, SQLAlchemy models, Flask-Login, CSRF protection, Flask-Migrate, and Blueprint-based feature modules.

## Tenant isolation
Every tenant-owned record includes `business_id`. Routes call `current_business()` and retrieve objects only after confirming the object belongs to the current business. Customer and product search is scoped before SQL execution.

## Money
Monetary values use SQLAlchemy `Numeric(12, 2)` and Python `Decimal`. Historical order item prices and costs are snapshots.

## Inventory
Order creation and status transitions use a transaction; stock is prevented from becoming negative. Confirmed returns restore each order item's stock exactly once.
