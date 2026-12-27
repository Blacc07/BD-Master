# Telegram human handoff

BD Master hands saved service-prospect opportunities to a Telegram group for a
human to inspect and conduct any outreach. Telegram is an internal handoff only:
the bot never messages prospects, sends email, places trades, or initiates
payments.

## Workflow

1. Discovery and evidence research run as configured.
2. Service-specific prospect opportunities are persisted in the BD Master SQLite
   database and exported to `data/service-prospects.csv`.
3. When Telegram credentials are configured, the workflow sends one concise
   message for each opportunity not previously delivered to that group.
4. Successful sends are recorded in the same SQLite database in
   `telegram_delivery_log`. A retry skips already-delivered opportunities.
5. The CSV and readiness report remain available as workflow artifacts.

Every message includes the company, website, service/opportunity type, status,
evidence confidence, available decision-maker candidate count, next step and
opportunity ID. Candidate contacts are explicitly labelled unreviewed. Every
message states that outreach is not authorized.

## Group setup (when ready)

1. Create a private Telegram group for the human business-development team.
2. Create a Telegram bot using Telegram's official BotFather and add that bot to
   the group with permission to post messages.
3. Obtain the bot token and the group's chat ID. Keep both private.
4. Add these as GitHub Actions **environment secrets** to the existing
   `production-state` environment:
   - `BD_MASTER_TELEGRAM_BOT_TOKEN`
   - `BD_MASTER_TELEGRAM_CHAT_ID`
5. Dispatch the `daily-discovery` workflow on `main`.

Do not put the token or chat ID in source code, commits, workflow logs, issues,
or ChatGPT messages. The bot token is used only by the workflow runtime. If
either secret is absent, the Telegram handoff is skipped and lead discovery,
database persistence and CSV artifact generation continue normally.

## Delivery behaviour and limitations

- One Telegram message is sent per service opportunity, not per company. A
  company may legitimately have separate HFT/market-making, CEX/DEX liquidity,
  and crypto-payment opportunities.
- Delivery is idempotent per opportunity and destination, using the database
  delivery ledger. Changing the group causes existing opportunities to be
  delivered to the new destination.
- A failed send stops the handoff step; already successful messages remain
  recorded, so the next run resumes without resending them.
- The group is for human review and outreach coordination. A lead being sent
  does not mean it is approved, verified for contact, or authorized for outreach.
- The workflow must continue to persist the updated encrypted SQLite database
  after delivery so the delivery ledger survives future runs.
