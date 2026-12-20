"""Background processing of card scans.

A scan put in the queue is processed by a scheduled action, one scan at a time,
up to the target chosen when it was queued: read the card, research the company,
or go all the way to a CRM lead. Each scan is committed on its own, so one bad
photo never undoes the others.
"""
import logging
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.translate import _

from .leadedge_ai_ai_service import LeadedgeAiTemporaryError

_logger = logging.getLogger(__name__)

AUTO_TARGET_SELECTION = [
    ('extract', 'Read the card'),
    ('research', 'Read and research'),
    ('lead', 'Read, research and create a lead'),
]
AUTO_STATUS_SELECTION = [
    ('queued', 'Waiting'),
    ('processed', 'Processed'),
    ('review', 'Needs Review'),
    ('failed', 'Failed'),
]
# Rate limits and timeouts: retry this many times, pausing the queue a little longer each time.
MAX_TEMPORARY_ATTEMPTS = 3
RETRY_DELAY_MINUTES = 2
QUEUE_DOMAIN = [('auto_status', '=', 'queued')]


class LeadedgeAiScan(models.Model):
    _inherit = 'leadedge_ai.scan'

    batch_id = fields.Many2one('leadedge_ai.batch', string='Upload', ondelete='set null', index='btree_not_null',
                               readonly=True, copy=False)
    auto_status = fields.Selection(AUTO_STATUS_SELECTION, string='Background Status', readonly=True,
                                   copy=False, index='btree_not_null')
    auto_target = fields.Selection(AUTO_TARGET_SELECTION, string='Process Up To', readonly=True, copy=False)
    auto_message = fields.Char('Background Note', readonly=True, copy=False)
    auto_attempts = fields.Integer(readonly=True, copy=False)

    # ------------------------------------------------------------------
    # Queue actions
    # ------------------------------------------------------------------
    @api.model
    def _default_auto_target(self):
        target = self.env['ir.config_parameter'].sudo().get_str('leadedge_ai.auto_target')
        return target if target in dict(AUTO_TARGET_SELECTION) else 'research'

    @api.model
    def _trigger_queue(self):
        self.env.ref('leadedge_ai.ir_cron_leadedge_ai_process_queue').sudo()._trigger()

    def _enqueue(self, target=None):
        """Queue the scans. Without a target, each scan keeps the one it had (or gets the default)."""
        vals = {'auto_status': 'queued', 'auto_message': False, 'auto_attempts': 0}
        if target:
            self.write(dict(vals, auto_target=target))
        else:
            self.filtered('auto_target').write(vals)
            self.filtered(lambda s: not s.auto_target).write(dict(vals, auto_target=self._default_auto_target()))
        self.batch_id.filtered(lambda b: b.state == 'done').write({'state': 'processing'})
        self._trigger_queue()

    def action_queue(self):
        """Process the selected scans in the background (list button and form button)."""
        scans = self.filtered(lambda s: s.auto_status != 'queued' and s.state != 'done')
        if not scans:
            raise UserError(_('These scans are already saved or waiting to be processed.'))
        target = self._default_auto_target()
        loose = scans.filtered(lambda s: not s.batch_id)
        if len(loose) > 1:
            # Several scans at once get one notification at the end, like a bulk upload.
            now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
            loose.batch_id = self.env['leadedge_ai.batch'].create({
                'name': _('%(count)s selected scans, %(date)s', count=len(loose), date=now.strftime('%Y-%m-%d %H:%M')),
                'target': target,
            })
        scans._enqueue(target)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'info',
                'message': _('%s scan(s) will be processed in the background. '
                             'You will be notified when they are ready.', len(scans)),
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def action_retry(self):
        self.filtered(lambda s: s.auto_status in ('failed', 'review'))._enqueue()
        return True

    def action_cancel_queue(self):
        self.filtered(lambda s: s.auto_status == 'queued').write({'auto_status': False, 'auto_message': False})
        self.batch_id._check_finished()
        return True

    def write(self, vals):
        res = super().write(vals)
        if vals.get('state') == 'done':
            # Saved by hand after the background run stopped: nothing left to review.
            self.filtered(lambda s: s.auto_status in ('review', 'failed')).write(
                {'auto_status': False, 'auto_message': False},
            )
        return res

    def unlink(self):
        batches = self.batch_id
        res = super().unlink()
        batches.exists()._check_finished()
        return res

    # ------------------------------------------------------------------
    # Scheduled action
    # ------------------------------------------------------------------
    @api.model
    def _cron_process_queue(self, limit=20):
        Cron = self.env['ir.cron']
        scans = self.search(QUEUE_DOMAIN, order='id', limit=limit)
        Cron._commit_progress(remaining=self.search_count(QUEUE_DOMAIN))
        for scan in scans:
            scan = scan.try_lock_for_update().filtered_domain(QUEUE_DOMAIN)
            if not scan:
                continue
            if scan._auto_process() == 'paused':
                # A usage limit or timeout: stop here and come back later, instead of
                # failing every remaining card against the same limit.
                delay = RETRY_DELAY_MINUTES * scan.auto_attempts
                self._trigger_queue_at(fields.Datetime.now() + timedelta(minutes=delay))
                Cron._commit_progress(remaining=0)
                return
            if scan.batch_id:
                scan.batch_id._check_finished()
            else:
                scan._notify_processed()
            if not Cron._commit_progress(1):
                break

    def _notify_processed(self):
        self.ensure_one()
        status = dict(self._fields['auto_status']._description_selection(self.env))[self.auto_status]
        self.user_id._bus_send('simple_notification', {
            'type': 'success' if self.auto_status == 'processed' else 'warning',
            'title': _('Business card: %s', status),
            'message': self.auto_message or self.name,
            'sticky': False,
        })

    @api.model
    def _trigger_queue_at(self, when):
        self.env.ref('leadedge_ai.ir_cron_leadedge_ai_process_queue').sudo()._trigger(when)

    def _auto_process(self):
        """Run the remaining steps of one queued scan. Returns its new status, or 'paused'."""
        self.ensure_one()
        user = self.user_id if self.user_id.active else self.env.user
        scan = self.with_user(user).with_company(self.company_id).with_context(lang=user.lang or self.env.lang)
        try:
            status, message = scan._run_auto_steps()
        except LeadedgeAiTemporaryError as error:
            attempts = self.auto_attempts + 1
            if attempts < MAX_TEMPORARY_ATTEMPTS:
                self.write({'auto_attempts': attempts, 'auto_message': _(
                    'Paused (attempt %(attempt)s of %(max)s): %(error)s',
                    attempt=attempts, max=MAX_TEMPORARY_ATTEMPTS, error=error.args[0],
                )})
                return 'paused'
            status, message = 'failed', error.args[0]
        except (UserError, AccessError) as error:
            status, message = 'failed', error.args[0]
        except Exception as error:  # noqa: BLE001 - one bad card must not stop the queue
            _logger.exception('LeadEdge AI: background processing of scan %s failed', self.id)
            status, message = 'failed', _('Unexpected error: %s', str(error)[:300])
        self.write({'auto_status': status, 'auto_message': message or False})
        if status == 'failed':
            self.message_post(body=_('Background processing failed: %s', message))
        return status

    def _run_step(self, method):
        """Run one step in a savepoint: if it fails, only that step is undone."""
        with self.env.cr.savepoint():
            getattr(self, method)()

    def _run_auto_steps(self):
        """Steps already done (by hand or in an earlier run) are skipped.

        Returns (status, message). Raises when a step fails.
        """
        target = self.auto_target or 'extract'
        if self.state == 'draft':
            self._run_step('action_extract')
        if not self.is_business_card:
            return 'review', _('The photo does not look like a business card.')
        if not (self.contact_name or self.company_name):
            return 'review', _('No name or company could be read from the card.')
        if target == 'extract':
            return 'processed', False

        if not self.research_date:
            self._run_step('action_research')
        if target == 'research' or self.lead_id:
            return 'processed', False

        # Checked across all leads, also those of colleagues the scanner cannot see.
        if self.sudo().duplicate_lead_ids:
            return 'review', _('A similar lead already exists: check it before creating another one.')
        if not self.partner_id:
            person = self._find_existing_person()
            if person:
                with self.env.cr.savepoint():
                    self._link_partner(person, _('same name and email or phone'))
        self._run_step('action_create_lead')
        return 'processed', False
