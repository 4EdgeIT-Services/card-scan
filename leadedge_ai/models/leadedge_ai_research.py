from odoo import api, fields, models

RESEARCH_KEY_SELECTION = [
    ('linkedin', 'LinkedIn'),
    ('tenure', 'Professional Background'),
    ('about', 'Company Overview'),
    ('industry', 'Industry'),
    ('founded', 'Established'),
    ('employees', 'Employees'),
    ('revenue', 'Revenue'),
    ('subsidiaries', 'Subsidiaries'),
    ('management', 'Management'),
    ('products', 'Products & Services'),
]

CONFIDENCE_SELECTION = [
    ('high', 'High'),
    ('medium', 'Medium'),
    ('low', 'Low'),
    ('not_found', 'Not found'),
]

PERSON_KEYS = ('linkedin', 'tenure')


class LeadedgeAiResearchLine(models.Model):
    _name = 'leadedge_ai.research.line'
    _description = 'LeadEdge AI Research Finding'
    _order = 'scan_id, sequence, id'

    scan_id = fields.Many2one('leadedge_ai.scan', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    key = fields.Selection(RESEARCH_KEY_SELECTION, string='Topic', required=True)
    subject = fields.Selection(
        [('person', 'Person'), ('company', 'Company')],
        compute='_compute_subject', store=True,
    )
    value = fields.Text()
    confidence = fields.Selection(CONFIDENCE_SELECTION, default='not_found', required=True)
    note = fields.Char(string='Source / Note')

    @api.depends('key')
    def _compute_subject(self):
        for line in self:
            line.subject = 'person' if line.key in PERSON_KEYS else 'company'


class LeadedgeAiResearchSource(models.Model):
    _name = 'leadedge_ai.research.source'
    _description = 'LeadEdge AI Research Source'
    _order = 'scan_id, sequence, id'

    scan_id = fields.Many2one('leadedge_ai.scan', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    title = fields.Char(required=True)
    url = fields.Char(string='URL', required=True)
