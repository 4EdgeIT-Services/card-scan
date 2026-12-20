from odoo.tests import BaseCase, tagged

from odoo.addons.leadedge_ai.models import leadedge_ai_normalize as norm


@tagged('post_install', '-at_install')
class TestNormalize(BaseCase):

    def test_card_cleanup(self):
        fields, source = norm.normalize_card({
            'name': '  JOHN o\'neil ',
            'emails': ['John@Acme.COM', 'john@acme.com', 'not-an-email'],
            'phones': '+91 98450 00000, +91 80 1234 5678',
            'company': 'Acme',
            'location_inferred': 'yes',
        })
        self.assertEqual(fields['name'], "John O'Neil")
        self.assertEqual(fields['emails'], ['john@acme.com'])
        self.assertEqual(fields['phones'], ['+91 98450 00000', '+91 80 1234 5678'])
        self.assertFalse(fields['location_inferred'], "Only a real boolean true counts")
        self.assertEqual(fields['website'], 'https://www.acme.com')
        self.assertEqual(source, 'email_domain')

    def test_name_capitalisation(self):
        for raw, expected in [
            ('HANNAH McDONALD-WEIß', 'Hannah McDONALD-WEIß'),
            ('Hannah McDonald-Weiß', 'Hannah McDonald-Weiß'),
            ('Ronald DeVries', 'Ronald DeVries'),
            ('ludwig van beethoven', 'Ludwig van Beethoven'),
            ('ÉMILE DE SOUZA', 'Émile De Souza'),
            ('jean-luc picard', 'Jean-Luc Picard'),
            ('Dr. A. P. J. Abdul Kalam', 'Dr. A. P. J. Abdul Kalam'),
        ]:
            self.assertEqual(norm.title_case_name(raw), expected, raw)

    def test_organisation_is_not_a_person(self):
        fields, _source = norm.normalize_card({'name': 'ACME  corp', 'company': 'Acme Corp', 'phones': ['123456']})
        self.assertEqual((fields['name'], fields['company']), ('', 'Acme Corp'))

    def test_business_card_flag(self):
        self.assertTrue(norm.normalize_card({'name': 'A'})[0]['is_business_card'], 'Missing key means yes')
        self.assertTrue(norm.normalize_card({'name': 'A', 'is_business_card': 'no'})[0]['is_business_card'])
        self.assertFalse(norm.normalize_card({'name': 'A', 'is_business_card': False})[0]['is_business_card'])

    def test_website_from_card_wins(self):
        fields, source = norm.normalize_card({'website': 'acme .io', 'emails': ['a@other.com']})
        self.assertEqual((fields['website'], source), ('https://acme.io', 'card'))

    def test_free_mail_is_not_a_website(self):
        fields, source = norm.normalize_card({'name': 'A', 'emails': ['a@gmail.com']})
        self.assertEqual((fields['website'], source), ('', ''))

    def test_empty_card_rejected(self):
        with self.assertRaises(ValueError):
            norm.normalize_card({'name': ' ', 'phones': [], 'location_inferred': True})

    def test_json_in_code_fence(self):
        self.assertEqual(norm.parse_json_object('```json\n{"a": 1}\n```'), {'a': 1})
        with self.assertRaises(ValueError):
            norm.parse_json_object('no json here')

    def test_research_rules(self):
        research = norm.normalize_research({
            'linkedin': {'value': 'https://evil.example/in/x', 'confidence': 'high'},
            'products': {'value': ['Pumps', ' Valves '], 'confidence': 'Medium'},
            'revenue': {'value': '', 'confidence': 'high'},
            'founded': {'value': 1998, 'confidence': 'unsure'},
        })
        self.assertEqual(research['linkedin'], {'value': '', 'confidence': 'not_found', 'note': ''})
        self.assertEqual(research['products']['value'], 'Pumps; Valves')
        self.assertEqual(research['products']['confidence'], 'medium')
        self.assertEqual(research['revenue']['confidence'], 'not_found')
        self.assertEqual(research['founded'], {'value': '1998', 'confidence': 'low', 'note': ''})
        self.assertEqual(set(research), set(norm.RESEARCH_KEYS))

    def test_functional_director(self):
        self.assertTrue(norm.is_functional_director('Sales Director'))
        self.assertFalse(norm.is_functional_director('Director'))
        self.assertFalse(norm.is_functional_director('Managing Director'))
