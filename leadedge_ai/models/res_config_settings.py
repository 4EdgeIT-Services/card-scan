from odoo import fields, models
from odoo.exceptions import UserError
from odoo.tools.translate import _

from .leadedge_ai_ai_service import (
    DEFAULT_ANTHROPIC_MODEL, DEFAULT_GEMINI_MODEL, DEFAULT_GROQ_RESEARCH_MODEL,
    DEFAULT_GROQ_VISION_MODEL, DEFAULT_OPENAI_MODEL, PROVIDER_SELECTION,
)
from .leadedge_ai_queue import AUTO_TARGET_SELECTION


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # Every field is named after its system parameter: leadedge_ai_<x> <-> leadedge_ai.<x>.
    # The Test buttons rely on this to test unsaved values.
    leadedge_ai_extract_provider = fields.Selection(
        PROVIDER_SELECTION, string='Card Reading Provider',
        config_parameter='leadedge_ai.extract_provider', default='groq',
    )
    leadedge_ai_extract_fallback = fields.Selection(
        [('none', 'None')] + PROVIDER_SELECTION, string='Fallback Provider',
        config_parameter='leadedge_ai.extract_fallback', default='none',
        help="Optional: a second provider used if the first fails or hits its limit.",
    )
    leadedge_ai_research_provider = fields.Selection(
        PROVIDER_SELECTION, string='Research Provider',
        config_parameter='leadedge_ai.research_provider', default='groq',
        help="Writes the company research and classifies the industry and seniority.",
    )
    leadedge_ai_search_engine = fields.Selection(
        [('builtin', "Provider's own web search"), ('tavily', 'Tavily')], string='Web Search',
        config_parameter='leadedge_ai.search_engine', default='builtin',
        help="OpenAI, Claude and Gemini can search the web themselves. Groq and custom providers always use Tavily.",
    )

    leadedge_ai_groq_api_key = fields.Char('Groq API Key', config_parameter='leadedge_ai.groq_api_key')
    leadedge_ai_openai_api_key = fields.Char('OpenAI API Key', config_parameter='leadedge_ai.openai_api_key')
    leadedge_ai_anthropic_api_key = fields.Char('Anthropic API Key', config_parameter='leadedge_ai.anthropic_api_key')
    leadedge_ai_gemini_api_key = fields.Char('Gemini API Key', config_parameter='leadedge_ai.gemini_api_key')
    leadedge_ai_tavily_api_key = fields.Char('Tavily API Key', config_parameter='leadedge_ai.tavily_api_key')
    leadedge_ai_custom_base_url = fields.Char(
        'Custom Base URL', config_parameter='leadedge_ai.custom_base_url',
        help="Address of an OpenAI-compatible API, ending before /chat/completions. "
             "Examples: https://openrouter.ai/api/v1, http://localhost:11434/v1 (Ollama).",
    )
    leadedge_ai_custom_api_key = fields.Char(
        'Custom API Key', config_parameter='leadedge_ai.custom_api_key', help="Leave empty for a local server that needs none.",
    )
    leadedge_ai_custom_model = fields.Char(
        'Custom Model', config_parameter='leadedge_ai.custom_model',
        help="Must be able to read images if it is used for card reading.",
    )

    leadedge_ai_groq_vision_model = fields.Char(
        'Groq Card Reading Model', config_parameter='leadedge_ai.groq_vision_model', default=DEFAULT_GROQ_VISION_MODEL,
    )
    leadedge_ai_groq_research_model = fields.Char(
        'Groq Research Model', config_parameter='leadedge_ai.groq_research_model', default=DEFAULT_GROQ_RESEARCH_MODEL,
    )
    leadedge_ai_openai_model = fields.Char(
        'OpenAI Model', config_parameter='leadedge_ai.openai_model', default=DEFAULT_OPENAI_MODEL,
    )
    leadedge_ai_anthropic_model = fields.Char(
        'Claude Model', config_parameter='leadedge_ai.anthropic_model', default=DEFAULT_ANTHROPIC_MODEL,
    )
    leadedge_ai_gemini_model = fields.Char(
        'Gemini Model', config_parameter='leadedge_ai.gemini_model', default=DEFAULT_GEMINI_MODEL,
    )
    leadedge_ai_auto_classify = fields.Boolean(
        'Classify after research', config_parameter='leadedge_ai.auto_classify', default=True,
    )
    leadedge_ai_auto_target = fields.Selection(
        AUTO_TARGET_SELECTION, string='Background Processing', config_parameter='leadedge_ai.auto_target',
        default='research', required=True,
        help="How far bulk uploads and \"Process in Background\" go on their own.",
    )

    def action_leadedge_ai_test_provider(self):
        """Test button: one small request with the values on screen, saved or not."""
        self.ensure_one()
        provider = self.env.context.get('leadedge_ai_provider')
        if not provider:
            raise UserError(_('No provider to test.'))

        def get(parameter):
            value = self['leadedge_ai_' + parameter.split('.', 1)[1]]
            return value if isinstance(value, str) else ''

        service = self.env['leadedge_ai.ai.service']
        message = service.test_provider(service._build_config(get), provider)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'type': 'success', 'message': message, 'sticky': False},
        }
