import re

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tools.translate import _

from .leadedge_ai_ai_service import PROVIDER_SELECTION
from .leadedge_ai_normalize import is_functional_director, split_values, text
from .leadedge_ai_research import CONFIDENCE_SELECTION, RESEARCH_KEY_SELECTION

CONFIDENT = ('high', 'medium')


class LeadedgeAiScan(models.Model):
    _name = 'leadedge_ai.scan'
    _description = 'Business Card Scan'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'create_date desc, id desc'

    name = fields.Char(compute='_compute_name', store=True)
    state = fields.Selection(
        [('draft', 'New'), ('extracted', 'Reviewed'), ('done', 'Saved')],
        string='Status', default='draft', required=True, tracking=True,
    )
    user_id = fields.Many2one('res.users', string='Scanned by', default=lambda self: self.env.user, index=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True, index=True)

    # Card photos (Odoo resizes larger uploads to fit 1600 px)
    image_front = fields.Image('Front', max_width=1600, max_height=1600, attachment=True)
    image_back = fields.Image('Back', max_width=1600, max_height=1600, attachment=True)
    provider = fields.Selection(PROVIDER_SELECTION, string='Read by', readonly=True)

    # What the card says
    contact_name = fields.Char('Contact Name', tracking=True)
    function = fields.Char('Designation')
    company_name = fields.Char('Company Name', tracking=True)
    phones = fields.Char('Phone(s)', help="Separate several numbers with commas.")
    emails = fields.Char('Email(s)', help="Separate several addresses with commas.")
    website = fields.Char()
    website_source = fields.Selection(
        [('card', 'Printed on card'), ('email_domain', 'Guessed from email domain')],
        readonly=True,
    )
    street = fields.Text('Address', help="The address exactly as printed on the card.")
    tagline = fields.Char('Tagline / Services')
    city = fields.Char()
    state_id = fields.Many2one('res.country.state', string='State', domain="[('country_id', '=?', country_id)]")
    country_id = fields.Many2one('res.country', string='Country')
    location_inferred = fields.Boolean(
        readonly=True, help="The AI filled in the country/state/city instead of reading them from the card.",
    )
    is_business_card = fields.Boolean(
        'Looks Like a Business Card', default=True, readonly=True, copy=False,
        help="Unticked when the AI reported that the photo is not a business card.",
    )

    # Classification
    industry_id = fields.Many2one('res.partner.industry', string='Industry')
    industry_confidence = fields.Selection(CONFIDENCE_SELECTION, readonly=True)
    designation_level_id = fields.Many2one('leadedge_ai.designation.level', string='Designation Level')
    designation_confidence = fields.Selection(CONFIDENCE_SELECTION, readonly=True)

    # Research
    research_line_ids = fields.One2many('leadedge_ai.research.line', 'scan_id', string='Research')
    source_ids = fields.One2many('leadedge_ai.research.source', 'scan_id', string='Sources')
    research_date = fields.Datetime(readonly=True)

    # Results
    lead_id = fields.Many2one('crm.lead', string='Lead', readonly=True, copy=False)
    partner_id = fields.Many2one('res.partner', string='Contact', readonly=True, copy=False)
    duplicate_partner_ids = fields.Many2many('res.partner', compute='_compute_duplicates', string='Similar Contacts')
    duplicate_lead_ids = fields.Many2many('crm.lead', compute='_compute_duplicates', string='Similar Leads')

    _company_rule_idx = models.Index('(company_id, user_id)')

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends('contact_name', 'company_name')
    def _compute_name(self):
        for scan in self:
            scan.name = ' - '.join(filter(None, [scan.contact_name, scan.company_name])) or _('New scan')

    def _email_list(self):
        return split_values(self.emails or '', lower=True)

    def _phone_list(self):
        return split_values(self.phones or '')

    def _format_phone(self, number, force_format, country=None):
        """Format a number with Odoo's phone tools, using the card's country.

        Returns the number unchanged when it cannot be parsed, or when the
        `phonenumbers` Python library is not installed.
        """
        country = country or self.country_id or self.company_id.country_id
        return self.env['res.partner']._phone_format(
            number=number, country=country, force_format=force_format,
        ) or number

    def _sanitized_phones(self):
        """Sanitized (E.164) form of each phone with enough digits to be meaningful."""
        return [
            self._format_phone(phone, 'E164')
            for phone in self._phone_list() if len(re.sub(r'\D', '', phone)) >= 6
        ]

    @api.depends('emails', 'phones', 'company_name', 'country_id', 'partner_id', 'lead_id')
    def _compute_duplicates(self):
        Partner, Lead = self.env['res.partner'], self.env['crm.lead']
        for scan in self:
            partner_domains, lead_domains = [], []
            for email in scan._email_list():
                partner_domains.append([('email', '=ilike', email)])
                lead_domains.append([('email_from', '=ilike', email)])
            # phone_sanitized is Odoo's E.164 copy of the phone, so "0711 / 1234567"
            # and "+49 711 123 4567" match.
            for phone in scan._sanitized_phones():
                partner_domains.append([('phone_sanitized', '=', phone)])
                lead_domains.append([('phone_sanitized', '=', phone)])
            if scan.company_name:
                partner_domains.append([('parent_id', '=', False), ('name', '=ilike', scan.company_name)])
            partners = Partner.search(Domain.OR(partner_domains), limit=5) if partner_domains else Partner
            leads = Lead.search(Domain.OR(lead_domains), limit=5) if lead_domains else Lead
            scan.duplicate_partner_ids = partners - scan.partner_id - scan.partner_id.parent_id
            scan.duplicate_lead_ids = leads - scan.lead_id

    # ------------------------------------------------------------------
    # Step 1: read the card
    # ------------------------------------------------------------------
    def action_extract(self):
        self.ensure_one()
        fields_read, website_source, provider = self.env['leadedge_ai.ai.service'].extract_card(
            [self.image_front, self.image_back]
        )
        country, state = self._resolve_location(fields_read['country'], fields_read['state'])
        phones = [self._format_phone(phone, 'INTERNATIONAL', country) for phone in fields_read['phones']]
        self.write({
            'contact_name': fields_read['name'],
            'function': fields_read['designation'],
            'company_name': fields_read['company'],
            'phones': ', '.join(split_values(phones)),
            'emails': ', '.join(fields_read['emails']),
            'website': fields_read['website'],
            'website_source': website_source or False,
            'street': fields_read['address'],
            'tagline': fields_read['tagline'],
            'city': fields_read['city'],
            'country_id': country.id,
            'state_id': state.id,
            'location_inferred': fields_read['location_inferred'],
            'is_business_card': fields_read['is_business_card'],
            'provider': provider,
            'state': 'extracted',
        })
        return True

    @api.model
    def _resolve_location(self, country_name, state_name):
        """Match names to Odoo countries/states. Only an exact, single match counts."""
        Country, State = self.env['res.country'], self.env['res.country.state']
        country_name, state_name = text(country_name), text(state_name)
        if not country_name:
            return Country, State
        countries = Country.with_context(lang='en_US').search(
            ['|', ('name', '=ilike', country_name), ('code', '=ilike', country_name)], limit=2,
        )
        if len(countries) != 1:
            return Country, State
        if not state_name:
            return countries, State
        states = State.with_context(lang='en_US').search([
            ('country_id', '=', countries.id),
            '|', ('name', '=ilike', state_name), ('code', '=ilike', state_name),
        ], limit=2)
        return countries, (states if len(states) == 1 else State)

    # ------------------------------------------------------------------
    # Step 2: research and classify
    # ------------------------------------------------------------------
    def _card_dict(self):
        return {
            'name': self.contact_name or '',
            'designation': self.function or '',
            'company': self.company_name or '',
            'website': self.website or '',
            'address': self.street or '',
        }

    def action_research(self):
        self.ensure_one()
        research, sources = self.env['leadedge_ai.ai.service'].research(self._card_dict())
        self.research_line_ids.unlink()
        self.source_ids.unlink()
        self.write({
            'research_line_ids': [
                fields.Command.create({
                    'sequence': index,
                    'key': key,
                    'value': research[key]['value'],
                    'confidence': research[key]['confidence'],
                    'note': research[key]['note'],
                })
                for index, (key, _label) in enumerate(RESEARCH_KEY_SELECTION)
            ],
            'source_ids': [
                fields.Command.create({'sequence': index, 'title': src['title'][:500], 'url': src['url']})
                for index, src in enumerate(sources)
            ],
            'research_date': fields.Datetime.now(),
        })
        if self.env['ir.config_parameter'].sudo().get_bool('leadedge_ai.auto_classify', True):
            self.action_classify()
        return True

    def action_classify(self):
        self.ensure_one()
        evidence = {
            line.key: line.value
            for line in self.research_line_ids
            if line.key in ('about', 'industry', 'products') and line.confidence in CONFIDENT and line.value
        }
        card = {
            'company': self.company_name or '',
            'website': self.website or '',
            'tagline': self.tagline or '',
            'designation': self.function or '',
        }
        if not any(card.values()) and not evidence:
            raise UserError(_('Add a company, designation or research before classifying.'))

        industries = self.env['res.partner.industry'].search([])
        levels = self.env['leadedge_ai.designation.level'].search([])
        raw = self.env['leadedge_ai.ai.service'].classify(
            card, evidence,
            [{'id': i.id, 'name': i.full_name or i.name} for i in industries],
            [{'id': lvl.id, 'name': lvl.name, 'description': lvl.description or ''} for lvl in levels],
        )

        # Never trust ids from the AI: keep them only if confident and present in the lists.
        industry = self.env['res.partner.industry']
        if raw.get('industry_confidence') in CONFIDENT and isinstance(raw.get('industry_id'), int):
            industry = industries.filtered(lambda i: i.id == raw['industry_id'])
        level = self.env['leadedge_ai.designation.level']
        level_confidence = raw.get('designation_confidence')
        senior = self.env.ref('leadedge_ai.designation_level_senior', raise_if_not_found=False)
        if senior and senior.active and is_functional_director(self.function):
            # Functional directors (e.g. Sales Director) are senior management, not CXO.
            level, level_confidence = senior, 'high'
        elif self.function and level_confidence in CONFIDENT and isinstance(raw.get('designation_level_id'), int):
            level = levels.filtered(lambda lvl: lvl.id == raw['designation_level_id'])

        self.write({
            'industry_id': industry.id,
            'industry_confidence': raw['industry_confidence'] if industry else 'not_found',
            'designation_level_id': level.id,
            'designation_confidence': level_confidence if level else 'not_found',
        })
        return True

    # ------------------------------------------------------------------
    # Step 3: save to Odoo
    # ------------------------------------------------------------------
    def _check_has_identity(self):
        if not (self.contact_name or self.company_name):
            raise UserError(_('Add a name or company first.'))

    def _notes_html(self):
        """Card extras + research, as HTML for the lead/contact notes."""
        self.ensure_one()
        rows = []

        def add(label, value):
            if value:
                rows.append(Markup('<li><strong>%s:</strong> %s</li>') % (label, value))

        add(_('Designation level'), self.designation_level_id.name)
        add(_('Industry'), self.industry_id.full_name or self.industry_id.name)
        add(_('Tagline'), self.tagline)
        add(_('Other phones'), ', '.join(self._phone_list()[1:]))
        add(_('Other emails'), ', '.join(self._email_list()[1:]))
        html = Markup('<p><strong>%s</strong></p><ul>%s</ul>') % (_('From the business card'), Markup('').join(rows)) if rows else Markup('')

        findings = self.research_line_ids.filtered('value')
        if findings:
            items = Markup('').join(
                Markup('<li><strong>%s:</strong> %s <em>(%s)</em></li>') % (
                    dict(RESEARCH_KEY_SELECTION)[line.key], line.value,
                    dict(CONFIDENCE_SELECTION)[line.confidence],
                )
                for line in findings
            )
            html += Markup('<p><strong>%s</strong></p><ul>%s</ul>') % (_('Research'), items)
        if self.source_ids:
            links = Markup('').join(
                Markup('<li><a href="%s" target="_blank" rel="noopener noreferrer">%s</a></li>') % (src.url, src.title)
                for src in self.source_ids if src.url.startswith(('http://', 'https://'))
            )
            html += Markup('<p><strong>%s</strong></p><ul>%s</ul>') % (_('Sources'), links)
        return html

    def _attach_images(self, record):
        """Copy the card photos onto the created lead/contact."""
        for label, image in ((_('Card front'), self.image_front), (_('Card back'), self.image_back)):
            if image:
                extension = (image.mimetype or 'image/jpeg').rpartition('/')[2]
                self.env['ir.attachment'].create({
                    'name': '%s - %s.%s' % (label, self.name, extension),
                    'raw': image,
                    'res_model': record._name,
                    'res_id': record.id,
                })

    def _find_or_create_company(self):
        if not self.company_name:
            return self.env['res.partner']
        # Odoo 20: an organisation is a top-level partner (is_company only reflects a VAT number).
        company = self.env['res.partner'].search(
            [('parent_id', '=', False), ('name', '=ilike', self.company_name)],
            order='is_company desc, id', limit=1,
        )
        if company:
            return company
        return self.env['res.partner'].create({
            'name': self.company_name,
            'website': self.website or False,
            'street': self.street or False,
            'city': self.city or False,
            'state_id': self.state_id.id,
            'country_id': self.country_id.id,
            'industry_id': self.industry_id.id,
        })

    def _find_existing_person(self):
        """An existing contact that is clearly this person: same name, and same email or phone.

        A matching email or phone alone is not enough, because shared mailboxes
        and switchboard numbers (sales@..., the office line) belong to many people.
        """
        if not self.contact_name:
            return self.env['res.partner']
        domains = [[('email', '=ilike', email)] for email in self._email_list()]
        domains += [[('phone_sanitized', '=', phone)] for phone in self._sanitized_phones()]
        if not domains:
            return self.env['res.partner']
        candidates = self.env['res.partner'].search(Domain.OR(domains), order='id', limit=20)
        name = ' '.join(self.contact_name.split()).casefold()
        return candidates.filtered(lambda p: ' '.join((p.name or '').split()).casefold() == name)[:1]

    def _link_partner(self, partner, reason):
        """Use an existing contact for this scan instead of creating a new one."""
        self.ensure_one()
        self._attach_images(partner)
        partner.message_post(
            body=Markup('<p>%s</p>') % _('Business card scanned again.') + self._notes_html(),
        )
        self.write({'partner_id': partner.id, 'state': 'done'})
        if self.lead_id and not self.lead_id.partner_id:
            self.lead_id.partner_id = partner
        self.message_post(body=_(
            'Linked to existing contact %(contact)s (%(reason)s).',
            contact=partner._get_html_link(), reason=reason,
        ))
        return self._action_open(partner)

    def action_create_contact(self):
        self.ensure_one()
        self._check_has_identity()
        if self.partner_id:
            return self._action_open(self.partner_id)
        existing = self._find_existing_person()
        if existing:
            return self._link_partner(existing, _('same name and email or phone'))
        company = self._find_or_create_company()
        if self.contact_name:
            partner = self.env['res.partner'].create({
                'name': self.contact_name,
                'parent_id': company.id,
                'function': self.function or False,
                'email': (self._email_list() or [False])[0],
                'phone': (self._phone_list() or [False])[0],
                'website': self.website or False,
                'street': self.street or False,
                'city': self.city or False,
                'state_id': self.state_id.id,
                'country_id': self.country_id.id,
                'comment': self._notes_html(),
            })
        else:
            partner = company
        self._attach_images(partner)
        self.write({'partner_id': partner.id, 'state': 'done'})
        if self.lead_id and not self.lead_id.partner_id:
            self.lead_id.partner_id = partner
        self.message_post(body=_('Contact created: %s', partner._get_html_link()))
        return self._action_open(partner)

    def action_create_lead(self):
        self.ensure_one()
        self._check_has_identity()
        if self.lead_id:
            return self._action_open(self.lead_id)
        lead = self.env['crm.lead'].create({
            'name': self.company_name or self.contact_name,
            'partner_id': self.partner_id.id,
            'contact_name': self.contact_name or False,
            'partner_name': self.company_name or False,
            'function': self.function or False,
            'email_from': (self._email_list() or [False])[0],
            'phone': (self._phone_list() or [False])[0],
            'website': self.website or False,
            'street': self.street or False,
            'city': self.city or False,
            'state_id': self.state_id.id,
            'country_id': self.country_id.id,
            # The salesperson is whoever scanned the card, not whoever clicks the button.
            'user_id': (self.user_id or self.env.user).id,
            'description': self._notes_html(),
        })
        self._attach_images(lead)
        self.write({'lead_id': lead.id, 'state': 'done'})
        self.message_post(body=_('Lead created: %s', lead._get_html_link()))
        return self._action_open(lead)

    def _action_open(self, record):
        return {
            'type': 'ir.actions.act_window',
            'res_model': record._name,
            'res_id': record.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def action_open_lead(self):
        return self._action_open(self.lead_id)

    def action_open_partner(self):
        return self._action_open(self.partner_id)

    def action_reset_draft(self):
        self.write({'state': 'draft'})
