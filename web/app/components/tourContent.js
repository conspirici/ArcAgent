// Step content for the in-app guided tours (see components/Tour.jsx for the
// engine). Written for someone with no software background — plain language,
// no jargon, explains *why* a control matters before *what* it does.

export const welcomeTourSteps = [
  {
    target: null,
    title: 'Welcome to ARC Agent',
    body: "This app automates a few things you'd otherwise do by hand: watching your email inbox, tracking competitor prices, and following up with leads/clients. Let's take a quick look at where everything lives — you can replay this anytime from the ? button up top.",
  },
  {
    target: '[data-tour="nav-triage"]',
    title: 'Email Triage',
    body: 'Every inbound email gets read and sorted automatically — is this a new lead, an existing client, spam, or something else? You review what it decided and approve, hold, or send replies from here.',
  },
  {
    target: '[data-tour="nav-intelligence"]',
    title: 'Competitor Intelligence',
    body: "Tracks competitor websites for you — prices, stock status, changes over time — so you don't have to check them manually.",
  },
  {
    target: '[data-tour="nav-pipeline"]',
    title: 'Pipeline & CRM',
    body: 'Every lead and client lives here, grouped by stage (e.g. "just referred" vs. "in negotiation"). When a lead sits too long with no action, the app raises a task for you automatically.',
  },
  {
    target: '[data-tour="nav-setup"]',
    title: 'Setup',
    body: 'Manage the actual list of contacts — add someone by hand, or import a batch from a spreadsheet.',
  },
  {
    target: '[data-tour="notifications"]',
    title: 'Notifications',
    body: 'Anything that needs your attention — a stalled lead, a held email, a failed sync — shows up here.',
  },
  {
    target: '[data-tour="help-btn"]',
    title: "You're set",
    body: 'Click this ? icon anytime to replay this tour, or use the "Take a tour" button on any page for a walkthrough of that page specifically.',
  },
];

export const triageTourSteps = [
  {
    target: '[data-tour="triage-sync"]',
    title: 'Sync Now',
    body: 'Pulls in any new emails right away instead of waiting for the automatic sync.',
  },
  {
    target: '[data-tour="triage-tabs"]',
    title: 'The five stages',
    body: '"Review" is new emails waiting on you. "Send" has a drafted reply ready to approve. "Drafts" are replies saved for later. "Hold" is anything you\'ve parked to deal with another time. "Bin" is anything deleted — nothing is gone for good until you delete it forever from there.',
  },
  {
    target: '[data-tour="triage-list"]',
    title: 'Working an email',
    body: "Click an email to expand it. If it looks like a new lead, you'll see a \"Potential Lead\" badge and an \"Add to CRM\" button — that's what puts them into the Pipeline.",
  },
];

export const intelligenceTourSteps = [
  {
    target: '[data-tour="intel-stats"]',
    title: 'At a glance',
    body: 'Total products tracked, how many are in stock, and how many need you to double-check them.',
  },
  {
    target: '[data-tour="intel-tabs"]',
    title: 'Catalog vs. Verification',
    body: "\"Product Catalog\" is everything currently tracked. \"Needs Verification\" is products the system wasn't fully confident about — worth a quick manual look.",
  },
  {
    target: '[data-tour="intel-addstore"]',
    title: 'Add a store to track',
    body: "Point it at a competitor's site and it'll start pulling product/price data on a schedule.",
  },
];

export const pipelineTourSteps = [
  {
    target: '[data-tour="pipeline-tabs"]',
    title: 'Leads vs. Clients',
    body: 'Leads are people who haven\'t signed on yet. Once a deal closes, they become a Client with their own tracked process.',
  },
  {
    target: '[data-tour="pipeline-filters"]',
    title: 'Your pipeline at a glance',
    body: 'Each stage shows how many are in it; click one to see only those. A red dot means something there has stalled, and the line underneath shows everything that needs attention in one click.',
  },
  {
    target: '[data-tour="pipeline-table"]',
    title: 'Moving someone forward',
    body: "Click a row to see full details, or click its stage to move it; the next stage is always first in the list. If a lead sits too long with no activity, the app raises a task for you automatically instead of letting it go quiet.",
  },
];

export const setupTourSteps = [
  {
    target: '[data-tour="setup-addcontact"]',
    title: 'Add someone by hand',
    body: 'For one-off entries — a lead, client, vendor, or an internal address the app should never treat as a lead.',
  },
  {
    target: '[data-tour="setup-import"]',
    title: 'Import from a spreadsheet',
    body: "Bulk-add contacts from a CSV file. It'll show you a preview and flag any rows with problems before importing.",
  },
  {
    target: '[data-tour="setup-list"]',
    title: 'Your contact list',
    body: 'Everything already in the system. Use the tabs and search to narrow it down; hover a row and click the trash icon to remove it.',
  },
];
