"""Module 1 change detection: the diff rules (backend/product_changes.py)
and their persistence through upsert_product / reconcile_missing_products
(backend/db.py) against the test database."""
from backend.app.modules.intelligence import repository as db
from backend.app.core.models import Asset, Product, ProductChange
from backend.app.modules.intelligence.changes import diff_product, summarize_counts


def _product(price=100.0, stock="in stock", offers=None, **extra):
    base = {
        "price": price, "currency": "USD", "stock_status": stock,
        "has_discount": False, "discount_percent": None, "original_price": None, "discounted_price": None,
        "offers": offers if offers is not None else [
            {"raw_label": None, "price": price, "compare_at_price": None, "availability_raw": stock, "is_default": True},
        ],
    }
    base.update(extra)
    return base


def _types(changes):
    return [c["change_type"] for c in changes]


# ---- pure diff rules -------------------------------------------------------

def test_no_change_no_events():
    assert diff_product(_product(), _product()) == []


def test_price_change():
    changes = diff_product(_product(100.0), _product(80.0))
    assert _types(changes) == ["price"]
    assert changes[0]["summary"] == "Price USD 100.00 → USD 80.00 (-20.0%)"


def test_sub_cent_float_noise_is_ignored():
    assert diff_product(_product(19.99), _product(19.990000001)) == []


def test_stock_flip_but_not_unknown_noise():
    assert _types(diff_product(_product(stock="in stock"), _product(stock="out of stock"))) == ["stock"]
    assert diff_product(_product(stock="in stock"), _product(stock="unknown")) == []


def test_sale_start_and_end():
    on_sale = _product(has_discount=True, discount_percent=25.0, original_price=100.0, discounted_price=75.0)
    started = diff_product(_product(), on_sale)
    assert _types(started) == ["discount"]
    assert started[0]["summary"] == "Sale started: 25% off (USD 100.00 → USD 75.00)"
    assert diff_product(on_sale, _product())[0]["summary"] == "Sale ended (was 25% off)"


def test_variant_changes_rolled_into_one_event():
    def offers(m_price, l_stock, extra=()):
        return [
            {"raw_label": "S", "price": 100.0, "availability_raw": "in stock", "is_default": True},
            {"raw_label": "M", "price": m_price, "availability_raw": "in stock"},
            {"raw_label": "L", "price": 100.0, "availability_raw": l_stock},
            *extra,
        ]
    old = _product(offers=offers(100.0, "in stock", [{"raw_label": "XL", "price": 110.0, "availability_raw": "in stock"}]))
    new = _product(offers=offers(90.0, "out of stock"))
    changes = diff_product(old, new)
    assert _types(changes) == ["variants"]
    assert changes[0]["summary"] == "Variants: 1 price change, 1 sold out, 1 removed"
    assert {d["label"] for d in changes[0]["new_value"]["changes"]} == {"M", "L", "XL"}


def test_default_offer_price_not_double_reported():
    old = _product(offers=[{"raw_label": "S", "price": 100.0, "is_default": True}, {"raw_label": "M", "price": 100.0}])
    new = _product(price=90.0, offers=[{"raw_label": "S", "price": 90.0, "is_default": True}, {"raw_label": "M", "price": 100.0}])
    assert _types(diff_product(old, new)) == ["price"]


def test_summarize_counts():
    changes = [
        {"change_type": "price"}, {"change_type": "price"},
        {"change_type": "stock", "new_value": {"stock_status": "out of stock"}},
        {"change_type": "delisted"},
    ]
    assert summarize_counts(changes) == "2 price changes, 1 out of stock, 1 delisted"


# ---- persistence -----------------------------------------------------------

def _asset(db_session):
    asset = Asset(name="Test Store", url="https://store.test")
    db_session.add(asset)
    db_session.flush()
    return asset


def _payload(url, price, stock="in stock"):
    return {"product_url": url, "product_name": url.rsplit("/", 1)[-1], **_product(price, stock)}


def _changes(db_session, asset_id):
    return db_session.query(ProductChange).filter_by(asset_id=asset_id).order_by(ProductChange.id).all()


def test_upsert_records_changes_between_runs(db_session):
    asset = _asset(db_session)
    url = "https://store.test/products/shoe"
    first = db.upsert_product(asset.id, _payload(url, 100.0), run_id="r1", record_new=False, session=db_session)
    assert first["changes"] == []  # baseline run: nothing to compare against, "new" not recorded

    second = db.upsert_product(asset.id, _payload(url, 80.0, "out of stock"), run_id="r2", session=db_session)
    assert second["changes"] == ["Price USD 100.00 → USD 80.00 (-20.0%)", "Out of stock"]
    rows = _changes(db_session, asset.id)
    assert [(r.change_type, r.run_id) for r in rows] == [("price", "r2"), ("stock", "r2")]
    assert second["currency"] == "USD"


def test_new_product_recorded_after_baseline(db_session):
    asset = _asset(db_session)
    saved = db.upsert_product(asset.id, _payload("https://store.test/products/new", 50.0), record_new=True, session=db_session)
    assert saved["changes"] == ["New product listed at USD 50.00"]


def test_trailing_slash_rows_are_rekeyed_not_duplicated(db_session):
    asset = _asset(db_session)
    db.upsert_product(asset.id, _payload("https://store.test/shop/item/", 10.0), session=db_session)
    db.upsert_product(asset.id, _payload("https://store.test/shop/item", 12.0), record_new=True, session=db_session)
    urls = [p.product_url for p in db_session.query(Product).filter_by(asset_id=asset.id)]
    assert urls == ["https://store.test/shop/item"]
    assert [c.change_type for c in _changes(db_session, asset.id)] == ["price"]


def test_reconcile_delists_missing_and_purges_junk(db_session):
    asset = _asset(db_session)
    kept, gone = "https://store.test/products/kept", "https://store.test/products/gone"
    db.upsert_product(asset.id, _payload(kept, 10.0), session=db_session)
    db.upsert_product(asset.id, _payload(gone, 20.0), session=db_session)
    junk = {"product_url": "https://store.test/static/styles.css", "product_name": "Styles.Css", "offers": []}
    db.upsert_product(asset.id, junk, session=db_session)

    result = db.reconcile_missing_products(asset.id, [kept], run_id="r2", session=db_session)
    assert result == {"delisted": 1, "purged": 1, "skipped": None}
    products = {p.product_url: p for p in db_session.query(Product).filter_by(asset_id=asset.id)}
    assert set(products) == {kept, gone}
    assert products[gone].status == "DELISTED" and products[gone].delisted_at is not None
    assert [c.change_type for c in _changes(db_session, asset.id)] == ["delisted"]

    # Seen again later: relisted, back to SUCCESS.
    back = db.upsert_product(asset.id, _payload(gone, 20.0), run_id="r3", session=db_session)
    assert back["changes"] == ["Listed again at USD 20.00"]
    assert back["status"] == "SUCCESS" and back["delisted_at"] is None


def test_reconcile_refuses_mass_delisting(db_session):
    """Discovery that suddenly finds almost nothing (site down, blocked) must
    not delist the whole catalog."""
    asset = _asset(db_session)
    urls = [f"https://store.test/products/p{i}" for i in range(10)]
    for url in urls:
        db.upsert_product(asset.id, _payload(url, 10.0), session=db_session)
    result = db.reconcile_missing_products(asset.id, urls[:2], session=db_session)
    assert result["delisted"] == 0 and result["skipped"]
    assert db_session.query(Product).filter_by(asset_id=asset.id, status="DELISTED").count() == 0


def test_purge_priceless_product_keeps_real_products(db_session):
    asset = _asset(db_session)
    real, junk = "https://store.test/products/real", "https://store.test/faq-and-shipping"
    db.upsert_product(asset.id, _payload(real, 10.0), session=db_session)
    db.upsert_product(asset.id, {"product_url": junk, "product_name": "FAQ", "offers": []}, session=db_session)
    assert db.purge_priceless_product(asset.id, junk, session=db_session) is True
    assert db.purge_priceless_product(asset.id, real, session=db_session) is False


def test_change_feed_and_history_queries(db_session):
    asset = _asset(db_session)
    url = "https://store.test/products/shoe"
    saved = db.upsert_product(asset.id, _payload(url, 100.0), session=db_session)
    db.upsert_product(asset.id, _payload(url, 90.0), run_id="r2", session=db_session)

    feed = db.list_product_changes(asset.id, session=db_session)
    assert [(c["change_type"], c["product_name"], c["asset_name"]) for c in feed] == [("price", "shoe", "Test Store")]
    assert db.list_product_changes(asset.id, run_id="nope", session=db_session) == []
    assert [h["price"] for h in db.get_product_history(saved["id"], session=db_session)] == [100.0, 90.0]
