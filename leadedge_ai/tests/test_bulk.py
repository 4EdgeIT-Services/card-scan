import base64
import json
from unittest.mock import patch

from odoo.addons.mail.tests.common import mail_new_test_user
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.leadedge_ai.models.leadedge_ai_ai_service import TAVILY_URL, LeadedgeAiAiService
from odoo.addons.leadedge_ai.models.leadedge_ai_queue import MAX_TEMPORARY_ATTEMPTS
from odoo.addons.leadedge_ai.tests.test_scan import CARD, _groq_reply, _jpeg_b64

RESEARCH = {'about': {'value': 'Makes pumps', 'confidence': 'high', 'note': '[1]'}}


def _is_card_reading(payload):
    return 'image_url' in json.dumps(payload)


@tagged('post_install', '-at_install')
class TestBulkUpload(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        params = cls.env['ir.config_parameter'].sudo()
        params.set_str('leadedge_ai.groq_api_key', 'test-groq')
        params.set_str('leadedge_ai.tavily_api_key', 'test-tavily')
        params.set_bool('leadedge_ai.auto_classify', False)
        params.set_str('leadedge_ai.extract_provider', 'groq')
        params.set_str('leadedge_ai.extract_fallback', 'none')
        params.set_str('leadedge_ai.research_provider', 'groq')
        cls.rep = mail_new_test_user(cls.env, login='cs_bulk_rep', groups='sales_team.group_sale_salesman')
        cls.cron = cls.env.ref('leadedge_ai.ir_cron_leadedge_ai_process_queue')

    def setUp(self):
        super().setUp()
        # Tests may not commit: the scheduled action's progress commits become no-ops.
        commit = patch.object(type(self.env['ir.cron']), '_commit_progress', autospec=True, return_value=1000.0)
        commit.start()
        self.addCleanup(commit.stop)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _patch_http(self, handler):
        return patch.object(LeadedgeAiAiService, '_post_json', autospec=True,
                            side_effect=lambda self, url, payload, **kw: handler(url, payload))

    def _handler(self, card=None, research_error=None):
        card = dict(CARD, **(card or {}))

        def handler(url, payload):
            if url == TAVILY_URL:
                return {'results': [{'url': 'https://zentrix.example', 'title': 'Zentrix', 'content': 'Pumps'}]}
            if _is_card_reading(payload):
                return _groq_reply(card)
            if research_error:
                raise research_error
            return _groq_reply(RESEARCH)
        return handler

    def _upload(self, names, target='lead', paired=False, data=None):
        Attachment = self.env['ir.attachment'].with_user(self.rep)
        attachments = Attachment.create([{
            'name': name, 'raw': base64.b64decode(data or _jpeg_b64()), 'res_model': 'leadedge_ai.bulk.upload', 'res_id': 0,
        } for name in names])
        wizard = self.env['leadedge_ai.bulk.upload'].with_user(self.rep).create({
            'attachment_ids': [(6, 0, attachments.ids)], 'target': target, 'paired': paired,
        })
        action = wizard.action_upload()
        return self.env['leadedge_ai.batch'].browse(action['res_id']), attachments

    def _run_queue(self, handler):
        with self._patch_http(handler):
            self.env['leadedge_ai.scan']._cron_process_queue()

    # ------------------------------------------------------------------
    # Upload
    # ------------------------------------------------------------------
    def test_upload_creates_one_queued_scan_per_photo(self):
        batch, attachments = self._upload(['IMG_10.jpg', 'IMG_9.jpg', 'IMG_11.jpg'])
        self.assertEqual(batch.user_id, self.rep)
        self.assertEqual(batch.scan_count, 3)
        self.assertEqual(set(batch.scan_ids.mapped('auto_status')), {'queued'})
        self.assertEqual(set(batch.scan_ids.mapped('auto_target')), {'lead'})
        self.assertTrue(all(scan.image_front and not scan.image_back for scan in batch.scan_ids))
        self.assertEqual(batch.scan_ids.user_id, self.rep)
        self.assertFalse(attachments.exists(), 'Uploaded files are replaced by the scans own photos.')
        self.assertTrue(self.env['ir.cron.trigger'].search_count([('cron_id', '=', self.cron.id)]))

    def test_paired_upload(self):
        batch, _attachments = self._upload(['IMG_2.jpg', 'IMG_1.jpg', 'IMG_10.jpg', 'IMG_3.jpg'], paired=True)
        self.assertEqual(batch.scan_count, 2)
        self.assertTrue(all(scan.image_front and scan.image_back for scan in batch.scan_ids))
        with self.assertRaisesRegex(UserError, 'two photos'):
            self._upload(['a.jpg', 'b.jpg', 'c.jpg'], paired=True)

    def test_upload_rejects_non_images(self):
        with self.assertRaisesRegex(UserError, 'notes.txt'):
            self._upload(['card.jpg', 'notes.txt'], data=base64.b64encode(b'just some text').decode())

    def test_upload_rejects_other_peoples_files(self):
        other = self.env['ir.attachment'].create({'name': 'secret.jpg', 'raw': base64.b64decode(_jpeg_b64()),
                                                  'res_model': 'leadedge_ai.bulk.upload', 'res_id': 0})
        with self.assertRaises((AccessError, UserError)):
            self.env['leadedge_ai.bulk.upload'].with_user(self.rep).create(
                {'attachment_ids': [(6, 0, other.ids)]},
            ).action_upload()
        # Even when the file is readable, only the uploader's own wizard files are accepted.
        own = self.env['ir.attachment'].with_user(self.rep).create(
            {'name': 'mine.jpg', 'raw': base64.b64decode(_jpeg_b64()), 'res_model': 'crm.lead', 'res_id': 0},
        )
        with self.assertRaisesRegex(UserError, 'uploaded in this window'):
            self.env['leadedge_ai.bulk.upload'].with_user(self.rep).create(
                {'attachment_ids': [(6, 0, own.ids)]},
            ).action_upload()

    # ------------------------------------------------------------------
    # Processing
    # ------------------------------------------------------------------
    def test_queue_creates_leads_and_notifies(self):
        batch, _attachments = self._upload(['1.jpg', '2.jpg'])
        # The second card belongs to another person, so it is not a duplicate of the first lead.
        cards = iter([{}, {'name': 'Ravi Kumar', 'emails': ['ravi@other.example'], 'phones': ['+91 98450 22222'],
                           'company': 'Other Co'}])
        current = {}

        def handler(url, payload):
            if _is_card_reading(payload):
                current.update(next(cards))
                return self._handler(current)(url, payload)
            return self._handler()(url, payload)

        self._run_queue(handler)
        scans = batch.scan_ids
        self.assertEqual(set(scans.mapped('auto_status')), {'processed'})
        self.assertEqual(set(scans.mapped('state')), {'done'})
        self.assertEqual(len(scans.lead_id), 2)
        self.assertEqual(scans.lead_id.user_id, self.rep)
        self.assertTrue(all(scans.mapped('research_date')))
        self.assertEqual(batch.state, 'done')
        message = batch.message_ids.filtered(lambda m: self.rep.partner_id in m.partner_ids)
        self.assertTrue(message, 'The uploader is told when the upload is ready.')
        self.assertIn('2 lead(s) created', str(message.body))

    def test_read_only_target_stops_after_reading(self):
        batch, _attachments = self._upload(['1.jpg'], target='extract')
        self._run_queue(self._handler())
        scan = batch.scan_ids
        self.assertEqual((scan.auto_status, scan.state), ('processed', 'extracted'))
        self.assertFalse(scan.research_date)
        self.assertFalse(scan.lead_id)

    def test_not_a_card_is_left_for_review(self):
        batch, _attachments = self._upload(['1.jpg'])
        self._run_queue(self._handler({'is_business_card': False}))
        scan = batch.scan_ids
        self.assertEqual(scan.auto_status, 'review')
        self.assertFalse(scan.lead_id)
        self.assertEqual(batch.state, 'done')

    def test_duplicate_lead_is_left_for_review(self):
        # Owned by a colleague: the salesman cannot see it, but it still blocks a duplicate.
        colleague = mail_new_test_user(self.env, login='cs_bulk_colleague', groups='sales_team.group_sale_salesman')
        self.env['crm.lead'].create({'name': 'Existing', 'email_from': 'priya@zentrixpumps.example',
                                     'user_id': colleague.id})
        batch, _attachments = self._upload(['1.jpg'])
        self._run_queue(self._handler())
        scan = batch.scan_ids
        self.assertEqual(scan.auto_status, 'review')
        self.assertTrue(scan.research_date, 'Research is still done; only the lead waits.')
        self.assertFalse(scan.lead_id)
        # Saving it by hand clears the review flag.
        scan.with_user(self.rep).action_create_lead()
        self.assertFalse(scan.auto_status)

    def test_existing_person_is_linked_to_the_lead(self):
        person = self.env['res.partner'].create({'name': 'Priya Sharma', 'email': 'priya@zentrixpumps.example'})
        batch, _attachments = self._upload(['1.jpg'])
        self._run_queue(self._handler())
        scan = batch.scan_ids
        self.assertEqual(scan.partner_id, person)
        self.assertEqual(scan.lead_id.partner_id, person)

    def test_failure_keeps_earlier_steps_and_other_cards(self):
        batch, _attachments = self._upload(['1.jpg', '2.jpg'], target='research')
        self._run_queue(self._handler(research_error=UserError('Research exploded')))
        for scan in batch.scan_ids:
            self.assertEqual(scan.auto_status, 'failed')
            self.assertIn('Research exploded', scan.auto_message)
            self.assertEqual(scan.state, 'extracted', 'The card reading is kept.')
        self.assertEqual(batch.state, 'done')
        self.assertEqual(batch.failed_count, 2)

        batch.with_user(self.rep).action_retry_failed()
        self.assertEqual(batch.state, 'processing')
        with patch.object(LeadedgeAiAiService, 'extract_card', autospec=True) as extract:
            self._run_queue(self._handler())
        extract.assert_not_called()
        self.assertEqual(set(batch.scan_ids.mapped('auto_status')), {'processed'})

    def test_rate_limit_pauses_the_queue(self):
        from odoo.addons.leadedge_ai.models.leadedge_ai_ai_service import LeadedgeAiTemporaryError
        batch, _attachments = self._upload(['1.jpg', '2.jpg'])
        calls = []

        def limited(url, payload):
            calls.append(url)
            raise LeadedgeAiTemporaryError('HTTP 429')

        self._run_queue(limited)
        self.assertEqual(len(calls), 1, 'The queue stops at the first usage limit.')
        self.assertEqual(set(batch.scan_ids.mapped('auto_status')), {'queued'})
        first = batch.scan_ids.sorted('id')[0]
        self.assertEqual(first.auto_attempts, 1)
        self.assertIn('Paused', first.auto_message)

        for _attempt in range(MAX_TEMPORARY_ATTEMPTS - 1):
            self._run_queue(limited)
        self.assertEqual(first.auto_status, 'failed')
        self.assertEqual(batch.scan_ids.sorted('id')[1].auto_status, 'queued')

    def test_process_selected_scans_in_background(self):
        Scan = self.env['leadedge_ai.scan'].with_user(self.rep)
        scans = Scan.create([{'image_front': _jpeg_b64()}, {'image_front': _jpeg_b64()}])
        saved = Scan.create({'contact_name': 'Done', 'state': 'done'})
        (scans | saved).action_queue()
        self.assertEqual(set(scans.mapped('auto_status')), {'queued'})
        self.assertFalse(saved.auto_status)
        self.assertEqual(len(scans.batch_id), 1, 'Several scans share one notification.')

        single = Scan.create({'image_front': _jpeg_b64()})
        single.action_queue()
        self.assertFalse(single.batch_id)
        self._run_queue(self._handler({'is_business_card': True}))
        self.assertEqual(single.auto_status, 'processed')

    def test_cancel_finishes_the_batch(self):
        batch, _attachments = self._upload(['1.jpg'])
        batch.scan_ids.with_user(self.rep).action_cancel_queue()
        self.assertFalse(batch.scan_ids.auto_status)
        self.assertEqual(batch.state, 'done')

    def test_salesman_sees_only_own_uploads(self):
        batch, _attachments = self._upload(['1.jpg'])
        other = mail_new_test_user(self.env, login='cs_bulk_other', groups='sales_team.group_sale_salesman')
        self.assertFalse(self.env['leadedge_ai.batch'].with_user(other).search([('id', '=', batch.id)]))
