"""Register the discussion add-on and publish its initial pricing."""

from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4

from alembic import op
import sqlalchemy as sa

from app.access_service import DISCUSSION_ACCESS
from app.managed_documents import document_hash
from app.models import ManagedDocumentVersion, PriceEntry, PricingVersion, Product, ProductAccessRule, Resource
from app.product_catalog_service import DISCUSSION_PRODUCT_COPY

revision = "20261203_0056"
down_revision = "20261128_0055"
branch_labels = None
depends_on = None

AUTHOR = f"migration:{revision}"
PRODUCT = "MASTERCLASS_DISCUSSION"


def register_product(connection):
    resources, products, rules = (Resource.__table__, Product.__table__, ProductAccessRule.__table__)
    resource_id, product_id = uuid4(), uuid4()
    name = DISCUSSION_PRODUCT_COPY["fullName"]
    connection.execute(resources.insert().values(id=resource_id, code=DISCUSSION_ACCESS, name=name, status="active"))
    connection.execute(products.insert().values(id=product_id, code=PRODUCT, name=name, status="active"))
    connection.execute(rules.insert().values(id=uuid4(), product_id=product_id, resource_id=resource_id))


def publish_copy(connection):
    documents = ManagedDocumentVersion.__table__
    key = sa.and_(documents.c.document_type == "product-catalog", documents.c.document_key == "core")
    current = connection.execute(sa.select(documents).where(key, documents.c.is_active.is_(True)).with_for_update()).mappings().one_or_none()
    if current is None:
        return
    data = deepcopy(current["payload"])
    if not any(item["code"] == "discussion" for item in data["products"]):
        data["products"].append(deepcopy(DISCUSSION_PRODUCT_COPY))
    for tariff in data["tariffs"]:
        if tariff["code"] == "MASTERCLASS_RECIPES":
            tariff.update(name="С обсуждениями", descriptor="Мастер-класс, Система рецептов и 30 дней ответов Сергея на ваши вопросы по материалам.")
        if tariff["code"] in {"MASTERCLASS_RECIPES", "MASTERCLASS_CONSULT"} and "discussion" not in tariff["products"]:
            tariff["products"].append("discussion")
    number = connection.scalar(sa.select(sa.func.max(documents.c.version_no)).where(key)) + 1
    connection.execute(documents.update().where(documents.c.id == current["id"]).values(is_active=False))
    connection.execute(documents.insert().values(
        id=uuid4(), document_type="product-catalog", document_key="core",
        schema_version=current["schema_version"], version_no=number, payload=data,
        content_hash=document_hash(data), created_by=AUTHOR, is_active=True,
    ))


def publish_prices(connection):
    versions, entries = PricingVersion.__table__, PriceEntry.__table__
    if connection.scalar(sa.select(versions.c.id).where(versions.c.status == "draft").limit(1)) is not None:
        raise RuntimeError("Resolve the existing pricing draft before releasing discussions")
    current = connection.execute(sa.select(versions).where(versions.c.status == "active").with_for_update()).mappings().one_or_none()
    if current is None:
        return
    number = connection.scalar(sa.select(sa.func.max(versions.c.version_number))) + 1
    now, version_id = datetime.now(timezone.utc), uuid4()
    connection.execute(versions.update().where(versions.c.id == current["id"]).values(status="archived"))
    connection.execute(versions.insert().values(
        id=version_id, version_number=number, name=current["name"], status="active",
        created_by=AUTHOR, activated_by=AUTHOR, activated_at=now, effective_from=now,
    ))
    existing = connection.execute(sa.select(entries).where(entries.c.version_id == current["id"])).mappings()
    rows = []
    for source in existing:
        row = dict(source)
        row.update(id=uuid4(), version_id=version_id, created_at=now)
        if row["code"] in {"site.masterclass.recipes", "site.masterclass.consult"}:
            row["resource_codes"] = [*row["resource_codes"], DISCUSSION_ACCESS]
        if row["code"] == "site.masterclass.recipes":
            row["name"] = "С обсуждениями"
            row["sale_amount"] = 11800
            row["metadata_json"] = {key: value for key, value in (row["metadata_json"] or {}).items() if key != "group_start_date"}
        rows.append(row)
    if rows:
        connection.execute(entries.insert(), rows)
    connection.execute(entries.insert().values(
        id=uuid4(), version_id=version_id, code="product.discussion", section="products",
        name=DISCUSSION_PRODUCT_COPY["fullName"], product_code=PRODUCT,
        resource_codes=[DISCUSSION_ACCESS], sale_amount=2900, regular_amount=2900,
        currency="RUB", enabled=True, sort_order=45, metadata_json={},
    ))


def upgrade():
    connection = op.get_bind()
    register_product(connection)
    publish_copy(connection)
    publish_prices(connection)


def downgrade():
    raise RuntimeError("Do not remove published discussion resources or purchase history")
