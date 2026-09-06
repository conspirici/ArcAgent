import datetime
from typing import Optional, Any
from sqlalchemy import (
    Column, Integer, String, Boolean, Float, Text, JSON, DateTime, ForeignKey, UniqueConstraint
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()

def _now():
    return datetime.datetime.now(datetime.timezone.utc)

# -------------------------------------------------------------------
# Module 1 Models
# -------------------------------------------------------------------

class Asset(Base):
    __tablename__ = 'assets'
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=True)
    url = Column(String, nullable=False, unique=True)
    active = Column(Boolean, nullable=False, default=True)
    monitor_enabled = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)
    last_run_at = Column(DateTime(timezone=True), nullable=True)
    last_status = Column(String, nullable=True)
    last_message = Column(Text, nullable=True)
    last_product_count = Column(Integer, nullable=False, default=0)
    last_changed_count = Column(Integer, nullable=False, default=0)

    products = relationship("Product", back_populates="asset", cascade="all, delete-orphan")
    runs = relationship("Run", back_populates="asset")

class Run(Base):
    __tablename__ = 'runs'
    id = Column(String, primary_key=True)
    asset_id = Column(Integer, ForeignKey('assets.id', ondelete='SET NULL'), nullable=True)
    kind = Column(String, nullable=False)
    status = Column(String, nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    message = Column(Text, nullable=True)
    discovered_count = Column(Integer, nullable=False, default=0)
    extracted_count = Column(Integer, nullable=False, default=0)
    changed_count = Column(Integer, nullable=False, default=0)
    error = Column(Text, nullable=True)

    asset = relationship("Asset", back_populates="runs")

class Product(Base):
    __tablename__ = 'products'
    id = Column(Integer, primary_key=True, autoincrement=True)
    asset_id = Column(Integer, ForeignKey('assets.id', ondelete='CASCADE'), nullable=False)
    product_url = Column(String, nullable=False)
    product_name = Column(String, nullable=True)
    description = Column(Text, nullable=True)
    price = Column(Float, nullable=True)
    original_price = Column(Float, nullable=True)
    discounted_price = Column(Float, nullable=True)
    discount_percent = Column(Float, nullable=True)
    has_discount = Column(Boolean, nullable=False, default=False)
    stock_status = Column(String, nullable=True)
    image_urls_json = Column(JSON, nullable=False, default=list)
    source_model = Column(String, nullable=True)
    confidence_flag = Column(Boolean, nullable=False, default=False)
    status = Column(String, nullable=False, default='SUCCESS')
    last_checked_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)

    __table_args__ = (UniqueConstraint('asset_id', 'product_url', name='_asset_product_uc'),)
    
    asset = relationship("Asset", back_populates="products")
    snapshots = relationship("ProductSnapshot", back_populates="product", cascade="all, delete-orphan")

class ProductSnapshot(Base):
    __tablename__ = 'product_snapshots'
    id = Column(Integer, primary_key=True, autoincrement=True)
    product_id = Column(Integer, ForeignKey('products.id', ondelete='CASCADE'), nullable=False)
    asset_id = Column(Integer, ForeignKey('assets.id', ondelete='CASCADE'), nullable=False)
    snapshot_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    payload_json = Column(JSON, nullable=False)

    product = relationship("Product", back_populates="snapshots")

class UsageLog(Base):
    __tablename__ = 'usage_log'
    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    provider = Column(String, nullable=False)
    model = Column(String, nullable=False)
    prompt_tokens = Column(Integer, nullable=False, default=0)
    completion_tokens = Column(Integer, nullable=False, default=0)
    total_tokens = Column(Integer, nullable=False, default=0)
    cost_usd = Column(Float, nullable=False, default=0.0)
    trace_id = Column(String, nullable=True)


# -------------------------------------------------------------------
# Module 2 Models
# -------------------------------------------------------------------

class CrmEntity(Base):
    __tablename__ = 'crm_entities'
    id = Column(Integer, primary_key=True, autoincrement=True)
    kind = Column(String, nullable=False)
    name = Column(String, nullable=True)
    email = Column(String, nullable=True)
    domain = Column(String, nullable=True)
    status = Column(String, nullable=False, default='ACTIVE')
    tier = Column(String, nullable=True)
    notes = Column(Text, nullable=True)
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)

    __table_args__ = (
        UniqueConstraint('kind', 'email', name='_crm_kind_email_uc'),
        UniqueConstraint('kind', 'domain', name='_crm_kind_domain_uc')
    )

class EmailAccount(Base):
    __tablename__ = 'email_accounts'
    id = Column(Integer, primary_key=True, autoincrement=True)
    provider = Column(String, nullable=False, default='gmail')
    email_address = Column(String, nullable=False, unique=True)
    display_name = Column(String, nullable=True)
    active = Column(Boolean, nullable=False, default=True)
    sync_enabled = Column(Boolean, nullable=False, default=True)
    last_sync_at = Column(DateTime(timezone=True), nullable=True)
    sync_cursor = Column(String, nullable=True)
    metadata_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)

    messages = relationship("EmailMessage", back_populates="account", cascade="all, delete-orphan")
    runs = relationship("EmailTriageRun", back_populates="account", cascade="all, delete-orphan")


class EmailMessage(Base):
    __tablename__ = 'email_messages'
    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(Integer, ForeignKey('email_accounts.id', ondelete='CASCADE'), nullable=False)
    provider_message_id = Column(String, nullable=False)
    thread_id = Column(String, nullable=True)
    sender_email = Column(String, nullable=True)
    sender_name = Column(String, nullable=True)
    sender_domain = Column(String, nullable=True)
    subject = Column(String, nullable=True)
    snippet = Column(Text, nullable=True)
    body_text = Column(Text, nullable=True)
    body_html = Column(Text, nullable=True)
    received_at = Column(DateTime(timezone=True), nullable=True)
    message_hash = Column(String, nullable=False)
    raw_json = Column(JSON, nullable=False, default=dict)
    
    category = Column(String, nullable=True)
    subcategory = Column(String, nullable=True)
    confidence = Column(Float, nullable=True)
    matched_entity_id = Column(Integer, nullable=True)
    reply_needed = Column(Boolean, nullable=True)
    status = Column(String, nullable=False, default='NEW')
    
    ai_summary = Column(Text, nullable=True)
    ai_notes = Column(Text, nullable=True)
    ai_questions = Column(JSON, nullable=False, default=list)
    
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)

    account = relationship("EmailAccount", back_populates="messages")
    drafts = relationship("EmailDraft", back_populates="message", cascade="all, delete-orphan")
    action_items = relationship("EmailActionItem", back_populates="message", cascade="all, delete-orphan")

class EmailDraft(Base):
    __tablename__ = 'email_drafts'
    id = Column(Integer, primary_key=True, autoincrement=True)
    message_id = Column(Integer, ForeignKey('email_messages.id', ondelete='CASCADE'), nullable=False)
    provider_draft_id = Column(String, nullable=True)
    provider = Column(String, nullable=False, default='gmail')
    subject = Column(String, nullable=True)
    body_text = Column(Text, nullable=True)
    body_html = Column(Text, nullable=True)
    status = Column(String, nullable=False, default='PENDING')
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)

    message = relationship("EmailMessage", back_populates="drafts")

class EmailActionItem(Base):
    __tablename__ = 'email_action_items'
    id = Column(Integer, primary_key=True, autoincrement=True)
    message_id = Column(Integer, ForeignKey('email_messages.id', ondelete='CASCADE'), nullable=False)
    task = Column(String, nullable=False)
    priority = Column(String, nullable=True)
    due_hint = Column(String, nullable=True)
    status = Column(String, nullable=False, default='OPEN')
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)

    message = relationship("EmailMessage", back_populates="action_items")

class EmailTriageRun(Base):
    __tablename__ = 'email_triage_runs'
    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(Integer, ForeignKey('email_accounts.id', ondelete='CASCADE'), nullable=False)
    status = Column(String, nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    scanned_count = Column(Integer, nullable=False, default=0)
    classified_count = Column(Integer, nullable=False, default=0)
    drafted_count = Column(Integer, nullable=False, default=0)
    message = Column(Text, nullable=True)
    error = Column(Text, nullable=True)

    account = relationship("EmailAccount", back_populates="runs")

class EmailProcessed(Base):
    __tablename__ = 'email_processed'
    provider_message_id = Column(String, primary_key=True)
    account_id = Column(Integer, nullable=False)
    processed_at = Column(DateTime(timezone=True), nullable=False, default=_now)

class LlmDailyUsage(Base):
    __tablename__ = 'llm_daily_usage'
    date_key = Column(String, primary_key=True) # e.g. YYYY-MM-DD
    calls_made = Column(Integer, nullable=False, default=0)
