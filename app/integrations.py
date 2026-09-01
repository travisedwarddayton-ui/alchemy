"""Integrations registry.

The systems a business actually runs, each row declaring the LangGraph
extraction node that will pull from it, so a connector is built by adding a node
and flipping a status, never by editing the pipeline.

SEED is exactly that, a seed. It is the estate a mid sized European business
tends to have, and it is meant to be edited down to the systems in front of you
during the first week of an engagement. A row here is a claim that the target
exists, never that the extractor is written: that is what `status` says.

Statuses:
  available   an extractor exists and can be enabled
  planned     the target is registered, the extractor is not written yet
  manual      no API path; the route is upload, which works today

`extraction_mode` records HOW a system will be read, and it matters
commercially, because effort varies by an order of magnitude between them:
  direct      a database we can attach to
  api         a REST or GraphQL API with an extractor to write
  service     an extractor that ALREADY EXISTS in another service in this
              estate. The work is to consume it, not to write it, which is a
              different order of effort again
  on_premise  behind a firewall, no inbound path, needs an export drop
  upload      no programmatic route, the file arrives through the UI

A row may carry a ninth element, an explicit status, because the derived status
can never reach `available`, and a connector another service in this estate
already runs today would otherwise be advertised as work not yet started.
"""
from __future__ import annotations

from typing import Any

from . import db

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS integrations (
    integration_id  VARCHAR PRIMARY KEY,
    name            VARCHAR,
    vendor          VARCHAR,
    category        VARCHAR,
    status          VARCHAR,
    extraction_mode VARCHAR,
    auth_type       VARCHAR,
    graph_node      VARCHAR,
    notes           VARCHAR,
    enabled         BOOLEAN
);
"""

# Registered so a tenant created at request time gets these tables too.
db.register_schema("integrations", SCHEMA_SQL)

# (id, name, vendor, category, extraction_mode, auth, graph_node, notes)
SEED: list[tuple[str, ...]] = [
    # Microsoft estate
    ("m365_sharepoint", "SharePoint", "Microsoft", "Content", "api", "OAuth2 (Graph)",
     "extract_sharepoint", "Contracts, training agreements, correspondence. Largest text volume."),
    ("m365_outlook", "Outlook", "Microsoft", "Communication", "api", "OAuth2 (Graph)",
     "extract_outlook", "Mailboxes. High personal data density, classify before promotion."),
    ("m365_teams", "Teams", "Microsoft", "Communication", "api", "OAuth2 (Graph)",
     "extract_teams", "Channel messages and meeting recordings."),
    ("m365_onedrive", "OneDrive", "Microsoft", "Content", "api", "OAuth2 (Graph)",
     "extract_onedrive", "Personal drives. Shadow spreadsheets live here."),
    ("powerbi", "Power BI", "Microsoft", "Analytics", "api", "OAuth2",
     "extract_powerbi", "Often the substitute for a warehouse. Datasets and reports."),
    ("copilot365", "Microsoft Copilot", "Microsoft", "AI", "api", "OAuth2",
     "extract_copilot_usage", "Usage telemetry for the AI register."),

    # CRM and marketing
    ("salesforce_sales", "Salesforce Sales Cloud", "Salesforce", "CRM", "api", "OAuth2 + Bulk API",
     "extract_salesforce", "Per query API limits make real time impossible. Bulk export job."),
    ("salesforce_mc", "Salesforce Marketing Cloud", "Salesforce", "Marketing", "api", "OAuth2",
     "extract_marketing_cloud", "Email Studio, Journey Builder, Pardot."),
    ("ga4", "Google Analytics 4", "Google", "Analytics", "api", "OAuth2 / service account",
     "extract_ga4", "Governed aggregates, not the raw BigQuery event export."),
    ("google_ads", "Google Ads", "Google", "Advertising", "api", "OAuth2",
     "extract_google_ads", "Spend, impressions, CTR, CPA by campaign."),
    ("meta_ads", "Meta Ads", "Meta", "Advertising", "api", "OAuth2",
     "extract_meta_ads", "Facebook and Instagram. Advantage+ campaigns."),
    ("linkedin_ads", "LinkedIn Ads", "LinkedIn", "Advertising", "api", "OAuth2",
     "extract_linkedin_ads", "B2B acquisition."),

    # Finance, ERP, HR
    ("sage100c", "Sage 100c", "Sage", "Finance", "on_premise", "Windows / RDS",
     "extract_sage_export", "Typically hosted internally. Export drop only, nothing dials in."),
    ("silae", "Silae", "Silae", "Payroll", "api", "API key",
     "extract_silae", "Payroll. Special category risk, expect a deny or hold rule."),
    ("zoho_books", "Zoho Books", "Zoho", "Finance", "api", "OAuth2",
     "extract_zoho", "Small business ledger, often alongside a separate events tool."),

    # Training and operations
    ("digiforma", "Digiforma", "Digiforma", "Training", "api", "API key",
     "extract_digiforma", "Trainee records, attendance, evaluations. Certification evidence."),
    ("wrike", "Wrike", "Wrike", "Project", "api", "OAuth2",
     "extract_wrike", "Campaign plans, briefs, assignment and workload. Holds production timestamps."),
    ("eventmaker", "Eventmaker", "Eventmaker", "Events", "api", "API key",
     "extract_eventmaker", "Event registrations."),
    ("notion", "Notion", "Notion", "Content", "api", "Internal integration token",
     "extract_notion", "Workspace pages and attachments."),

    # Creative and media
    ("adobe_cc", "Adobe Creative Cloud", "Adobe", "Creative", "api", "OAuth2",
     "extract_adobe", "Asset metadata and version history. Source files stay in place."),
    ("figma", "Figma", "Figma", "Creative", "api", "Personal access token",
     "extract_figma", "Design system, components, the charter as built."),
    ("vimeo_ott", "Vimeo OTT", "Vimeo", "Media", "api", "OAuth2",
     "extract_vimeo", "Video library. Metadata and transcripts only, never source files."),
    ("frameio", "Frame.io", "Adobe", "Media", "api", "OAuth2",
     "extract_frameio", "Post production review and approvals."),
    ("youtube", "YouTube", "Google", "Media", "api", "OAuth2",
     "extract_youtube", "Public channel performance."),

    # Web and mail
    ("wordpress", "WordPress sites", "WordPress", "Web", "direct", "MySQL credentials",
     "extract_wordpress", "Shared hosting. Often the only genuine direct database attach in an estate."),
    ("gmail", "Gmail", "Google", "Communication", "api", "OAuth2",
     "extract_gmail", "Where Google Workspace is used alongside M365."),

    # Security and AI
    ("sentinelone", "SentinelOne", "SentinelOne", "Security", "api", "API token",
     "extract_sentinelone", "EDR telemetry for the security posture view."),
    ("n8n", "n8n", "n8n", "Automation", "api", "API key",
     "extract_n8n", "Existing SEO, email triage and support agents."),
    ("claude_usage", "Claude", "Anthropic", "AI", "api", "Admin API",
     "extract_claude_usage", "Seat and usage telemetry for the AI register."),
    ("chatgpt_usage", "ChatGPT", "OpenAI", "AI", "api", "Admin API",
     "extract_chatgpt_usage", "Personal accounts on a public assistant are the usual first finding."),

    # ─── Spain. The dates a gestor's engagement does not cover ──────────────
    # Every row here is read by `sede-engine`, this app's own Node component: it
    # holds the authenticated session and the projectors that turn each source
    # into graph nodes. One app, two runtimes, one ledger. Nothing here is a
    # second product. See docs/ARCHITECTURE_SEDE_MODULE.md.
    ("holded", "Holded", "Holded", "Finance", "service", "Agentic login, or an API key",
     "sede:agents/holded",
     "Spanish accounting: invoices, expenses, VAT, chart of accounts and contacts. Sede signs "
     "the user in and collects the key from Developers, or takes a pasted one.", "available"),
    ("aeat", "AEAT", "Agencia Tributaria", "Spain", "service", "Certificate, session only",
     "sede:agents/aeat",
     "Census, filing history, the notification mailbox, and a calendario of fourteen modelos "
     "with a real recurrence engine. Its obligations become graph nodes grounded in the tax "
     "corpus.", "available"),
    ("dehu", "DEHu", "Punto de Acceso General", "Spain", "service", "Certificate, session only",
     "sede:agents/dehu",
     "Electronic notifications. A notice is legally served when it is deposited, read or not, "
     "which makes this the highest value clock in the estate.", "available"),
    ("segsocial", "Seguridad Social", "TGSS", "Spain", "service", "Certificate, session only",
     "sede:agents/segsocial", "Contribution base, cuota, and the clocks attached to them.",
     "available"),
    ("extranjeria", "Extranjeria", "Ministerio del Interior", "Spain", "service",
     "Certificate, session only", "sede:agents/extranjeria",
     "Residence and permit status. For a foreign run company this is a date the gestor is "
     "almost never engaged for.", "available"),
    ("dgt", "DGT", "Direccion General de Trafico", "Spain", "service",
     "Certificate, session only", "sede:agents/dgt",
     "Vehicle and driving record. Company vehicles carry dates too.", "available"),
    ("ajuntament", "Ajuntament", "Local authority", "Spain", "service",
     "Certificate, session only", "sede:agents/ajuntament",
     "Municipal register and local filings. Local authority, so the portal differs by "
     "municipality.", "available"),

    # Manual. Every estate has at least one of these, and it is usually the one
    # holding the data the business actually runs on.
    ("line_of_business", "Line of business application", "In house", "Internal app", "upload", "n/a",
     "", "The internal system with no API. Upload route until one is exposed."),
]


def ensure_schema() -> None:
    db.execute(SCHEMA_SQL.strip())
    have = {r["integration_id"] for r in db.q("SELECT integration_id FROM integrations")}
    for row in SEED:
        iid, name, vendor, cat, mode, auth, node, notes = row[:8]
        if iid in have:
            continue
        status = row[8] if len(row) > 8 else ("manual" if mode == "upload" else "planned")
        db.insert_values("integrations",
                         [iid, name, vendor, cat, status, mode, auth, node, notes, False])


def listing() -> list[dict[str, Any]]:
    ensure_schema()
    return db.q("""SELECT * FROM integrations
                   ORDER BY category, name""")


def set_enabled(integration_id: str, enabled: bool, actor: str = "admin") -> dict[str, Any]:
    ensure_schema()
    rows = db.q("SELECT name, status FROM integrations WHERE integration_id = ?",
                [integration_id])
    if not rows:
        return {"ok": False, "error": "unknown integration"}
    if rows[0]["status"] == "planned" and enabled:
        db.audit("integration.request", actor, None,
                 {"integration": integration_id, "name": rows[0]["name"]})
        return {"ok": False, "requested": True,
                "error": f"{rows[0]['name']}: extractor not built yet. Request logged."}
    db.update("integrations", integration_id, {"enabled": bool(enabled)})
    db.audit("integration." + ("enable" if enabled else "disable"), actor, None,
             {"integration": integration_id, "name": rows[0]["name"]})
    return {"ok": True, "integration_id": integration_id, "enabled": bool(enabled)}


def summary() -> dict[str, Any]:
    rows = listing()
    return {"total": len(rows),
            "by_status": {s: sum(1 for r in rows if r["status"] == s)
                          for s in {r["status"] for r in rows}},
            "by_mode": {m: sum(1 for r in rows if r["extraction_mode"] == m)
                        for m in {r["extraction_mode"] for r in rows}},
            "enabled": sum(1 for r in rows if r["enabled"])}
