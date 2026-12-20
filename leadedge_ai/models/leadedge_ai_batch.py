from markupsafe import Markup

from odoo import api, fields, models
from odoo.tools.translate import _

from .leadedge_ai_queue import AUTO_TARGET_SELECTION


class LeadedgeAiBatch(models.Model):
    """One bulk upload: the scans it created, and one notification when they are all processed."""
    _name = 'leadedge_ai.batch'
    _description = 'Business Card Upload'
    _inherit = ['mail.thread']
    _order = 'create_date desc, id desc'

    name = fields.Char(required=True)
    user_id = fields.Many2one('res.users', string='Uploaded by', default=lambda self: self.env.user,
                              required=True, index=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True, index=True)
    target = fields.Selection(AUTO_TARGET_SELECTION, string='Process Up To', readonly=True)
    state = fields.Selection([('processing', 'Processing'), ('done', 'Done')], default='processing',
                             required=True, readonly=True, tracking=True)
    scan_ids = fields.One2many('leadedge_ai.scan', 'batch_id', string='Scans')
    scan_count = fields.Integer(compute='_compute_counts')
    queued_count = fields.Integer('Waiting', compute='_compute_counts')
    processed_count = fields.Integer('Processed', compute='_compute_counts')
    review_count = fields.Integer('Needs Review', compute='_compute_counts')
    failed_count = fields.Integer('Failed', compute='_compute_counts')
    lead_count = fields.Integer('Leads', compute='_compute_counts')

    @api.depends('scan_ids.auto_status', 'scan_ids.lead_id')
    def _compute_counts(self):
        for batch in self:
            scans = batch.scan_ids
            batch.scan_count = len(scans)
            batch.queued_count = len(scans.filtered(lambda s: s.auto_status == 'queued'))
            batch.processed_count = len(scans.filtered(lambda s: s.auto_status == 'processed'))
            batch.review_count = len(scans.filtered(lambda s: s.auto_status == 'review'))
            batch.failed_count = len(scans.filtered(lambda s: s.auto_status == 'failed'))
            batch.lead_count = len(scans.lead_id)

    def _check_finished(self):
        """Mark finished uploads as done and tell the uploader."""
        for batch in self.filtered(lambda b: b.state == 'processing'):
            if any(scan.auto_status == 'queued' for scan in batch.scan_ids):
                continue
            batch.state = 'done'
            batch._notify_done()

    def _notify_done(self):
        self.ensure_one()
        summary = _(
            '%(total)s card(s) processed: %(leads)s lead(s) created, %(review)s to review, %(failed)s failed.',
            total=self.scan_count, leads=self.lead_count, review=self.review_count, failed=self.failed_count,
        )
        self.message_post(
            body=Markup('<p>%s</p><p>%s</p>') % (_('Your business card upload "%s" is ready.', self.name), summary),
            partner_ids=self.user_id.partner_id.ids,
            message_type='comment',
            subtype_xmlid='mail.mt_note',
        )
        self.user_id._bus_send('simple_notification', {
            'type': 'warning' if self.failed_count or self.review_count else 'success',
            'title': _('Business cards ready'),
            'message': summary,
            'sticky': False,
        })

    def action_view_scans(self):
        self.ensure_one()
        status = self.env.context.get('leadedge_ai_auto_status')
        domain = [('batch_id', '=', self.id)] + ([('auto_status', '=', status)] if status else [])
        return {
            'type': 'ir.actions.act_window',
            'name': self.name,
            'res_model': 'leadedge_ai.scan',
            'view_mode': 'list,kanban,form',
            'domain': domain,
            'context': {'create': False},
        }

    def action_view_leads(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Leads'),
            'res_model': 'crm.lead',
            'view_mode': 'list,kanban,form',
            'domain': [('id', 'in', self.scan_ids.lead_id.ids)],
            'context': {'create': False},
        }

    def action_retry_failed(self):
        self.scan_ids.filtered(lambda s: s.auto_status == 'failed').action_retry()
        return True
