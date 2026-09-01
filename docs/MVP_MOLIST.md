# The MVP, and it is Molist

**Travis, 2026-09-01, pointing at `Molist_Proposal_Travis_Dayton.pdf`: "this is
the MVP use case we have to address."**

That proposal was sent on 24 August 2026 to a small Barcelona property operation,
at 3,000 euros for month one and 3,000 a month after, month to month. It is the
first thing this product has to be true for, so its page one is the requirement
list and this document maps each row to what exists.

## The finding that should shape the build

Page one has six rows. They read as six jobs. **They are one data structure.**

| The row | What it actually is |
|---|---|
| Access | a register of accounts, and who holds each one |
| Subscriptions | a register of what renews, when, and what it costs |
| Data and storage | where the evidence for all of it lives |
| Holded | tax dates going "into the alert feed" |
| Employees | the Holded setup read a second way, explicitly not a second project |
| Properties | documents that expire quietly |

A thing, an owner, a date that costs money when it passes, and the evidence it
came from. Four rows of a proposal, one register. Building four features here
would be building the same thing four times and maintaining four of them.

## The sentence that specifies the feed

Quoted from the Properties row, because it is the acceptance criteria:

> "One feed of warnings at **90, 30 and 7 days** for every date that costs money
> when it passes: property documents, tax deadlines, renewals, insurance. Energy
> certificates run **10 years, 5 at rating G**, and a second occupancy cédula in
> Catalonia runs **15**."

Those three durations are in `register.DERIVATIONS`, each carrying the rule that
produced it, because a date this system asserts has to be answerable for.

## What exists now, and what does not

| The row | State |
|---|---|
| Data and storage | **Built.** Ingest anything, classify it, govern it, one store per tenant. Google Drive is authorised at sign in, though nothing reads it yet |
| Access, who can reach what | **Half.** The governance report answers what the ASSISTANT reached and was refused, on the chain. The register of human accounts and who holds them is an `access_review` kind and nothing populates it |
| Properties, subscriptions, tax dates | **Built today**, `app/register.py`: add, confirm, sweep, alert, all on the chain |
| Holded, the payments and the instructions | **Not built.** The connector exists in `sede-engine`; the "enter it correctly once and leave a written instruction" work is consulting, not software |
| Employees, hours against jobs | **Not built**, and per the proposal it is the Holded setup read a second way rather than a separate build |
| Subscription discovery | **Not built.** Today someone types them in. Reading them out of mail is the obvious next step and it is why the Gmail scope is asked for at sign in |

## The two rules the register lives by

**The model proposes, a person confirms.** Every date in every document is
already extracted. Most are not obligations: the day it was signed, a meter
reading, a birthday. `propose_from_documents` lands them as `proposed`, and
**the sweep only alerts on items a person confirmed**. A feed that cries wolf is
muted within a week, and a muted feed is worse than no feed because everyone
believes it is on.

**A threshold fires once.** The thresholds already sent are on the row, so a
sweep is idempotent and a restart does not re-alert. The first version stored
overdue as `-1` and parsed with `isdigit`, which is False for `"-1"`, so the
overdue flag never persisted and the feed re-sent it every sweep. The test caught
it before anyone saw it.

## Verified, running, against the live container

    POST /api/register    cedula, due 2026-11-20   -> open
    POST /api/register    Adobe annual, due 09-25  -> open
    GET  /api/register/due   24 days Adobe, 80 days cedula, soonest first
    POST /api/register/sweep 3 alerts: Adobe crossed 90 and 30, cedula crossed 90
    POST /api/register/sweep again -> 0 alerts
    chain 23 entries, intact

`tests/test_register.py`: 26 checks, including that a proposed item never alerts,
that a threshold fires exactly once, that overdue is said once and plainly, and
that an ambiguous date like `03/04/2027` is refused rather than guessed.

## What to build next, in order

1. **The sweep on a timer.** It is idempotent and it is a one line cron; without
   it somebody has to press a button, which is not a feed.
2. **Somewhere for the alert to go.** The chain is the record, not the
   notification. Mail is the obvious first channel and the studio mailer already
   exists in the readiness diagnostic.
3. **Subscription discovery from Gmail.** The scope is already granted at sign
   in. A renewal notice is a mail, and reading them is how the Subscriptions row
   stops being data entry.
4. **Drive ingest**, same reasoning, for the Data and storage row.
5. **The access register**, which is a list of accounts and holders and needs no
   model at all.
