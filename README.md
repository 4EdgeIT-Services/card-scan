# card-scan

**CardScan**: an Odoo 20 module that scans business cards with AI and creates CRM leads or contacts. The module is in [`cardscan/`](cardscan/README.md).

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
     ln -s /opt/odoo/card-scan/cardscan /path/to/your/addons/cardscan
     ```

3. In `odoo.conf`, allow slow AI calls. A card read can take up to 150 seconds:
   ```ini
   limit_time_real = 300
   ```

4. Restart Odoo.

5. Install the module:
   1. Turn on developer mode.
   2. Go to **Apps → Update Apps List**.
   3. Search for **CardScan** and click **Activate**.

6. Under **Settings → CRM → CardScan**, add the API keys:
   - **Groq**: required
   - **Tavily**: needed for company research
   - **Gemini**: optional, used as a backup card reader

## Update

```bash
cd /opt/odoo/card-scan && git pull
odoo -c /etc/odoo/odoo.conf -d <db> -u cardscan --stop-after-init
```

Then restart Odoo.
