import base64
import io
import json
from unittest.mock import patch

from PIL import Image

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.leadedge_ai.models.leadedge_ai_ai_service import (
    GROQ_CHAT_URL, TAVILY_URL, LeadedgeAiAiService,
)


def _jpeg_b64():
    buffer = io.BytesIO()
    Image.new('RGB', (40, 20), 'white').save(buffer, format='JPEG')
    return base64.b64encode(buffer.getvalue()).decode()


def _groq_reply(payload):
    return {'choices': [{'message': {'content': json.dumps(payload)}}]}


CARD = {
    'name': 'priya sharma', 'designation': 'Sales Director', 'company': 'Zentrix Pumps',
    'phones': ['+91 98450 11111'], 'emails': ['Priya@zentrixpumps.example'],
    'website': '', 'address': '12 MG Road, Bengaluru', 'tagline': 'Industrial pumps',
    'country': 'India', 'state': 'Karnataka', 'city': 'Bengaluru', 'location_inferred': True,
}


@tagged('post_install', '-at_install')
class TestLeadedgeAi(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        params = cls.env['ir.config_parameter'].sudo()
        params.set_str('leadedge_ai.groq_api_key', 'test-groq')
        params.set_str('leadedge_ai.tavily_api_key', 'test-tavily')
        params.set_bool('leadedge_ai.auto_classify', False)
        cls.scan = cls.env['leadedge_ai.scan'].create({'image_front': _jpeg_b64()})

    def _patch_http(self, handler):
        return patch.object(LeadedgeAiAiService, '_post_json', autospec=True,
                            side_effect=lambda self, url, payload, **kw: handler(url, payload))

    def test_extract_fills_the_scan(self):
        with self._patch_http(lambda url, payload: _groq_reply(CARD)) as mocked:
            self.scan.action_extract()
        self.assertEqual(mocked.call_args.args[1], GROQ_CHAT_URL)
        scan = self.scan
        self.assertEqual(scan.state, 'extracted')
        self.assertEqual(scan.contact_name, 'Priya Sharma')
        self.assertEqual(scan.emails, 'priya@zentrixpumps.example')
        self.assertEqual(scan.website, 'https://www.zentrixpumps.example')
        self.assertEqual(scan.website_source, 'email_domain')
        self.assertEqual(scan.country_id, self.env.ref('base.in'))
        self.assertEqual(scan.state_id.code, 'KA')
        self.assertEqual(scan.provider, 'groq')
        self.assertEqual(scan.name, 'Priya Sharma - Zentrix Pumps')

    def test_gemini_fallback(self):
        self.env['ir.config_parameter'].sudo().set_str('leadedge_ai.gemini_api_key', 'test-gemini')
        self.env['ir.config_parameter'].sudo().set_str('leadedge_ai.extract_fallback', 'gemini')

        def handler(url, payload):
            if url == GROQ_CHAT_URL:
                raise UserError('Groq is down')
            return {'candidates': [{'content': {'parts': [{'text': json.dumps(CARD)}]}}]}

        with self._patch_http(handler):
            self.scan.action_extract()
        self.assertEqual(self.scan.provider, 'gemini')

    def test_no_keys(self):
        params = self.env['ir.config_parameter'].sudo()
        params.set_str('leadedge_ai.groq_api_key', '')
        params.set_str('leadedge_ai.gemini_api_key', '')
        with self._patch_http(lambda url, payload: self.fail('No AI call expected without keys')) as mocked, \
                self.assertRaisesRegex(UserError, 'Card reading is not set up'):
            self.scan.action_extract()
        mocked.assert_not_called()

    def test_ambiguous_location_left_empty(self):
        country, state = self.scan._resolve_location('India', 'Nowhere State')
        self.assertEqual(country, self.env.ref('base.in'))
        self.assertFalse(state)
        country, state = self.scan._resolve_location('Atlantis', 'Karnataka')
        self.assertFalse(country or state)

    def test_research_and_classify(self):
        self.scan.write({'contact_name': 'Priya Sharma', 'company_name': 'Zentrix Pumps',
                         'function': 'Sales Director', 'state': 'extracted'})
        industry = self.env['res.partner.industry'].create({'name': 'Industrial Machinery Test'})

        def handler(url, payload):
            if url == TAVILY_URL:
                return {'results': [
                    {'url': 'https://zentrix.example/about', 'title': 'About', 'content': 'Pump maker'},
                    {'url': 'https://zentrix.example/about', 'title': 'Dup', 'content': 'dup'},
                    {'url': 'javascript:alert(1)', 'title': 'Bad', 'content': 'x'},
                ]}
            if payload['messages'][0]['role'] == 'system':
                return _groq_reply({'industry_id': industry.id, 'industry_confidence': 'high',
                                    'designation_level_id': 999999, 'designation_confidence': 'high'})
            return _groq_reply({'about': {'value': 'Makes pumps', 'confidence': 'high', 'note': '[1]'},
                                'industry': {'value': 'Machinery', 'confidence': 'medium', 'note': '[1]'}})

        with self._patch_http(handler):
            self.scan.action_research()
            self.scan.action_classify()
        self.assertEqual(len(self.scan.research_line_ids), 10)
        self.assertEqual(self.scan.source_ids.mapped('url'), ['https://zentrix.example/about'])
        self.assertEqual(self.scan.industry_id, industry)
        # The AI's invalid level id is ignored; "Sales Director" maps to Senior by rule.
        self.assertEqual(self.scan.designation_level_id, self.env.ref('leadedge_ai.designation_level_senior'))

    def test_invalid_ai_ids_are_dropped(self):
        self.scan.write({'company_name': 'Acme', 'function': 'Director', 'state': 'extracted'})
        reply = _groq_reply({'industry_id': 999999, 'industry_confidence': 'high',
                             'designation_level_id': 'abc', 'designation_confidence': 'high'})
        with self._patch_http(lambda url, payload: reply):
            self.scan.action_classify()
        self.assertFalse(self.scan.industry_id)
        self.assertFalse(self.scan.designation_level_id)
        self.assertEqual(self.scan.industry_confidence, 'not_found')

    def test_create_lead_and_contact(self):
        self.scan.write({
            'contact_name': 'Priya Sharma', 'company_name': 'Zentrix Pumps Test Co',
            'function': 'Sales Director', 'emails': 'priya@zentrix.example, sales@zentrix.example',
            'phones': '+91 98450 11111', 'tagline': '<script>x</script>', 'state': 'extracted',
        })
        self.scan.action_create_lead()
        lead = self.scan.lead_id
        self.assertEqual(lead.email_from, 'priya@zentrix.example')
        self.assertEqual(lead.partner_name, 'Zentrix Pumps Test Co')
        self.assertIn('sales@zentrix.example', lead.description)
        self.assertNotIn('<script>', lead.description, 'Card text must be escaped')
        self.assertEqual(self.scan.state, 'done')
        attachments = self.env['ir.attachment'].search([('res_model', '=', 'crm.lead'), ('res_id', '=', lead.id)])
        self.assertEqual(len(attachments), 1)

        self.scan.action_create_contact()
        partner = self.scan.partner_id
        self.assertEqual(partner.parent_id.name, 'Zentrix Pumps Test Co')
        self.assertFalse(partner.parent_id.parent_id, 'The company is a top-level partner')
        self.assertEqual(lead.partner_id, partner)

        # A second scan of the same card is flagged as a possible duplicate.
        twin = self.env['leadedge_ai.scan'].create({'emails': 'priya@zentrix.example'})
        self.assertIn(partner, twin.duplicate_partner_ids)
        self.assertIn(lead, twin.duplicate_lead_ids)


    def test_not_a_business_card_is_flagged(self):
        reply = _groq_reply({**CARD, 'is_business_card': False})
        with self._patch_http(lambda url, payload: reply):
            self.scan.action_extract()
        self.assertFalse(self.scan.is_business_card)

    def test_existing_contact_is_reused(self):
        company = self.env['res.partner'].create({'name': 'Reuse Test Co'})
        person = self.env['res.partner'].create({
            'name': 'Hannah McDonald', 'parent_id': company.id, 'email': 'hannah@reuse.example',
        })
        scan = self.env['leadedge_ai.scan'].create({
            'contact_name': 'hannah  mcdonald', 'company_name': 'Reuse Test Co',
            'emails': 'Hannah@Reuse.example', 'state': 'extracted', 'image_front': _jpeg_b64(),
        })
        self.assertIn(person, scan.duplicate_partner_ids)
        scan.action_create_contact()
        self.assertEqual(scan.partner_id, person, 'Same name and email: no second contact')
        self.assertEqual(scan.state, 'done')
        self.assertEqual(
            self.env['ir.attachment'].search_count([('res_model', '=', 'res.partner'), ('res_id', '=', person.id)]), 1,
        )

    def test_shared_mailbox_is_not_reused(self):
        self.env['res.partner'].create({'name': 'Someone Else', 'email': 'sales@shared.example'})
        scan = self.env['leadedge_ai.scan'].create({
            'contact_name': 'New Person', 'emails': 'sales@shared.example', 'state': 'extracted',
        })
        scan.action_create_contact()
        self.assertEqual(scan.partner_id.name, 'New Person', 'Same email but a different name is a new contact')

    def test_use_this_contact_button(self):
        person = self.env['res.partner'].create({'name': 'Picked Contact', 'email': 'picked@button.example'})
        scan = self.env['leadedge_ai.scan'].create({'contact_name': 'P. Contact', 'emails': 'picked@button.example',
                                                 'state': 'extracted'})
        scan.action_create_lead()
        person.with_context(leadedge_ai_scan_id=scan.id).action_leadedge_ai_use_contact()
        self.assertEqual(scan.partner_id, person)
        self.assertEqual(scan.lead_id.partner_id, person)
        with self.assertRaises(UserError):
            person.with_context(leadedge_ai_scan_id=scan.id).action_leadedge_ai_use_contact()

    def test_phone_duplicates_ignore_formatting(self):
        partner = self.env['res.partner'].create({'name': 'Phone Twin', 'phone': '+49 711 1234567'})
        scan = self.env['leadedge_ai.scan'].create({'phones': '+49 711 1234567'})
        self.assertIn(partner, scan.duplicate_partner_ids)
        if partner.phone_sanitized == '+497111234567':  # `phonenumbers` library installed
            scan.write({'phones': '0711 / 1234567', 'country_id': self.env.ref('base.de').id})
            self.assertIn(partner, scan.duplicate_partner_ids)

    def test_lead_goes_to_the_scanner(self):
        from odoo.addons.mail.tests.common import mail_new_test_user
        rep = mail_new_test_user(self.env, login='cs_rep', groups='sales_team.group_sale_salesman')
        scan = self.env['leadedge_ai.scan'].with_user(rep).create({'contact_name': 'Rep Card', 'state': 'extracted'})
        scan.with_user(self.env.user).action_create_lead()
        self.assertEqual(scan.lead_id.user_id, rep)


@tagged('post_install', '-at_install')
class TestLeadedgeAiAccess(TransactionCase):

    def test_salesman_sees_only_own_scans(self):
        from odoo.addons.mail.tests.common import mail_new_test_user
        alice = mail_new_test_user(self.env, login='cs_alice', groups='sales_team.group_sale_salesman')
        bob = mail_new_test_user(self.env, login='cs_bob', groups='sales_team.group_sale_salesman')
        Scan = self.env['leadedge_ai.scan']
        own = Scan.with_user(alice).create({'contact_name': 'Own Card', 'company_name': 'Own Co'})
        Scan.with_user(bob).create({'contact_name': 'Bob Card'})
        self.assertEqual(Scan.with_user(alice).search([]), own)
        # A salesman can turn their own scan into a lead and a contact.
        own.with_user(alice).write({'state': 'extracted'})
        own.with_user(alice).action_create_lead()
        own.with_user(alice).action_create_contact()
        self.assertTrue(own.lead_id and own.partner_id)
