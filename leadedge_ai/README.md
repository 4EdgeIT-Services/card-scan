# LeadEdge AI for Odoo 20

Scan a business card with AI, research the company, and turn the card into a CRM lead and/or contact.

## How it works in Odoo

1. **CRM → Sales → LeadEdge AI → Card Scans → New.** Add the front photo (the back is optional). On a phone, the upload button opens the camera. Odoo resizes photos larger than 1600 px.
2. **Read Card** fills in the details:
   - The AI is told to copy only what is printed and never to invent details.
   - Emails are lowercased, and duplicate phone numbers and emails are removed.
   - Phone numbers are formatted for the card's country (this needs the `phonenumbers` Python library, which Odoo recommends; without it, numbers are kept as printed).
   - Names printed in all capitals or all lower case are fixed ("JOHN o'neil" → "John O'Neil"). Names that already mix cases ("McDonald", "DeVries") are kept as printed.
   - If the card shows only an organisation, the company is filled in and the person name is left empty.
   - If the photo doesn't look like a business card, a red warning appears on the scan.
   - If no website is printed, it is guessed from the email domain. Personal mail domains (Gmail, Yahoo, Outlook…) are ignored.
   - The card is read by the **card reading provider** chosen in Settings. An optional **fallback provider** (Settings → Card reading → Advanced, off by default) is used when the first one isn't set up, fails or hits its limit.
   - Country and state are matched against Odoo's own country and state lists. Only an exact, single match is kept.
3. **Research Company** writes 10 findings with confidence levels and source links: LinkedIn, background, overview, industry, founding year, employees, revenue, subsidiaries, management and products.
   - With **OpenAI, Claude or Gemini** as the research provider, the AI searches the web itself, so no Tavily key is needed. You can still choose Tavily in Settings.
   - With **Groq or a custom provider**, three Tavily web searches run first and the AI writes the findings from those results.
4. **Classify** runs automatically after research and can also be run by hand. It uses the research provider:
   - **Industry** is picked from Odoo's own industry list.
   - **Designation level** is picked from the Designation Levels list (Bottom, Mid, Senior, CXO).
   - Functional directors (Sales Director, Technical Director…) are always Senior. A bare "Director" is left empty.
   - Every ID the AI returns is checked against the database before it is saved.
5. If the card might already be in Odoo (same email, phone or company), a warning appears and the **Similar Records** tab lists the matches. Phone numbers match even when written differently ("0711 / 1234567" and "+49 711 1234567"). Click **Use this contact** on a match to link the scan to it instead of creating a new contact.
6. **Create Lead** and **Create Contact** fill in the Odoo fields, attach the card photos, and write the extra details and research into the notes. The contact is placed under its company, which is created if it doesn't exist yet. The lead's salesperson is the user who scanned the card.
7. **Create Contact** reuses an existing contact with the same name and the same email or phone. The card photos and research go onto that contact's chatter. A matching email or phone alone isn't enough, because shared addresses like sales@… belong to many people.

### Bulk upload and background processing

Back from a trade show with a stack of cards? Use **Bulk Upload** (on Card Scans, or CRM → Sales → LeadEdge AI → Card Uploads).

- Add one photo per card (JPEG, PNG or WebP). Tick **Front and Back Photos** if each card has two photos: they are paired in file name order (IMG_0001 front, IMG_0002 back, and so on).
- Choose how far the cards go on their own: **Read the card**, **Read and research**, or **Read, research and create a lead**. The default comes from Settings → Background processing.
- Each photo becomes a scan, processed one at a time by the scheduled action *LeadEdge AI: Process Queued Scans*. The browser never waits, so long AI calls can't time out the page.
- When the whole upload is done, the uploader gets an Odoo inbox message (or an email, depending on their notification preference) and a pop-up with the totals.
- A lead is created only when the card is clearly readable and no similar lead exists, including leads owned by colleagues. If the person is already a contact (same name and email or phone), the lead is linked to that contact. Every other card is marked **Needs Review**.
- If a step fails, only that step is undone: a card that was read but couldn't be researched keeps what was read. Failed cards show the reason. **Retry** (on the scan) or **Retry Failed** (on the upload) picks up where they stopped.
- Usage limits (HTTP 429) and timeouts pause the queue instead of failing every remaining card. It tries again after 2 minutes, then 4. A card that hits the limit 3 times is marked failed.
- **Process in Background** does the same for scans you already have: select them in the list, or use the button on a scan.

Login, users, sessions and file storage come from Odoo itself. Access follows the CRM users' existing Sales levels:

| Sales level | What they can do in LeadEdge AI |
|---|---|
| User: Own Documents Only | See only their own scans and uploads |
| User: All Documents | See everyone's scans and uploads |
| Administrator | Also manage Designation Levels and the LeadEdge AI settings |

Where to find things:
- **Settings:** Settings → CRM → LeadEdge AI
- **Designation levels:** CRM → Configuration → Designation Levels

## Odoo 20 differences I had to work around

Odoo 20 changed several core APIs, and older Odoo examples and docs still show the old ones:

| Area | Before Odoo 20 | Odoo 20 |
|---|---|---|
| Stored settings (`ir.config_parameter`) | `get_param` / `set_param` | Typed methods: `get_str`, `get_bool`, `get_int`, `set_str`, `set_bool`… |
| Image and binary fields | Base64 bytes | A `BinaryValue` object holding raw bytes (`.to_base64()`, `.mimetype`). Write a base64 string or `BinaryBytes`; create attachments with `raw`, not `datas` |
| Companies (`res.partner.is_company`) | A checkbox you set | Computed from the VAT number. An organisation is a top-level partner with contacts under it |
| Access rights | `ir.model.access.csv` plus `ir.rule` XML | One combined `security/ir.access.csv` holding both access rights and record rules |
| Security groups | `category_id` | `res.groups.privilege` (`privilege_id`) |

Also used: `models.Constraint(...)` and `models.Index(...)` in place of `_sql_constraints`, `<list>` in place of `<tree>`, and `<chatter/>` in forms.

## To try it with real cards

1. **Choose providers and add keys** under **Settings → CRM → LeadEdge AI**. Pick a provider for card reading (plus an optional fallback under Advanced) and one for research. Only the key fields for the providers you picked are shown. Each has a **Test** button that checks the key and model before you save.

   | Provider | Get a key | Card reading | Research | Default model |
   |---|---|---|---|---|
   | Groq | https://console.groq.com/keys | ✓ | ✓ (with Tavily) | `qwen/qwen3.8-27b` (cards), `openai/gpt-oss-120b` (research) |
   | OpenAI | https://platform.openai.com | ✓ | ✓ (own web search) | `gpt-6.1-terra` |
   | Anthropic (Claude) | https://console.anthropic.com | ✓ | ✓ (own web search) | `claude-opus-5-5` |
   | Google Gemini | https://aistudio.google.com/apikey | ✓ | ✓ (Google Search) | `gemini-3-flash-preview` |
   | Custom (OpenAI-compatible) | Your provider or server | ✓ (model must read images) | ✓ (with Tavily) | You set it |
   | Tavily | https://app.tavily.com | | Web search for Groq and custom providers | |

   - **One key can do everything:** with OpenAI, Claude or Gemini as both the card reading and research provider, no other account is needed.
   - **Claude** needs the official `anthropic` Python package on the Odoo server (`pip install anthropic`; on Odoo.sh, add `anthropic` to `requirements.txt`). The other providers need nothing extra. If Claude declines a request for policy reasons, the API retries it on Anthropic's default fallback model, where the model supports that.
   - **Custom** covers any API that speaks OpenAI's chat format: OpenRouter (`https://openrouter.ai/api/v1`), Mistral, Together, Azure OpenAI, or a local Ollama (`http://localhost:11434/v1`) or vLLM server. With a local server, card photos never leave your network.
   - Change the model names only if you want a different model or a provider retires one. For example, `claude-haiku-5-5` is much cheaper than the default Claude model.
2. **Allow for slow free-tier models.** Free models can be slow: in testing, a free Gemini preview model took about 105 seconds to read one card. When reading a card, the addon waits up to 30 seconds for Groq, 60 for OpenAI and Claude, 90 for a custom provider and 150 for Gemini; web research with a provider's own search can take up to 100 seconds. Odoo stops any request that runs longer than `limit_time_real`, which defaults to 120 seconds in production, so set this in the server config:
   ```ini
   limit_time_real = 300
   ```
3. **Scan a card:** go to CRM → Sales → LeadEdge AI → Card Scans → New, add a photo, then click **Read Card**, **Research Company**, and **Create Lead** or **Create Contact**.
4. **Check the result:** the lead or contact has the card photos attached and the research in its notes. The scan's smart buttons link to both.

### Running the tests

The tests replace every AI call with a fake response, so they need no API keys:

```bash
venv/bin/python odoo/odoo-bin -c odoo.conf -d odoo_dev -u leadedge_ai \
    --test-enable --test-tags /leadedge_ai --stop-after-init --no-http
```
