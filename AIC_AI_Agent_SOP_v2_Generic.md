**AI CLIENT REVIEW AGENT**

Standard Operating Procedure & Build Guide

*Pure Process & Procedure | No Company Names | No Person Names*

For: System Operator / Developer | Version 1.0

|  |  |  |  |
| --- | --- | --- | --- |
| **PIPELINE STAGES** | **CLIENT STEPS** | **CLIENT TIERS** | **AI MODULES** |
| 8 Stages | 7 Steps + Archive | 4 Tiers | 6 Modules |

*SOURCE INPUTS: Trello Board Layout + Google Drive Docs + Developer Chat (Module 1 completed)*

# **SECTION 1 — HOW THE SYSTEM WORKS**

The consulting operation runs on three parallel tracks that the AI agent must understand and manage simultaneously:

|  |  |  |
| --- | --- | --- |
| **Track** | **What It Is** | **AI Agent Role** |
| PIPELINE | Prospects being moved from lead to client. Tracked in Trello. | Monitor movement. Flag stalls. Trigger next actions. |
| CLIENT PROCESS | Steps a signed client moves through from onboarding to expansion. | Track step completion. Alert on delays. Prepare deliverables. |
| TIER SYSTEM | Classification of how far a client has progressed in the market. | Auto-assign tiers based on activity. Score daily. |

The AI agent reads email, calendar, and task data daily, updates all three tracks, and delivers a morning briefing to the operations team.

# **SECTION 2 — LEADS & SALES PIPELINE**

This is the left column of the Trello board. Every prospect starts here and moves stage by stage toward Closed Won or Closed Lost.

|  |  |  |  |  |
| --- | --- | --- | --- | --- |
| **#** | **STAGE** | **DEFINITION** | **AI AGENT DOES** | **HUMAN DOES** |
| **1** | **CLIENT REFERRAL / SOURCING** | A new lead has been identified or referred. No contact yet. | Log to database. Score initial fit. Flag for outreach approval. | Review lead. Approve or reject outreach. |
| **2** | **NEW REFERRAL** | Lead is in the queue, being reviewed before contact. | Set 48-hr timer. Alert if no action taken. | Decide on contact. Move to Contacted or discard. |
| **3** | **CONTACTED** | First outreach has been sent. Waiting for a reply. | Start reply timer (7 days). Draft follow-up if no reply. | Send initial outreach. Follow up if needed. |
| **4** | **QUALIFIED (CALL DONE)** | Call or meeting held. Prospect confirmed interest. Fit verified. | Log call date. Update score. Prepare proposal inputs. | Hold qualifying call. Confirm product/service fit. |
| **5** | **PROPOSAL SENT** | A formal proposal has been sent to the prospect. | Track days since sent. Alert if no reply after 5 days. | Prepare and send proposal. Follow up at 5 and 10 days. |
| **6** | **NEGOTIATION** | Prospect is reviewing terms. Back-and-forth on scope or price. | Flag if negotiation exceeds 14 days. Track open items. | Address objections. Adjust terms as needed. |
| **7** | **CLOSED — WON (CLIENT)** | Agreement signed. Client is active. Move to Client Process. | Trigger Client Process onboarding. Assign tier. Create tasks. | Confirm agreement. Begin onboarding. |
| **8** | **CLOSED — LOST** | Deal did not close. Log reason. Archive for future reactivation. | Log reason. Set 90-day reactivation reminder. Archive. | Record why deal was lost. Consider re-engagement plan. |

## **Pipeline Rules for the AI Agent**

* Any lead that sits in the same stage for more than 14 days without activity → flag as STALLED
* Any Closed Won lead → immediately open a Client Process card and assign Tier 1
* Any Closed Lost lead → log loss reason, set 90-day reactivation reminder
* Proposal Sent with no reply after 5 days → auto-generate a follow-up draft for approval
* New Referral with no action after 48 hrs → alert the operations lead

# **SECTION 3 — CLIENT PROCESS**

This is the middle column of the Trello board. Once a prospect becomes a client (Closed Won), they enter this 7-step process. The AI agent tracks where each client is and what is outstanding.

|  |  |  |  |  |
| --- | --- | --- | --- | --- |
| **#** | **STEP** | **WHAT HAPPENS** | **AI PREPARES** | **ALERT IF OVERDUE** |
| 0 | CLIENT PRESENTATION | Operations team presents scope, timeline, and fees to the new client. Agreement is signed. | Prepare presentation template populated with client details. | — |
| 1 | PRE-CLIENT ONBOARDING | Client is formally onboarded. Goals, product details, market info collected. Initial payment processed. | Generate onboarding checklist. Draft intro email. Log all inputs. | 7 days |
| 2 | REIMBURSEMENT STRATEGY & PAYMENT | Review all funding opportunities (subsidies, grants, rebates). Define payment structure and set billing schedule. | Identify subsidy options based on country of origin. Draft payment schedule. | 14 days |
| 3 | INFRASTRUCTURE SETUP | Build all sales channels: e-commerce store, marketplace accounts, compliance/regulatory setup, brand registry. | Generate infrastructure checklist. Monitor account setup status. Track completion. | 30 days |
| 4 | PLACEMENT | Secure distribution: regional distributors, local retailers, food service accounts, online marketplaces. | Track outreach to each channel. Log responses. Flag uncontacted targets after 7 days. | 45 days |
| 5 | MARKETING & SOCIAL MEDIA OUTREACH | Launch awareness campaigns. Drive traffic. Build brand presence across digital channels. | Monitor campaign status. Flag if no campaigns active. Track key metrics weekly. | 30 days from placement |
| 6 | EXPANSION | Scale to large retail chains, national accounts, hotel & restaurant groups. | Track expansion pipeline. Prepare retailer pitch materials. Monitor deal stages. | Ongoing — review quarterly |
| 7 | FINISHED / PAUSED | Client relationship is complete or temporarily on hold. Archive with full summary. | Generate final client summary report. Set reactivation reminder if paused. | — |

## **Client Process Rules for the AI Agent**

* Each client must have one active step at all times — no client should have no current step
* If a step has been active for longer than the ALERT threshold → flag to operations lead immediately
* When a step is completed → auto-generate the checklist and brief for the NEXT step
* A client can only be in EXPANSION (Step 6) after all previous steps are marked complete
* If a client is PAUSED → log reason, set 60-day check-in reminder, do not send weekly reports

# **SECTION 4 — CLIENT TIER SYSTEM**

This is the right column of the Trello board. Every client is classified into one of four tiers based on how far they have progressed in the market. Tiers determine reporting priority, follow-up frequency, and fee structure.

|  |  |  |  |  |  |
| --- | --- | --- | --- | --- | --- |
| **TIER** | **LABEL** | **TIMELINE** | **FOCUS** | **FEE STRUCTURE** | **WHAT THE AI MONITORS** |
| **1** | **LAUNCH** | 0 – 90 Days | Foundation: compliance, regulatory, brand setup, market readiness | One-time setup fee | Compliance checklist completion. Regulatory submission status. Brand asset readiness. |
| **2** | **BUILD** | 3 – 6 Months | Infrastructure: e-commerce, distributor placement, online marketplace setup | Upfront fee + % on wholesale | Store setup progress. Distributor application status. First order received. |
| **3** | **SCALE** | 6 – 18 Months | Placement: premium retail, specialty stores, regional retailers, food service | Upfront fee + % on confirmed retail revenue | Number of retail doors. Monthly reorder rate. Revenue growth. Broker activity. |
| **4** | **EXPAND** | 18+ Months | National chains, large retail, hotel & restaurant groups, product line extension | Annual retainer + % recurring + success fee | National account doors. Quarterly revenue reports. Expansion milestones hit. |

## **Tier Assignment Rules — AI Auto-Scoring**

The AI agent scores each client daily on 4 factors and auto-assigns a tier:

|  |  |  |  |  |
| --- | --- | --- | --- | --- |
| **Factor** | **0 pts** | **1 pt** | **2 pts** | **3 pts** |
| Time in program | 0–30 days | 1–3 months | 3–12 months | 12+ months |
| Steps completed (of 7) | 0–1 | 2–3 | 4–5 | 6–7 |
| Revenue / deal activity | No orders | Samples only | First orders | Recurring orders |
| Contact frequency (last 30 days) | 0 contacts | 1–2 | 3–5 | 6+ |

* Score 0–3 = Tier 1 (LAUNCH)
* Score 4–6 = Tier 2 (BUILD)
* Score 7–9 = Tier 3 (SCALE)
* Score 10–12 = Tier 4 (EXPAND)
* Re-score every client every morning. Alert the team when a client changes tier.

# **SECTION 5 — THE 3-PROPOSAL SYSTEM**

For every new client, the operations team delivers three sequential proposals. The AI agent tracks which proposal each client is on and prepares the next one when the current one is signed.

|  |  |  |  |  |
| --- | --- | --- | --- | --- |
| **#** | **PROPOSAL** | **WHAT IT COVERS** | **FEE RANGE** | **TIMELINE** |
| P1 | MARKET ANALYSIS | Category research, competitive landscape, regulatory/compliance review, channel fit analysis, full online infrastructure plan. | Market entry fee | 4–6 weeks |
| P2 | FULL EXECUTION BUILD | Complete Tier 1–3 execution: e-commerce build, marketplace accounts, distribution strategy, ad back-end setup (search, social, email), brand registry. | One-time build fee + monthly retainer | 60–90 days |
| P3 | NATIONAL SCALE + EXIT STRATEGY | Tier 4 national retail placement, large chain strategy, product line extensions, strategic acquisition / buyout preparation. | Annual retainer + success fee on exit | 18+ months |

## **Proposal Rules for the AI Agent**

* When P1 is signed → auto-generate P2 template populated with client data. Alert team.
* When P2 is signed → auto-generate P3 template. Begin tracking Tier 3 KPIs.
* If P1 sent and no response after 7 days → generate follow-up draft for team approval.
* Track all 3 proposals in the pipeline database. One row per proposal per client.

# **SECTION 6 — DAILY AI AGENT WORKFLOW**

The AI agent runs automatically every morning at 07:00 local time. It completes 12 tasks in sequence and produces 4 deliverables. No human trigger is required after initial setup.

|  |  |  |  |
| --- | --- | --- | --- |
| **TIME** | **TASK #** | **TASK NAME** | **WHAT THE AI DOES** |
| 07:00 | Task 1 | Email Scan | Scan all incoming email from the last 48 hours. Classify each email by type: client / lead / distributor / vendor / internal / noise. |
| 07:01 | Task 2 | Contact Matching | Match email senders to the client and pipeline database. Flag any sender not already in the database as a NEW CONTACT. |
| 07:02 | Task 3 | New Lead Classification | For each new contact: extract company info, product type, market, and intent. Score using the 4-factor model. Assign initial tier. |
| 07:03 | Task 4 | Pipeline Stage Update | Check each active lead in the pipeline. Update stage if a trigger signal is detected (reply received = advance stage, no reply = start timer). |
| 07:04 | Task 5 | Client Process Check | For each active client, check which step they are on. Calculate days in that step. Flag if overdue threshold is exceeded. |
| 07:05 | Task 6 | Tier Re-scoring | Re-score every client using the 4-factor model. Log new score. Alert if a client has changed tier since yesterday. |
| 07:06 | Task 7 | Dormant Check | Identify any client or lead with no contact in 14 days (active) or 30 days (monitoring). Add to DORMANT ALERT list. |
| 07:07 | Task 8 | Draft Audit | Scan the drafts folder. Label each draft: SEND / HOLD / DELETE / NEEDS REVIEW. Flag any draft over 48 hours old. |
| 07:08 | Task 9 | E-Commerce Monitor (Module 1) | Run the price and stock scraper across all monitored product listings. Log any price changes, stock-outs, or anomalies to the tracking sheet. |
| 07:09 | Task 10 | Calendar & Meeting Prep | Pull all meetings for the next 7 days. For each meeting with a client or lead, generate a 1-page pre-meeting brief. |
| 07:10 | Task 11 | Data Sync | Update all records in the tracking Google Sheet: pipeline stages, client steps, tier scores, dormant flags, e-commerce data. |
| 07:11 | Task 12 | Digest Delivery | Send the daily email digest to the operations team. Drop a Gmail draft with the full ops summary. Push tasks to ClickUp. |

# **SECTION 7 — AI AGENT MODULES (BUILD SPECIFICATIONS)**

The AI agent is built in 6 modules. Each module is independent and can be built and tested separately. Module 1 is already built and in testing.

## **MODULE 1 — E-Commerce Price & Stock Monitor**

**STATUS: Built and tested. Price accuracy fix in progress. Ready to deploy.**

### **What It Does**

* Crawls any e-commerce site or marketplace listing
* Extracts: product name, price, stock status, and listing URL
* Writes all data to a Google Sheets tracking spreadsheet
* Detects changes since the last run (price up/down, in stock → out of stock)
* Sends an alert when a monitored product goes out of stock or changes price by more than 5%

### **Tech Stack (Already Built)**

* Hosting: Oracle Cloud Free Tier (preferred — $0/month) OR DigitalOcean ($24/month)
* AI inference: Groq API (free tier — used for text extraction and classification)
* Auth: Firebase (free tier — used for secure access control)
* Output: Google Sheets (write directly via Google Sheets API)
* Scheduling: Cron job on the server — runs at 07:09 daily as part of the morning workflow

### **Action Items to Deploy**

1. Operations lead creates a free Oracle Cloud account (credit card required for verification only — no charge). Link: oracle.com/cloud/free
2. If Oracle does not work: approve $24/month DigitalOcean droplet as fallback
3. Developer completes price accuracy fix (extraction logic for dynamic pricing sites)
4. Developer deploys to server and runs 3-day validation test
5. Operations lead reviews output sheet and approves format

## **MODULE 2 — Email Triage & Classification**

STATUS: Planned. Build after Module 1 is deployed.

* Connect to Gmail via Gmail API (OAuth 2.0)
* Read all inbox messages from the last 48 hours
* Classify each email: CLIENT / LEAD / DISTRIBUTOR / VENDOR / INTERNAL / NOISE
* Match sender email domain to the client database
* For client emails: extract any action items mentioned. Add to open items list.
* For unmatched senders: run new lead classification (see Module 4)
* Generate a draft reply for any client email that requires a response
* Draft is saved to Gmail Drafts — not sent automatically. Human approves before sending.

## **MODULE 3 — Pipeline & Client Process Tracker**

STATUS: Planned. Core logic for managing both Trello columns in the AI.

* Maintain a database of all pipeline leads and their current stage (Section 2)
* Maintain a database of all active clients and their current step (Section 3)
* Update stages and steps based on email signals detected in Module 2
* Calculate days-in-stage and days-in-step for every record
* Flag any record that exceeds the overdue threshold (see Section 3 alert column)
* Sync all data to the Google Sheets master tracker at 07:10 every morning
* Push flagged items as ClickUp tasks with the correct assignee and priority

## **MODULE 4 — New Lead Classification**

STATUS: Planned. Runs whenever Module 2 detects an unrecognized sender.

* Extract: sender name, company, email domain, product type, market, message intent
* Run 4-factor tier scoring (Section 4 scoring model)
* Classify lead as: Warm / Cold / Referral based on email thread context
* Assign initial pipeline stage: if reply to outreach = Contacted; if inbound inquiry = New Referral
* Add to pipeline database. Generate a briefing card for the operations team.
* Alert the operations lead if lead scores Tier 2 or above (high priority)

## **MODULE 5 — Meeting Brief Generator**

STATUS: Planned. Runs as part of Task 10 in the daily workflow.

* Connect to Google Calendar via Calendar API
* Pull all calendar events for the next 7 days
* For any event where the attendee matches a client or lead in the database:
  + Generate a 1-page pre-meeting brief 30 minutes before the meeting
  + Brief includes: current pipeline stage or client step, last contact date, open items, suggested talking points
  + Brief is sent by email to the meeting organizer
* After the meeting: scan for a call summary or notes. Extract action items. Push to ClickUp.

## **MODULE 6 — Deliverable Generator**

STATUS: Planned. Provides templated outputs for each step of the client process.

* One document template per step (Step 1 through Step 6 — see Section 3)
* When a client completes a step and moves to the next one: auto-generate the deliverable for the new step
* Templates include: onboarding packet, reimbursement strategy memo, infrastructure checklist, distributor outreach tracker, marketing brief, expansion roadmap
* All deliverables are saved to the client's Google Drive folder and linked in the tracking sheet
* Weekly status report auto-generated per active client (every Monday at 08:00)

# **SECTION 8 — DAILY OUTPUTS (4 DELIVERABLES)**

|  |  |  |  |  |
| --- | --- | --- | --- | --- |
| **DELIVERABLE** | **RECIPIENT** | **CONTENT** | **FORMAT** | **TIME** |
| Daily Email Digest | Operations Lead (primary inbox) | Urgent items · New leads · Dormant alerts · Full action list top to bottom · E-commerce anomalies | HTML email, color-coded by priority | 07:15 |
| Team Task Digest | Secondary team member inbox | Their assigned tasks only · Client updates relevant to their role | HTML email — concise | 07:15 |
| Google Sheet Update | Master Ops tracking sheet | Pipeline stages · Client steps · Tier scores · Days-in-stage · E-commerce data · Open items | Google Sheets — Daily Log tab | 07:10 |
| ClickUp Task Push | ClickUp Daily Ops list | One task per urgent or flagged item · Assignee and priority set automatically · Due date = today for urgent | ClickUp tasks | 07:11 |

# **SECTION 9 — TECHNICAL SETUP (FOR DEVELOPER)**

## **Required APIs & Services**

|  |  |  |  |
| --- | --- | --- | --- |
| **SERVICE** | **USED FOR** | **HOW TO GET ACCESS** | **COST** |
| Claude API (Anthropic) | Core AI — email reading, classification, draft generation, lead scoring | console.anthropic.com — create account, generate API key | $0.003–$0.015 per 1K tokens (usage-based) |
| Gmail API | Read inbox, send emails, access drafts, search threads | Google Cloud Console — enable Gmail API, OAuth 2.0 credentials | Free |
| Google Calendar API | Read events, create calendar blocks, add meeting reminders | Google Cloud Console — enable Calendar API | Free |
| Google Sheets API | Read/write to master tracking sheet and e-commerce data sheet | Google Cloud Console — enable Sheets API | Free |
| Google Drive API | Read/write client documents and deliverable files | Google Cloud Console — enable Drive API | Free |
| ClickUp API | Create and update tasks for the daily ops list | app.clickup.com/settings/apps — generate Personal API Token | Free (existing plan) |
| Groq API | Module 1 — fast AI inference for price extraction (already used) | console.groq.com — free tier available | Free tier |
| Oracle Cloud / DigitalOcean | Module 1 hosting server for the e-commerce scraper | oracle.com/cloud/free OR digitalocean.com | $0 (Oracle) or $24/mo (DigitalOcean) |
| Firebase Auth | Module 1 — secure access to the scraper tool | firebase.google.com — free tier | Free |

## **Automation Trigger (Daily 7 AM Run)**

Paste this code into Google Apps Script (Extensions → Apps Script in the master Google Sheet) and run setupTrigger() once:

function setupTrigger() {
ScriptApp.getProjectTriggers().forEach(t => ScriptApp.deleteTrigger(t));
ScriptApp.newTrigger('dailyOpsRun')
.timeBased().atHour(7).everyDays(1)
.inTimezone('America/Los\_Angeles').create();
Browser.msgBox('Daily trigger set for 7 AM. Done.');
}

## **System Prompt (Give This to the AI Agent Exactly)**

You are an AI operations agent for a consulting and distribution business. You run every morning at 7:00 AM and complete 12 tasks in order as defined in the Operations SOP v1.0. You have access to Gmail, Google Calendar, Google Sheets, ClickUp, and Google Drive. Rules: (1) Never send an external email without human approval — save drafts only. (2) Classify every new contact using the 4-factor scoring model before adding to the database. (3) Clients currently in Step 6 or Tier 4 are highest priority — flag their items first. (4) Do not create duplicate tasks in ClickUp — check for existing tasks before creating new ones. (5) Always complete all 12 tasks in order before sending the morning digest. (6) If a task fails, log the error, skip it, and continue — do not stop the entire run.

# **SECTION 10 — IMPLEMENTATION CHECKLIST**

Complete in order. Do not skip steps.

## **PHASE 1 — Infrastructure (Week 1)**

1. Create Anthropic account and generate Claude API key → console.anthropic.com
2. Set up Google Cloud Project → enable: Gmail API, Calendar API, Sheets API, Drive API
3. Create OAuth 2.0 credentials for all Google APIs → download credentials.json
4. Generate ClickUp Personal API Token → app.clickup.com/settings/apps
5. Set up Oracle Cloud free account OR approve $24/month DigitalOcean (Module 1 hosting)

## **PHASE 2 — Data Setup (Week 1)**

1. Create master Google Sheet with 3 tabs: Pipeline | Clients | E-Commerce Monitor
2. Pipeline tab columns: Lead ID, Company Type, Stage, Days in Stage, Last Contact, Next Action, Owner
3. Clients tab columns: Client ID, Product Type, Current Step, Days in Step, Tier, Tier Score, Tier Changed, Owner
4. E-Commerce tab columns: Product Name, URL, Last Price, Current Price, Change %, Stock Status, Date Checked
5. Create ClickUp list for daily ops tasks (or confirm existing list ID)
6. Confirm ClickUp team member IDs for task assignment

## **PHASE 3 — Module 1 Deploy (Week 1–2)**

1. Developer completes price accuracy fix on the e-commerce scraper
2. Deploy Module 1 to Oracle Cloud or DigitalOcean server
3. Set up cron job to run Module 1 at 07:09 daily
4. Run 3-day validation test — verify data is writing correctly to the E-Commerce tab
5. Operations lead reviews output and approves format → Module 1 LIVE

## **PHASE 4 — Core Agent Build (Weeks 2–4)**

1. Build Module 2: Email Triage & Classification
2. Build Module 3: Pipeline & Client Process Tracker
3. Build Module 4: New Lead Classification
4. Connect all modules to Google Sheets master tracker (read + write)
5. Build the 4 daily deliverables (Section 8) — email digest, ClickUp push, sheet update
6. Set up the 7 AM Google Apps Script trigger (Section 9)
7. Test full run manually using manualRun() — verify all 12 tasks complete cleanly

## **PHASE 5 — Modules 5–6 & Go Live (Weeks 4–6)**

1. Build Module 5: Meeting Brief Generator
2. Build Module 6: Deliverable Generator — one template per client process step
3. Run the agent alongside the existing manual daily ops for 5 days to compare outputs
4. After 5 clean runs with no errors: decommission manual daily ops process
5. Notify all team members that the 7 AM digest replaces the manual process
6. Schedule monthly review: check tier scores, pipeline stages, and module accuracy

**AI CLIENT REVIEW AGENT — SOP v1.0 | Pure Process | No Company Names | For Developer Use**

*Build in phases. Test each module before building the next. Module 1 is done — start Phase 4 after Module 1 deploys.*