# LeadEdge AI

**LeadEdge AI**: an Odoo 20 module that scans business cards with AI and creates CRM leads or contacts. The module is in [`leadedge_ai/`](leadedge_ai/README.md).

## Install

Use the Python that runs Odoo to check that `requests` and `Pillow` are installed.

1. Clone the repo on the Odoo server:
   ```bash
   cd /opt/odoo
   git clone https://github.com/4EdgeIT-Services/card-scan.git
   ```

2. Tell Odoo where the module is. Do one of the following:
   - In `odoo.conf`, add the cloned folder to the end of `addons_path`:
     ```ini
     addons_path = <existing paths>,/opt/odoo/card-scan
     ```
   - **Or** link the module into an addons folder that Odoo already uses:
     ```bash
     ln -s /opt/odoo/card-scan/leadedge_ai /path/to/your/addons/leadedge_ai
     ```

3. In `odoo.conf`, allow slow AI calls. A card read can take up to 150 seconds:
   ```ini
   limit_time_real = 300
   ```

4. Restart Odoo.

5. Install the module:
   1. Turn on developer mode.
   2. Go to **Apps → Update Apps List**.
   3. Search for **LeadEdge AI** and click **Activate**.

6. Under **Settings → CRM → LeadEdge AI**, add the API keys:
   - **Groq**: required
   - **Tavily**: needed for company research
   - **Gemini**: optional, used as a backup card reader

## Update

```bash
cd /opt/odoo/card-scan && git pull
odoo -c /etc/odoo/odoo.conf -d <db> -u leadedge_ai --stop-after-init
```

Then restart Odoo.

### Coming from CardScan

The module used to be called `cardscan`. On a server that already has it installed, don't run the normal update: Odoo would look for a module that no longer exists. Stop Odoo, back up the database, then:

```bash
cd /opt/odoo/card-scan && git pull
psql -d <db> -v ON_ERROR_STOP=1 --single-transaction -f scripts/rename_cardscan_to_leadedge_ai.sql
odoo -c /etc/odoo/odoo.conf -d <db> -u leadedge_ai --stop-after-init
```

If you linked the module into another addons folder, replace that link with one to `leadedge_ai`. Then start Odoo. Scans, photos and settings are kept.
