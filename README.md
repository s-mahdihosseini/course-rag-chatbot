# Course RAG Chatbot Template

A reusable teaching-assistant chatbot for courses. Students ask questions in Ed Discussion or Slack, and the bot answers from the course materials you index locally with Retrieval-Augmented Generation (RAG).

By default, the bot is course-grounded: if the indexed documents do not contain enough information, it says so instead of inventing an answer from general model knowledge.

## What You Get

- Ed Discussion bot: watches recent threads/comments and replies when tagged.
- Slack bot: replies to channel mentions and optional direct messages.
- Local document ingestion: PDFs, text, Markdown, LaTeX, HTML, code-like text files, and web pages.
- Local vector database: ChromaDB stored in `chroma_db/`.
- Configurable prompt, model, course name, trigger words, and retrieval settings.
- Deployment examples for running 24/7 on a small VPS.

No API keys, course documents, vector database, or bot state are included in this template.

## Project Structure

```text
course-rag-chatbot-template/
+-- bot_ed.py                         # Ed Discussion polling bot
+-- bot_slack.py                      # Slack Socket Mode bot
+-- rag_core.py                       # Shared RAG answer generation
+-- retrieval.py                      # ChromaDB retrieval wrapper
+-- ingest_documents.py               # Document ingestion CLI
+-- check_setup.py                    # Safe setup diagnostic
+-- prompt_template.txt               # Editable course-grounding prompt
+-- requirements.txt                  # Python dependencies
+-- .env.example                      # Environment variable template
+-- .gitignore                        # Keeps secrets/private data out of Git
+-- documents/
|   +-- README.md                     # Put private course files here locally
+-- deploy/
    +-- course-rag-ed.service.example
    +-- course-rag-slack.service.example
```

## Quick Start

### 1. Create a Python Environment

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Use Python 3.10 or newer if possible.

### 2. Create `.env`

```bash
cp .env.example .env
```

Open `.env` and fill in:

```text
COURSE_NAME="Your Course Name"
BOT_NAME="CourseBot"
ANTHROPIC_API_KEY=<paste your Anthropic key here>
```

Then fill either the Ed settings or the Slack settings depending on where you want to run the bot.

### 3. Add Course Materials

Put private course files in `documents/`:

```text
documents/
+-- lecture-01.pdf
+-- lecture-02.pdf
+-- syllabus.md
+-- notes.tex
```

The `documents/` folder is ignored by Git so you do not accidentally publish private course content.

### 4. Index the Materials

```bash
python ingest_documents.py documents/
```

Check what was indexed:

```bash
python ingest_documents.py --list
```

Run a safe setup check:

```bash
python check_setup.py
```

### 5. Run One Bot

For Ed Discussion:

```bash
python bot_ed.py
```

For Slack:

```bash
python bot_slack.py
```

Leave the process running while you test. For production, use the server deployment section below.

## How It Works

1. `ingest_documents.py` reads your course files.
2. It splits text into overlapping chunks.
3. ChromaDB embeds and stores those chunks in `chroma_db/`.
4. When a student asks a question, `retrieval.py` finds the most relevant chunks.
5. `rag_core.py` sends only the retrieved context, conversation reference, and question to the model.
6. The bot posts the answer back to Ed or Slack.

The key teaching guarantee lives in `prompt_template.txt` and `rag_core.py`: the model is instructed to answer only from retrieved course context and to return `NOT_IN_COURSE_MATERIAL` when the answer is missing.

## Environment Variables

Common settings:

| Variable | Purpose |
| --- | --- |
| `COURSE_NAME` | Display name for your course. |
| `BOT_NAME` | Friendly bot name used in Slack help and prompts. |
| `ANTHROPIC_API_KEY` | API key for Claude. Required. |
| `ANTHROPIC_MODEL` | Anthropic model name. Update this if you prefer a different current model. |
| `ALLOW_GENERAL_FALLBACK` | Keep `false` for course-only answers. |
| `PROMPT_PATH` | Prompt file path. Defaults to `prompt_template.txt`. |
| `RETRIEVAL_RESULTS` | Number of chunks retrieved per question. Default: `4`. |
| `CHROMA_DB_PATH` | Local vector database path. Default: `./chroma_db`. |
| `CHROMA_COLLECTION` | Chroma collection name. Default: `course_materials`. |

Ed settings:

| Variable | Purpose |
| --- | --- |
| `ED_BASE_URL` | Ed base URL, usually `https://us.edstem.org`. |
| `ED_TOKEN` | Ed bearer token for the bot account. |
| `ED_COURSE_ID` | Numeric Ed course ID. |
| `POLL_SECONDS` | How often to scan for new posts. |
| `BOT_TRIGGER` | Text trigger such as `@bot`. |
| `BOT_TRIGGERS` | Optional comma-separated triggers. Overrides `BOT_TRIGGER` when set. |
| `CONTEXT_WINDOW` | Number of recent comments included for reference. |
| `BOT_REPLY_PRIVATE` | Whether Ed replies should be private. |
| `STATE_DB_PATH` | SQLite file used to avoid duplicate replies. |

Slack settings:

| Variable | Purpose |
| --- | --- |
| `SLACK_BOT_TOKEN` | Slack bot token. |
| `SLACK_APP_TOKEN` | Slack app-level token for Socket Mode. |
| `SLACK_ALLOW_DMS` | Whether direct messages are answered. |
| `MAX_HISTORY_TURNS` | In-memory conversation turns kept per Slack user. |

## Ed Discussion Setup

1. Create or choose a dedicated Ed account for the bot if your course policy allows it.
2. Add that account to the course.
3. Get the Ed base URL, bearer token, and numeric course ID.
4. Put those values in `.env`:

```text
ED_BASE_URL=https://us.edstem.org
ED_TOKEN=<paste the Ed bearer token here>
ED_COURSE_ID=12345
BOT_TRIGGER=@bot
```

5. Start the bot:

```bash
python bot_ed.py
```

Students can ask by including the trigger in a thread or comment:

```text
@bot Can you explain the Euler equation from lecture 3?
```

Notes:

- This bot uses Ed's web API behavior. Confirm that your use follows your institution's policies.
- The local SQLite state file prevents duplicate replies after restarts.
- If you change trigger words, update `.env` and restart the bot.

## Slack Setup

1. Create a Slack app for your workspace.
2. Enable Socket Mode.
3. Create an app-level token for Socket Mode.
4. Add bot scopes such as `app_mentions:read`, `chat:write`, `im:history`, and `commands` if you want slash commands.
5. Install the app to the workspace.
6. Put the tokens in `.env`:

```text
SLACK_BOT_TOKEN=<paste the Slack bot token here>
SLACK_APP_TOKEN=<paste the Slack app token here>
```

7. Start the bot:

```bash
python bot_slack.py
```

Students can mention the bot in a channel or send a direct message:

```text
@CourseBot What does the lecture say about fiscal multipliers?
```

Optional slash commands:

- `/coursebot_help`
- `/coursebot_reset`

If you enable slash commands in Slack, point them at the same app. Socket Mode handles the delivery; you do not need to expose a public HTTP endpoint.

## Managing Course Materials

Add or update all local files:

```bash
python ingest_documents.py documents/
```

Add one file:

```bash
python ingest_documents.py documents/lecture-05.pdf
```

Add a web page:

```bash
python ingest_documents.py https://example.edu/course/reading
```

List indexed chunks:

```bash
python ingest_documents.py --list
```

Clear and rebuild the database:

```bash
python ingest_documents.py --clear
python ingest_documents.py documents/
```

For a non-interactive server rebuild:

```bash
python ingest_documents.py --clear --yes
python ingest_documents.py documents/
```

## Customizing the Bot

Edit `prompt_template.txt` for course-specific behavior. Good things to include:

- Course title and role of the bot.
- What counts as authoritative material.
- Expected citation style.
- Whether to answer mathematically, intuitively, or both.
- What the bot should do when material is missing.

Keep this line or an equivalent strict rule if you want course-only answers:

```text
If the course context does not contain enough information to answer, respond with exactly:
  NOT_IN_COURSE_MATERIAL
```

To retrieve more context per answer, change:

```text
RETRIEVAL_RESULTS=6
```

More chunks can improve coverage but may make answers slower and less focused.

## Deploying on a Small Server

A small Linux VPS is usually enough for a course bot. Providers such as Hetzner Cloud, DigitalOcean, Linode, and similar services offer low-cost instances that can run this project 24/7.

Example Ubuntu setup:

```bash
sudo apt update
sudo apt install -y git python3-venv python3-pip
```

Clone your GitHub repository:

```bash
sudo mkdir -p /opt/course-rag-chatbot
sudo chown "$USER":"$USER" /opt/course-rag-chatbot
git clone https://github.com/your-org/your-repo.git /opt/course-rag-chatbot
cd /opt/course-rag-chatbot
```

Install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Configure secrets:

```bash
cp .env.example .env
nano .env
```

Upload course files to `documents/`, then index them:

```bash
python ingest_documents.py documents/
python check_setup.py
```

### Run Ed Bot with systemd

Edit the example service if your path is not `/opt/course-rag-chatbot`, then:

```bash
sudo cp deploy/course-rag-ed.service.example /etc/systemd/system/course-rag-ed.service
sudo systemctl daemon-reload
sudo systemctl enable --now course-rag-ed
sudo systemctl status course-rag-ed
```

Watch logs:

```bash
sudo journalctl -u course-rag-ed -f
```

### Run Slack Bot with systemd

```bash
sudo cp deploy/course-rag-slack.service.example /etc/systemd/system/course-rag-slack.service
sudo systemctl daemon-reload
sudo systemctl enable --now course-rag-slack
sudo systemctl status course-rag-slack
```

Watch logs:

```bash
sudo journalctl -u course-rag-slack -f
```

Run only the integration you need. If you run both Ed and Slack, they can share the same indexed `chroma_db/`.

## Publishing to GitHub Safely

Before your first public push, check:

```bash
git status
python check_setup.py
```

Do not commit:

- `.env`
- `documents/` course files
- `chroma_db/`
- `*.sqlite` state files
- logs, caches, or reports

The included `.gitignore` already excludes those. For extra caution, run a local search before publishing:

```bash
rg -n "sk-ant-[A-Za-z0-9_-]{20,}|xox[baprs]-[A-Za-z0-9-]{20,}|xapp-[A-Za-z0-9-]{20,}" .
```

The command should return no real tokens. The example environment file should contain variable names only, not real values.

## Troubleshooting

Bot says it cannot find the answer:

- Make sure the relevant material is in `documents/`.
- Run `python ingest_documents.py documents/`.
- Check `python ingest_documents.py --list`.
- Ask with the lecture, reading, or concept name if the question is ambiguous.

`ANTHROPIC_API_KEY is missing`:

- Copy `.env.example` to `.env`.
- Add the real key to `.env`.
- Restart the bot.

Slack bot does not respond:

- Confirm Socket Mode is enabled.
- Confirm the bot is installed to the workspace.
- Invite the bot to the channel.
- Check `SLACK_BOT_TOKEN` and `SLACK_APP_TOKEN`.
- Watch the terminal or `journalctl` logs.

Ed bot repeats or skips replies:

- Check `STATE_DB_PATH`.
- Delete the local state SQLite file only if you intentionally want the bot to reconsider old posts.
- Confirm `BOT_TRIGGER` or `BOT_TRIGGERS` matches what students type.

First ingestion is slow:

- Chroma may download or initialize an embedding model the first time.
- Large PDFs can take a few minutes.

## Suggested Public Repo Description

Course-grounded RAG chatbot for Ed Discussion and Slack. Add your documents, index them locally, configure API keys, and run a teaching assistant bot that answers only from course materials.
