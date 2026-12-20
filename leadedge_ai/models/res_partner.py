from odoo import models
from odoo.exceptions import UserError
from odoo.tools.translate import _


class ResPartner(models.Model):
    _inherit = 'res.partner'

    def action_leadedge_ai_use_contact(self):
        """'Use this contact' button in a scan's Similar Records tab."""
        self.ensure_one()
        scan = self.env['leadedge_ai.scan'].browse(self.env.context.get('leadedge_ai_scan_id')).exists()
        if not scan:
            raise UserError(_('Save the card scan first.'))
        scan.check_access('write')
        if scan.partner_id:
            raise UserError(_('This card scan is already linked to %s.', scan.partner_id.display_name))
        return scan._link_partner(self, _('chosen by %s', self.env.user.name))
