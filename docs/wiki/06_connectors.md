# 6. Connectors

A connector knows how to read one kind of source. The sync scheduler does everything else:
scheduling, hashing, embedding, storing, error reporting.

## Before you connect a source

Connecting a source copies its content into the index, where everyone with access to the source's
projects can find it. Every source therefore records three things:

| Field | Meaning |
|---|---|
| Classification | `public`, `internal` (default), `confidential` or `restricted` |
| Steward | the person responsible for the content: who to ask whether it belongs here |
| Purpose | why it is indexed, and for whom |

With `governance.require_source_approval: true` an administrator must approve a source before it
is ever synced:

```mermaid
stateDiagram-v2
    [*] --> Awaiting: source created (steward required)
    Awaiting --> Approved: administrator approves
    Awaiting --> Awaiting: sync requested (refused, 409)\nscheduler skips it and notes why
    Approved --> Awaiting: credentials, scope or classification changed
    Approved --> Approved: renamed, rescheduled, steward or purpose edited
    Approved --> Syncing: scheduled or manual sync
    Syncing --> Approved
```

- A source classified above `governance.max_classification` cannot be approved.
- Sources that existed before this feature count as approved, so turning the rule on later does
  not stop running syncs.
- Uploaded files are indexed as they arrive; the upload is recorded as approved by the uploader.
- Approval writes a `source_approved` audit entry.

Check with the content's owner, and review the service's API terms, before connecting anything
that holds personal data or customer data.

## Supported sources

| Add Source → | Connects to | Credentials | Indexed as |
|---|---|---|---|
| **GitHub** | repositories | optional token (required for private repos) | code |
| **Slack** | channels | bot token `xoxb-…` and channel **IDs** | slack |
| **Web pages** | public pages, sitemaps, feeds | none | wiki |
| **Confluence** | spaces | site URL, account email, API token, space keys | wiki |
| **Documents** | uploaded PDF, Word, PowerPoint, Excel, Markdown, text, images | none | custom |
| **Audio & video** | uploaded recordings, transcribed to text with timestamps | none | custom |
| **Google Drive** | folders | service-account JSON key, folder IDs | custom |
| **Jira** | projects | site URL, account email, API token, project keys | custom |
| **Linear** | teams | API key, team IDs | custom |

Notion is supported by the wiki connector through the API (`platform: notion`,
`database_ids`), without a form in the UI yet.

## How a connector plugs in

```mermaid
classDiagram
    class Connector {
        <<protocol>>
        configure(config)
        fetch(watermark) AsyncIterator
        transform(doc) list
        get_watermark() dict
        close()
    }
    Connector <|.. SlackConnector
    Connector <|.. GitHubConnector
    Connector <|.. WikiConnector
    Connector <|.. CustomConnector
    Connector <|.. JiraConnector
    Connector <|.. LinearConnector
    Connector <|.. GoogleDriveConnector
```

`source_type` selects the connector; for `custom` sources `config.provider` picks between URLs,
Google Drive, Jira and Linear; for `wiki` sources `config.platform` picks between crawling,
Confluence and Notion.

## Sync lifecycle

```mermaid
stateDiagram-v2
    [*] --> idle
    idle --> running: schedule due or Sync now
    running --> idle: finished — watermark saved
    running --> error: connector raised
    error --> running: next schedule or Sync now
    running --> idle: watchdog reset after stale timeout
```

Schedules are *every 15 min*, *30 min*, *1 hour*, *6 hours*, *24 hours* or *manual*. A failed
sync stores its message on the source (shown in the UI) and raises a notification. Every HTTP
call a connector makes is retried on rate limits and transient errors.

## What happens when something is deleted at the source

A sync fetches what *changed*. A page, issue, file or message that was deleted (or moved out of
scope, or that the connecting account can no longer see) is not a change the source reports, so
Nexus checks for it separately: it asks the source for everything that exists now and removes the
indexed documents that are no longer there. This is called a **reconcile**.

```mermaid
flowchart TD
    T["Every 24th successful sync, or an administrator clicks Check now"] --> L[Ask the source what exists now]
    L --> E{Listing failed or cut short?}
    E -->|yes| W[Remove nothing, record a warning]
    E -->|no| Z{Listed nothing, but documents are indexed?}
    Z -->|yes| W
    Z -->|no| M[Missing = indexed documents not in the listing]
    M --> F{More than half of the source missing?}
    F -->|"yes, not forced"| W
    F -->|"no, or forced by an administrator"| D[Delete their rows]
    D --> G[Drop graph facts drawn from them and entities nothing cites any more]
    G --> C[Invalidate cached answers for the source's projects]
    C --> A[Audit entry source_reconciled with counts]
```

| Source | How the current contents are listed |
|---|---|
| Confluence | every page id in the configured spaces (ids and links only, never page bodies) |
| Jira | every issue key matching the source's projects and JQL |
| GitHub | the file tree of each repository's default branch; a tree GitHub cut short counts as a failed listing |
| Google Drive | every file under the configured folders that is not in the bin |
| Slack | Slack does not report deletions. With `sync.slack_reconcile_days: N` the last N days are read again and messages no longer returned are removed; older messages are never touched. Off by default. |
| Web pages, uploads, Notion, Linear, local paths | not reconciled. A URL crawl already replaces its pages on every sync. |

- **When:** after every `sync.reconcile_every_n_syncs` successful syncs (default 24; 0 turns the
  automatic check off), and on demand: open the source's details and choose **Check now**, or
  `POST /api/sources/{id}/reconcile` (administrators).
- **Safety:** a pass that would remove more than `sync.reconcile_max_delete_fraction` of a source
  (default half) removes nothing and leaves a warning on the source — usually the credentials
  lost access rather than the content being gone. An administrator can confirm with **Remove
  anyway** (`?force=true`).
- **Never at the same time as a sync:** a reconcile takes the source's sync slot; a sync or a
  second reconcile started meanwhile is refused with `409`.
- The source's details show when it was last checked and how many documents that removed.

## Slack

```mermaid
sequenceDiagram
    participant N as Nexus
    participant S as Slack API
    N->>S: conversations.history (channel, oldest = watermark)
    S-->>N: messages (paged)
    loop each thread parent
        N->>S: conversations.replies (paged)
        S-->>N: full thread
        N->>N: distill thread → question / summary / resolution
    end
    N->>N: watermark = time this sync started
```

- **Needs:** scope `channels:history` (plus `groups:history` for private channels), and the bot
  must be a member of each channel — `/invite @your-bot`.
- **Use channel IDs** (start with `C` or `G`), not names. Open the channel → click its name →
  the ID is at the bottom.
- Threads become one document each, summarised by the `distill` model so that a search finds
  the question a thread answered.

## Jira

- **Cloud:** site URL (`https://acme.atlassian.net`), the account email, and an API token from
  id.atlassian.com → Security → API tokens.
- **Server / Data Center:** site URL and a personal access token; leave the email empty.
- Each issue becomes one document: title, description, comments, with status, assignee, labels
  and link as metadata. Leave project keys empty to index everything the account can see.

```mermaid
flowchart TD
    A[Sync] --> B["GET /rest/api/3/search/jql (Cloud)"]
    B -->|200| P[Page with nextPageToken until isLast]
    B -->|404 / 405 / 410| C["GET /rest/api/2/search (Server / Data Center)"]
    C --> O[Page with startAt until total]
    P & O --> D[Issue → document]
```

Incremental syncs ask for `updated >= "<watermark minus one day>"`. JQL reads dates in the API
user's own timezone, which Nexus cannot see, so it overlaps by a day; unchanged issues are
skipped by content hash.

## Confluence

- **Cloud:** site URL (the `/wiki` part is added for you), account email, API token.
- **Data Center:** base URL and a personal access token; leave the email empty.
- **Space keys** are the short codes in a space's URL (`ENG`), not display names.
- Pages are found with a CQL search per space, filtered by last-modified time, following the
  API's own "next" links. The page title is prepended to the content; code blocks are kept.
- An API error fails the sync with a message saying what to fix. A source that cannot read
  Confluence never shows as a successful sync of zero pages.

A crawled *web page* source cannot read anything behind a login. For a private wiki, use the
Confluence integration.

## Test connection

"Test connection" runs the same calls a sync would make, cheapest first, and shows each step.

```mermaid
flowchart LR
    A[Authenticate] --> B[Check each channel / project / space / repo]
    B --> C[Run one page of the real sync query]
    C --> R{All passed?}
    R -->|yes| OK[✓ ready to sync]
    R -->|no| FIX[✗ step + what to do about it]
```

| What you see | What to do |
|---|---|
| Slack: *the bot is not a member* | `/invite @your-bot` in that channel |
| Slack: *use the channel ID, not its name* | copy the ID from the channel's details |
| Slack: *the token lacks a required scope* | add the scope under OAuth & Permissions, reinstall the app |
| Jira / Confluence: *authentication failed* | on Cloud use email + API token (not your password); on Data Center a personal access token with no email |
| Jira: *rejected the query* | check the project keys |
| Confluence: *no pages visible* | check the space key and the account's access to it |
| Web page: *needs a login* | use the matching integration instead of crawling |

A saved source can be re-tested with its stored credentials — no need to paste the token again.

## Web pages and files

A URL is fetched once, and what the server sends back decides how it is read, not how the address
ends. A `.xml` file can be a sitemap or a feed; a download link can be a PDF.

```mermaid
flowchart TD
    U[URL] --> G["Fetch: every redirect checked against the ingestion policy, 10 MB cap"]
    G -->|"404 / 410, 5xx, timeout"| X[Recorded as failed - never indexed]
    G -->|200| K{What came back?}
    K -->|HTML| T[Text extraction]
    T -->|too little text, browser installed| H[Headless browser]
    K -->|RSS / Atom| L[Its entries]
    K -->|"sitemap, index, .gz"| L
    L --> G
    K -->|PDF, Word, PowerPoint, Excel| P[Same parsers as uploaded files]
    K -->|plain text, Markdown| C
    T & H & P --> C[Clean, chunk, index]
    F[Uploaded file] --> P
```

- **One page, one document.** A page is stored under the address it finally loaded from, or its
  `<link rel="canonical">` on the same site. `…/guide`, `…/guide/` and `…/guide/#install` are
  the same document.
- **Errors are never indexed.** A page answering 404, 500 or a login prompt is not text to search;
  the browser is used only for a page that loaded fine but has almost no text without JavaScript.
- **A failed read keeps what was there.** If any URL of a source cannot be read this time
  (timeout, server error, rate limit), the sync saves what it did read, keeps everything indexed
  from the others, and shows the source as failed with the list of URLs and reasons. Pages are
  removed only after a sync that read every URL: then a page no longer linked, or one answering
  404 or 410, is really gone.
- **Limits.** `max_pages` (default 50) is capped at 500. Sitemap indexes are followed up to 50
  sitemap files.
- Feeds and sitemaps are parsed without expanding XML entities or fetching anything they name
  outside the ingestion policy.

### How documents keep their structure

Whether a document is uploaded, fetched by URL or read from a folder, it becomes Markdown that
keeps what retrieval needs:

| Source | Headings | Tables | Where it is |
|---|---|---|---|
| Web page | the page's headings, including titles styled as paragraphs (`<p class="Heading2">`, as help-site generators write them); the page title is the root | HTML tables | the page's final or canonical address |
| PDF | lines set clearly larger than the body text | ruled tables, read in place, not as loose words | page |
| Word | heading styles; list items | every table, in document order | - |
| PowerPoint | each slide's title | slide tables; speaker notes kept | slide |
| Excel | each sheet's name | each sheet as a table | sheet |

Every chunk starts with its heading path (`CHANNEL SHEET: OTTO MARKET > DATA EXCHANGE TIMES`),
so a passage found on its own still says what it is about. A table always starts its own chunk
with its section (a long one is split by rows, header repeated), instead of being appended to
whatever section came before it. Citations show the page or slide ("Travel policy · page 12"), and
a cited PDF on the web opens at that page.

```mermaid
flowchart LR
    D[Document] --> M["Markdown: headings, tables, page / slide markers"]
    M --> C[Chunks: heading path first; each table on its own]
    C --> L[Page or slide recorded on each chunk]
    C -->|table, describe_tables on| T[Two to four sentences from the distill model, added to the chunk]
    L & T --> E[Embedded and indexed]
    E --> A["Answer cites: name · page 12"]
```

**Describing tables (optional).** A grid of names and numbers matches a question asked in words
poorly. With `ingestion.describe_tables: true` the distill model writes two to four sentences
about each table (what it shows, its key values and extremes) and they are indexed with the table,
which stays in the chunk so answers quote the real figures. Off by default: it sends table
contents to the distill provider and costs one call per table, at most
`ingestion.describe_tables_max_per_sync` (200) per sync or upload. An unchanged table is not
described again.

Pages behind a sign-in cannot be crawled - the crawler has none of your browser's cookies. Use
the Confluence, Notion or Jira integration instead.

The headless-browser path (for pages that need JavaScript, and deep crawls; it reads iframes, so
framed help sites work) and OCR are optional
extras (`requirements-optional.txt`); without them everything else above still works.

## Audio and video

Upload a recording under **Add Source → Audio & video**. Nexus turns the speech into text and
indexes it like any document; answers cite the moment something was said.

```mermaid
sequenceDiagram
    participant U as You
    participant A as Upload API
    participant T as Transcriber
    participant E as Embedding model
    participant D as Database
    U->>A: upload meeting.mp4
    A->>D: store file, mark source "processing"
    A-->>U: accepted — processing
    A-)T: transcribe (background)
    T--)A: timed segments
    A->>A: group segments into chunks, each starting [mm:ss]
    A->>E: embed chunks
    A->>D: store rows with start / end seconds, mark "ready"
    U->>A: poll status → Ready · 42:10
```

| | |
|---|---|
| **Formats** | audio: mp3, wav, m4a, aac, ogg, opus, flac, aiff — video: mp4, mov, mkv, webm, avi, m4v, mpeg |
| **Size** | up to `ingestion.transcription.max_upload_mb` (500 MB) per file |
| **Where it runs** | `provider: local` (default) transcribes on your machine with a Whisper model — no key, nothing leaves the box. `provider: openai` sends the audio to a hosted endpoint (any OpenAI-compatible one via `base_url`) |
| **Model** | local: `tiny`, `base` (default), `small`, `medium`, `large-v3` — larger is more accurate and slower. The model downloads once on first use |
| **Language** | detected automatically, or fixed with `language: "en"` |
| **Time** | on-device, roughly a tenth to a third of the recording's length, depending on model and hardware |
| **If it fails** | the file shows the reason and a **Try again** link; nothing stays stuck in "processing" |

![Add Source: audio and video](images/add-source-media.png)

A hosted endpoint accepts at most 25 MB per request, so larger files are first reduced to a
compact audio track and split — that step needs `ffmpeg` installed. Local transcription reads
audio and video containers itself and does not.

Each chunk is stored with its time span (`start_seconds`, `end_seconds`) and a link of the form
`upload://meeting.mp4#t=754`. Recordings are transcribed once on upload; they are not re-synced
on a schedule. Recordings at a URL (video platforms, meeting tools) are not fetched — download
the file and upload it.

## Writing a connector

1. Implement the protocol above in `backend/app/connectors/<name>.py`. Yield `RawDocument`s
   from `fetch`; use `chunk_text` and `chunks_to_rows` in `transform`. Create your HTTP client
   with `transport=RetryingTransport()`.
2. Raise on API errors with a message a person can act on.
3. Return a watermark that marks where this sync *started*.
4. If the source can enumerate what exists, add `list_refs()`: an async iterator of every current
   document's `source_ref`, exactly as `fetch` writes it. Raise (`ListingIncomplete`) rather than
   yield part of a listing — whatever is absent gets deleted.
5. Register it in `backend/app/sync/scheduler.py`, list its secret fields in
   `backend/app/secrets/vault.py`, and add its checks to `backend/app/connectors/validate.py`.
6. Add a contract test: fake the vendor API with `httpx.MockTransport` and assert on the requests
   your connector sends as well as the documents it yields
   (`backend/tests/test_connector_contracts.py`).
