import datetime
from typing import Optional, Any
from sqlalchemy import (
    Column, Integer, String, Boolean, Float, Text, JSON, DateTime, ForeignKey, UniqueConstraint, Index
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
    # Most recent "Export to Google Sheets" for this store, so the
    # Intelligence page can offer an "Open sheet" link after a reload.
    last_sheet_url = Column(String, nullable=True)
    last_sheet_at = Column(DateTime(timezone=True), nullable=True)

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
    # Touched as a run makes progress; a 'running' row whose heartbeat is
    # older than RUN_STALE_MINUTES belongs to a process that died (crash,
    # OOM kill, redeploy) and no longer blocks new runs for its asset.
    heartbeat_at = Column(DateTime(timezone=True), nullable=True)
    message = Column(Text, nullable=True)
    discovered_count = Column(Integer, nullable=False, default=0)
    extracted_count = Column(Integer, nullable=False, default=0)
    changed_count = Column(Integer, nullable=False, default=0)
    error = Column(Text, nullable=True)

    asset = relationship("Asset", back_populates="runs")

    __table_args__ = (Index('ix_runs_asset_status', 'asset_id', 'status'),)

class Product(Base):
    __tablename__ = 'products'
    id = Column(Integer, primary_key=True, autoincrement=True)
    asset_id = Column(Integer, ForeignKey('assets.id', ondelete='CASCADE'), nullable=False)
    product_url = Column(String, nullable=False)
    product_name = Column(String, nullable=True)
    description = Column(Text, nullable=True)
    price = Column(Float, nullable=True)
    currency = Column(String, nullable=True)  # ISO 4217, from the default offer
    original_price = Column(Float, nullable=True)
    discounted_price = Column(Float, nullable=True)
    discount_percent = Column(Float, nullable=True)
    has_discount = Column(Boolean, nullable=False, default=False)
    stock_status = Column(String, nullable=True)
    image_urls_json = Column(JSON, nullable=False, default=list)
    offers_json = Column(JSON, nullable=False, default=list)
    source_model = Column(String, nullable=True)
    confidence_flag = Column(Boolean, nullable=False, default=False)
    # 'SUCCESS' while the store lists it; 'DELISTED' once a complete run no
    # longer finds it (see backend/product_changes.py).
    status = Column(String, nullable=False, default='SUCCESS')
    delisted_at = Column(DateTime(timezone=True), nullable=True)
    last_checked_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)

    __table_args__ = (UniqueConstraint('asset_id', 'product_url', name='_asset_product_uc'),)
    
    asset = relationship("Asset", back_populates="products")
    snapshots = relationship("ProductSnapshot", back_populates="product", cascade="all, delete-orphan")


class ProductChange(Base):
    """One detected change to a monitored product between two runs: the
    record Module 1's "monitor for price/stock changes" function produces.
    change_type is one of backend.app.modules.intelligence.changes.CHANGE_TYPES; summary is
    the human-readable line shown in the UI, notifications and digest."""
    __tablename__ = 'product_changes'
    id = Column(Integer, primary_key=True, autoincrement=True)
    asset_id = Column(Integer, ForeignKey('assets.id', ondelete='CASCADE'), nullable=False)
    product_id = Column(Integer, ForeignKey('products.id', ondelete='CASCADE'), nullable=False)
    run_id = Column(String, nullable=True)
    change_type = Column(String, nullable=False)
    summary = Column(Text, nullable=False)
    old_value = Column(JSON, nullable=True)
    new_value = Column(JSON, nullable=True)
    detected_at = Column(DateTime(timezone=True), nullable=False, default=_now)

    __table_args__ = (Index('ix_product_changes_asset_detected', 'asset_id', 'detected_at'),)

class UnverifiedUrl(Base):
    __tablename__ = 'unverified_urls'
    id = Column(Integer, primary_key=True, autoincrement=True)
    asset_id = Column(Integer, ForeignKey('assets.id', ondelete='CASCADE'), nullable=False)
    url = Column(String, nullable=False)
    reason = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now)
    __table_args__ = (UniqueConstraint('asset_id', 'url', name='_asset_url_uc'),)

class ProductSnapshot(Base):
    __tablename__ = 'product_snapshots'
    id = Column(Integer, primary_key=True, autoincrement=True)
    product_id = Column(Integer, ForeignKey('products.id', ondelete='CASCADE'), nullable=False)
    asset_id = Column(Integer, ForeignKey('assets.id', ondelete='CASCADE'), nullable=False)
    snapshot_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    payload_json = Column(JSON, nullable=False)

    product = relationship("Product", back_populates="snapshots")

class OrchestrationRun(Base):
    """docs/orchestration_completion_plan.md Design decision #1: the SDD §7
    "structured log row" for the whole daily orchestration run (distinct from
    `Run`/`EmailTriageRun`, which are scoped to a single asset/account run)."""
    __tablename__ = 'orchestration_runs'
    id = Column(Integer, primary_key=True, autoincrement=True)
    run_type = Column(String, nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String, nullable=False, default='running')
    results_json = Column(JSON, nullable=True)
    error = Column(Text, nullable=True)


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
# Module 3 Models
# -------------------------------------------------------------------

class Lead(Base):
    __tablename__ = 'leads'
    id = Column(Integer, primary_key=True, autoincrement=True)
    company_name = Column(String, nullable=True)
    contact_name = Column(String, nullable=True)
    email = Column(String, nullable=False, unique=True)
    pipeline_stage = Column(String, nullable=False)
    source = Column(String, nullable=True)
    owner = Column(String, nullable=True)
    date_entered_status = Column(DateTime(timezone=True), nullable=True)
    # FR-3.3: true activity timestamp (reset whenever Module 2 sees email from this lead)
    last_activity_at = Column(DateTime(timezone=True), nullable=True)
    # FR-3.8: Closed-Lost reason + 90-day reactivation
    loss_reason = Column(String, nullable=True)
    reactivation_due = Column(DateTime(timezone=True), nullable=True)
    # Module 4 (FR-4.1/4.3/4.5): extraction + classification + briefing card
    product_type = Column(String, nullable=True)
    market = Column(String, nullable=True)
    message_intent = Column(String, nullable=True)
    lead_classification = Column(String, nullable=True)  # 'Warm' / 'Cold' / 'Referral'
    briefing_card = Column(Text, nullable=True)
    # FR-4.2: initial TierScorer result at intake, persisted (mirrors Client.tier/tier_score)
    tier = Column(Integer, nullable=True)
    tier_score = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)

class Threshold(Base):
    """FR-3.11 / SDD §4, §9: config-driven overdue windows, replacing hard-coded
    day/hour counts in clickup_service.py so ops changes don't require a deploy.

    `text_value` (Module 5, NFR 6.4) holds string-shaped config (e.g. the notes
    subject-match pattern) that doesn't fit the numeric `value` column; rows
    that only need `value` leave it null."""
    __tablename__ = 'thresholds'
    key = Column(String, primary_key=True)
    value = Column(Integer, nullable=False)
    unit = Column(String, nullable=False, default='days')
    text_value = Column(String, nullable=True)
    description = Column(String, nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)

class Alert(Base):
    """SDD §4: audit trail for every alert Module 3/4/5 raises, keyed by the
    entity it's about + the rule that fired — replaces relying solely on a
    live ClickUp API call for dedup/audit state (see clickup_service.py)."""
    __tablename__ = 'alerts'
    id = Column(Integer, primary_key=True, autoincrement=True)
    entity_type = Column(String, nullable=False)   # 'LEAD' or 'CLIENT'
    entity_id = Column(Integer, nullable=False)
    alert_type = Column(String, nullable=False)
    clickup_task_id = Column(String, nullable=True)
    raised_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    resolved_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index('idx_alerts_entity_open', 'entity_type', 'entity_id', 'alert_type', 'resolved_at'),
    )

class Proposal(Base):
    """SDD §4. Anchored to `lead_id` rather than the SDD's literal `client_id`:
    in this system a Proposal is sent during the Lead pipeline (FR-3.5/3.6),
    before a Closed-Won conversion creates a Client row — client_id wouldn't
    exist yet when the proposal is sent."""
    __tablename__ = 'proposals'
    id = Column(Integer, primary_key=True, autoincrement=True)
    lead_id = Column(Integer, ForeignKey('leads.id', ondelete='CASCADE'), nullable=False)
    proposal_number = Column(String, nullable=True)
    sent_at = Column(DateTime(timezone=True), nullable=True)
    signed_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String, nullable=False, default='SENT')
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)

class Deliverable(Base):
    """SDD §4 / §3.4: the hand-off point Module 6 will need — DocComposer
    writes generated_at + drive_link here after generating a step's document."""
    __tablename__ = 'deliverables'
    id = Column(Integer, primary_key=True, autoincrement=True)
    client_id = Column(Integer, ForeignKey('clients.id', ondelete='CASCADE'), nullable=False)
    step = Column(String, nullable=False)
    generated_at = Column(DateTime(timezone=True), nullable=True)
    drive_link = Column(String, nullable=True)
    # Surfaces *why* a row is still pending (a Drive API error, a missing
    # config, etc.) instead of leaving the person looking at a bare
    # "Pending" + Retry button with no way to tell a real failure apart
    # from "still working on it" (generation is actually synchronous, so
    # by the time a row is visible it has already either succeeded or
    # failed once — never truly in-progress).
    last_error = Column(String, nullable=True)
    # --- Review-before-send workflow ---
    # The working doc (drive_link/drive_file_id) is NEVER shared with the
    # client — it's edited freely (including by request_deliverable_changes,
    # which needs content_html as its source of truth) with zero risk of the
    # client ever seeing an intermediate version, since they have no access
    # to it at all. Only at approval does a frozen PDF snapshot of
    # content_html get exported and shared — see approve_and_send_deliverable
    # in deliverable_generator.py.
    content_html = Column(Text, nullable=True)
    drive_file_id = Column(String, nullable=True)
    email_subject = Column(String, nullable=True)
    email_body = Column(Text, nullable=True)
    client_doc_link = Column(String, nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)

class Meeting(Base):
    """SDD §4 / Module 5 (FR-5.1-5.5): one row per calendar event matched to a
    Lead or Client attendee. `entity_type`/`entity_id` mirror the `alerts`
    table's polymorphic FK pattern. `brief_generated_at` is the FR-5.2 dedup
    key; `notes_processed_at` is the NotesScanner dedup key."""
    __tablename__ = 'meetings'
    id = Column(Integer, primary_key=True, autoincrement=True)
    calendar_event_id = Column(String, nullable=False, unique=True)
    entity_type = Column(String, nullable=False)   # 'LEAD' or 'CLIENT'
    entity_id = Column(Integer, nullable=False)
    organizer_email = Column(String, nullable=True)
    starts_at = Column(DateTime(timezone=True), nullable=False)
    ends_at = Column(DateTime(timezone=True), nullable=True)
    brief_generated_at = Column(DateTime(timezone=True), nullable=True)
    notes_processed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)

    __table_args__ = (
        Index('idx_meetings_entity', 'entity_type', 'entity_id'),
    )

class Client(Base):
    __tablename__ = 'clients'
    id = Column(Integer, primary_key=True, autoincrement=True)
    company_name = Column(String, nullable=True)
    contact_name = Column(String, nullable=True)
    email = Column(String, nullable=False, unique=True)
    current_step = Column(String, nullable=False)
    tier = Column(Integer, nullable=True)
    tier_score = Column(Integer, nullable=True)
    status = Column(String, nullable=False, default='Active')
    date_entered_status = Column(DateTime(timezone=True), nullable=True)
    # FR-3.12: JSON list of completed step names e.g. ["Client Presentation", "Pre-Client Onboarding"]
    completed_steps = Column(JSON, nullable=True, default=list)
    # FR-3.14: Paused reason + 60-day check-in
    pause_reason = Column(String, nullable=True)
    checkin_due = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)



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
    # Disambiguates matched_entity_id, whose bare int alone can't tell a
    # leads.id from a clients.id or crm_entities.id: "LEAD" | "CLIENT" | "VENDOR" | "INTERNAL"
    matched_entity_kind = Column(String, nullable=True)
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

class Notification(Base):
    __tablename__ = 'notifications'
    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String, nullable=False)
    message = Column(String, nullable=False)
    type = Column(String, nullable=False)
    action_url = Column(String, nullable=True)
    is_read = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
