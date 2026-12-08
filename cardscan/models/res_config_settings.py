from odoo import fields, models

from .cardscan_ai_service import (
    DEFAULT_GEMINI_MODEL, DEFAULT_GROQ_RESEARCH_MODEL, DEFAULT_GROQ_VISION_MODEL,
)


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    cardscan_groq_api_key = fields.Char('Groq API Key', config_parameter='cardscan.groq_api_key')
    cardscan_gemini_api_key = fields.Char('Gemini API Key', config_parameter='cardscan.gemini_api_key')
    cardscan_tavily_api_key = fields.Char('Tavily API Key', config_parameter='cardscan.tavily_api_key')
    cardscan_groq_vision_model = fields.Char(
        'Groq Vision Model', config_parameter='cardscan.groq_vision_model', default=DEFAULT_GROQ_VISION_MODEL,
    )
    cardscan_groq_research_model = fields.Char(
        'Groq Research Model', config_parameter='cardscan.groq_research_model', default=DEFAULT_GROQ_RESEARCH_MODEL,
    )
    cardscan_gemini_model = fields.Char(
        'Gemini Model', config_parameter='cardscan.gemini_model', default=DEFAULT_GEMINI_MODEL,
    )
    cardscan_auto_classify = fields.Boolean(
        'Classify after research', config_parameter='cardscan.auto_classify', default=True,
    )
