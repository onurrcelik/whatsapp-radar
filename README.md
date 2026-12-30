# WhatsApp Radar

A personal, read-only board that shows what you are dropping in WhatsApp:

- **Waiting on you:** chats where someone expects a reply, things you promised and have not done,
  plans left hanging, and questions asked to you in groups.
- **I'll get back to it:** items you parked for later.
- **Owed to you:** things other people said they would do and have not done.

Each item has a one-line summary, and you can tick it off or park it.

![The board, with made-up data](assets/demo-screenshot.png)

The screenshot uses made-up people and messages.

> The board and the model's summaries come in Turkish (the default) or English: choose under
> Settings on the board. The command line speaks Turkish.

## How it works

1. A Python script copies the WhatsApp desktop app's local SQLite database to a temporary folder,
   opens the copy read-only, and deletes it afterwards. It never connects to WhatsApp: no linked
   device, no QR code, no way to send a message, no read receipts.
2. Messages of the chats you allow are stored in a private database on your Mac.
3. A model reads the recent messages of each chat that changed and returns JSON: does it need a
   reply, what was promised, by whom. Gemma 4 31B on Amazon Bedrock by default, or any other model
   you choose (see "Choosing the model").
4. Optionally, your sent mail and calendar are checked (read-only) so that things you already
   handled by email or by booking a meeting are closed automatically.
5. The board is a local web page served on `127.0.0.1`, behind a random path that only your
   machine knows.

## What you need

- A Mac with the **WhatsApp desktop app** installed and signed in.
- **Python 3.11 or newer.** No packages to install.
- An **Amazon Bedrock API key** with access to `google.gemma-4-31b` in `eu-central-1`.
  Another model or region: set `BEDROCK_MODEL_ID` and `BEDROCK_REGION`.
  Or another model instead: Claude, any OpenAI-compatible service, or one running on your Mac.

## Setup

```bash
git clone https://github.com/onurrcelik/whatsapp-radar.git
```

```bash
cd whatsapp-radar
```

**1. Store your Bedrock key in the macOS Keychain.** The command asks for the key; paste it there,
so it never lands in a file or in your shell history.

```bash
security add-generic-password -s whatsapp-radar-bedrock -a "$USER" -w
```

**2. Choose the chats that must never be read.** The first command lists your chats without reading
any message. The second opens a page in your browser: tick the private chats and confirm.
Nothing is read before you confirm.

```bash
python3 -m radar chats
```

```bash
python3 -m radar pick
```

**3. Tell it your first name,** so it can spot questions addressed to you in groups.

```bash
python3 -m radar name Deniz
```

**4. Build the board.** macOS will ask whether Python may access data from other apps; allow it.
The first run asks the model about every allowed chat with recent activity, so it takes a minute.

```bash
python3 -m radar report
```

**5. Optional: keep it running.** Installs a background service: the board is always available,
refreshes every morning at 09:00 and whenever you open it.

```bash
python3 -m radar install
```

After that, `python3 -m radar open` opens the board.

**6. Optional: the board in its own window.** With the Xcode command line tools installed:

```bash
macapp/build.sh
```

This puts `WhatsApp Radar.app` in `~/Applications`. It only shows the page of the background
service from step 5; it reads nothing itself and needs no permission of its own.

## Gmail and Calendar (optional)

The radar can read the mail you sent and your calendar events to notice things you already handled.
You create your own Google OAuth client, so no one else is involved:

1. In [Google Cloud Console](https://console.cloud.google.com/), create a project and enable the
   **Gmail API** and the **Google Calendar API**.
2. Set up the OAuth consent screen as **External**, leave it in **Testing**, and add your own
   address as a test user.
3. Create an OAuth client of type **Desktop app** and download its JSON file.
4. Connect:

```bash
python3 -m radar google ~/Downloads/client_secret_XXXX.json
```

Both permissions are read-only. In Testing mode Google ends the permission about once a week;
the board then shows a banner with a button to renew it. `python3 -m radar google --off` disconnects.

## Choosing the model

Any model can write the summaries. Under Settings on the board, "Who writes the summaries" lists
four ways to reach one; "Edit" on a card changes its model name. One that is not set up cannot be
chosen.

| Choice | Needs | Messages go to |
| --- | --- | --- |
| Amazon Bedrock (default: Gemma 4 31B) | the Bedrock key from step 1 | Amazon |
| Anthropic API | an Anthropic API key in the Keychain: `security add-generic-password -s whatsapp-radar-anthropic -a "$USER" -w` | Anthropic |
| Claude Code | the `claude` command installed and signed in on this Mac | Anthropic |
| Another model | the address of any OpenAI-compatible service and a model name, entered on the card | that service |

"Another model" covers OpenAI, Gemini, OpenRouter, Groq and the like (for example
`https://api.openai.com/v1`), and models running on your own Mac such as Ollama
(`http://localhost:11434/v1`), in which case nothing leaves the machine. If the service wants a
key, store it with `security add-generic-password -s whatsapp-radar-llm -a "$USER" -w`. The address
must be `https://`, except for `localhost`.

Claude Code is asked as a plain model: no tools, no settings, no MCP servers, in an empty folder,
with nothing saved. Changing the model keeps the summaries already written; only chats with new
messages are put to the new one. The prompts were tuned on Gemma; a much smaller model may judge
worse.

## Privacy

- **Excluded chats** are never read, stored or sent anywhere.
- **What leaves your Mac:** the recent messages of the other chats go to the service of the model you chose
  (Bedrock by default) for analysis, and,
  if Google is connected, the subject and snippet of matching sent mails. Nothing else.
  `python3 -m radar report --no-llm` sends nothing at all.
- **What stays on your Mac:** the message database, your settings and the Google client file live in
  `~/Library/Application Support/whatsapp-radar/`, readable only by your user. Keys are in the Keychain.
- **This repository holds code only.** `.gitignore` and `hooks/pre-commit` keep data and keys out;
  enable the hook with `git config core.hooksPath hooks`.

## Commands

| Command | What it does |
|---|---|
| `python3 -m radar chats` | List chats (reads no message text) |
| `python3 -m radar pick` | Choose and confirm the chats that are never read (also on the board: the crossed-eye button) |
| `python3 -m radar name <name>` | Save how you are addressed in groups |
| `python3 -m radar report` | Read new messages, ask the model, open the board |
| `python3 -m radar open` | Open the board with the data it has |
| `python3 -m radar install` / `uninstall` | Add or remove the background service |
| `python3 -m radar google <client.json>` | Connect Gmail and Calendar, read-only |
| `python3 -m radar status` | Show the state of the exclusion list |

Tests run against a fake database and never touch your WhatsApp files:

```bash
python3 -m unittest discover -s tests
```

## Good to know

- Data is only as fresh as the WhatsApp desktop app: keep it open so it syncs.
- The model can be wrong. It may miss something or close a chat too early, so check against
  WhatsApp now and then.
- Each restart of the background service makes macOS ask for the data permission again.
- This is a personal project, shared as is. It is not affiliated with WhatsApp or Meta.
