"""INSERT ... ON CONFLICT upserts in the Module 1 repository."""
from backend.app.core.models import Asset, Product, UnverifiedUrl
from backend.app.modules.intelligence import repository as repo


def test_upsert_asset_is_idempotent_and_keeps_name(db_session):
    first = repo.upsert_asset("https://upsert.test", name="Upsert Store", session=db_session)
    second = repo.upsert_asset("https://upsert.test", monitor_enabled=0, session=db_session)
    assert first["id"] == second["id"]
    assert second["name"] == "Upsert Store"  # name=None never overwrites
    assert second["monitor_enabled"] is False
    assert db_session.query(Asset).filter_by(url="https://upsert.test").count() == 1


def test_upsert_asset_derives_name_on_insert(db_session):
    asset = repo.upsert_asset("https://www.derived-name.test/shop", session=db_session)
    assert asset["name"]


def test_upsert_unverified_updates_reason(db_session):
    asset = repo.upsert_asset("https://unv.test", session=db_session)
    repo.upsert_unverified_url(asset["id"], "https://unv.test/p/1", reason="timeout", session=db_session)
    repo.upsert_unverified_url(asset["id"], "https://unv.test/p/1", reason="no price", session=db_session)
    rows = db_session.query(UnverifiedUrl).filter_by(asset_id=asset["id"]).all()
    assert [r.reason for r in rows] == ["no price"]


def test_upsert_product_updates_existing_row(db_session):
    asset = repo.upsert_asset("https://prod.test", session=db_session)
    url = "https://prod.test/p/shoe"
    payload = {"product_url": url, "product_name": "Shoe", "price": 10.0, "currency": "USD", "stock_status": "in stock"}
    a = repo.upsert_product(asset["id"], payload, session=db_session)
    b = repo.upsert_product(asset["id"], {**payload, "price": 12.0}, session=db_session)
    assert a["id"] == b["id"]
    assert b["price"] == 12.0
    assert db_session.query(Product).filter_by(asset_id=asset["id"]).count() == 1
