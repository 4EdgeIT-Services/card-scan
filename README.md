# card-scan

Odoo 20 addon repository containing **CardScan: Business Card Scanner** (`cardscan/`).

## Install on a server

```bash
cd /opt/odoo
git clone https://github.com/4EdgeIT-Services/card-scan.git
```

Add the repo folder (not `cardscan/`) to `addons_path` in odoo.conf, restart Odoo,
then Apps → Update Apps List → install **CardScan**.

## Update

```bash
cd /opt/odoo/card-scan && git pull
odoo -c /etc/odoo/odoo.conf -d <db> -u cardscan --stop-after-init
```

See [cardscan/README.md](cardscan/README.md) for module details.
