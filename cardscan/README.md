# CardScan for Odoo 20

Scan a business card with AI, research the company, and turn the card into a CRM lead and/or contact.

## How it works in Odoo

1. **CRM → Sales → Card Scans → New.** Add the front photo (the back is optional). On a phone, the upload button opens the camera. Odoo resizes photos larger than 1600 px.
2. **Read Card** fills in the details:
   - The AI is told to copy only what is printed and never to invent details.
   - Emails are lowercased, and duplicate phone numbers and emails are removed.
   - If no website is printed, it is guessed from the email domain. Personal mail domains (Gmail, Yahoo, Outlook…) are ignored.
   - Groq reads the card first. Gemini is used only if Groq is missing or fails.
   - Country and state are matched against Odoo's own country and state lists. Only an exact, single match is kept.
3. **Research Company** runs three Tavily web searches, then Groq writes 10 findings with confidence levels and source links. The findings are LinkedIn, background, overview, industry, founding year, employees, revenue, subsidiaries, management and products.
4. **Classify** runs automatically after research and can also be run by hand:
   - **Industry** is picked from Odoo's own industry list.
   - **Designation level** is picked from the Designation Levels list (Bottom, Mid, Senior, CXO).
   - Functional directors (Sales Director, Technical Director…) are always Senior. A bare "Director" is left empty.
   - Every ID the AI returns is checked against the database before it is saved.
5. If the card might already be in Odoo (same email, phone or company), a warning appears and the **Similar Records** tab lists the matches.
6. **Create Lead** and **Create Contact** fill in the Odoo fields, attach the card photos, and write the extra details and research into the notes. The contact is placed under its company, which is created if it doesn't exist yet.

Login, users, sessions and file storage come from Odoo itself. Access follows the CRM users' existing Sales levels:

| Sales level | What they can do in CardScan |
|---|---|
| User: Own Documents Only | See only their own scans |
| User: All Documents | See everyone's scans |
| Administrator | Also manage Designation Levels and the CardScan settings |

Where to find things:
- **Settings:** Settings → CRM → CardScan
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

1. **Add the API keys** under **Settings → CRM → CardScan**:
   - **Groq** (https://console.groq.com/keys) reads cards and writes research and classification. It's needed for everything except card reading via Gemini.
   - **Gemini** (https://aistudio.google.com/apikey) is optional. It's the fallback card reader.
   - **Tavily** (https://app.tavily.com) runs the web search for company research.
   - Change the model names there only if a provider retires a model.
2. **Allow for slow free-tier models.** Free models can be slow: in testing, a free Gemini preview model took about 105 seconds to read one card. The addon waits up to 30 seconds for Groq and up to 150 seconds for Gemini. Odoo stops any request that runs longer than `limit_time_real`, which defaults to 120 seconds in production, so set this in the server config:
   ```ini
   limit_time_real = 300
   ```
3. **Scan a card:** go to CRM → Sales → Card Scans → New, add a photo, then click **Read Card**, **Research Company**, and **Create Lead** or **Create Contact**.
4. **Check the result:** the lead or contact has the card photos attached and the research in its notes. The scan's smart buttons link to both.

### Running the tests

The tests replace every AI call with a fake response, so they need no API keys:

```bash
venv/bin/python odoo/odoo-bin -c odoo.conf -d odoo_dev -u cardscan \
    --test-enable --test-tags /cardscan --stop-after-init --no-http
```
