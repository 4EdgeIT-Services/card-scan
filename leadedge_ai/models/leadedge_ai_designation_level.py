from odoo import fields, models


class LeadedgeAiDesignationLevel(models.Model):
    _name = 'leadedge_ai.designation.level'
    _description = 'Designation Level'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    description = fields.Text(
        translate=True,
        help="Which job titles belong to this level. The AI reads this text when it classifies a card.",
    )
    active = fields.Boolean(default=True)

    _name_uniq = models.Constraint('unique(name)', 'A designation level with this name already exists.')
