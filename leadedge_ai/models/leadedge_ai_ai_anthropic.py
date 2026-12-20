"""Claude (Anthropic) support for the AI service, using the official `anthropic` SDK.

The SDK is imported only when Claude is used, so the module installs and works
with the other providers on servers where the package is not installed.
"""
import logging

from odoo import api, models
from odoo.exceptions import UserError
from odoo.tools.translate import _

from .leadedge_ai_ai_service import WEB_RESEARCH_TIMEOUT, LeadedgeAiTemporaryError
from .leadedge_ai_normalize import parse_json_object

_logger = logging.getLogger(__name__)

MAX_TOKENS = 16000
# A web research turn can pause while the server is still searching; it is resumed this many times at most.
MAX_RESEARCH_RESUMES = 3
WEB_SEARCH_MAX_USES = 5
# Models older than these do not take the effort setting.
NO_EFFORT_MODEL_PREFIXES = ('claude-3', 'claude-haiku-4', 'claude-sonnet-4-5', 'claude-opus-4-1', 'claude-opus-4-0')


class LeadedgeAiAiService(models.AbstractModel):
    _inherit = 'leadedge_ai.ai.service'

    @api.model
    def _anthropic_create(self, config, timeout, effort, **params):
        """One Messages API call. Returns the response; raises UserError with a readable reason."""
        try:
            import anthropic
        except ImportError:
            raise UserError(_(
                'Claude needs the "anthropic" Python package on the Odoo server. '
                'Install it with: pip install anthropic'
            ))
        model = config['anthropic_model']
        if not model.startswith(NO_EFFORT_MODEL_PREFIXES):
            params['output_config'] = {**params.get('output_config', {}), 'effort': effort}
        # One SDK retry for rate limits and server errors; more would outlast the request time limit.
        client = anthropic.Anthropic(api_key=config['anthropic_key'], timeout=timeout, max_retries=1)
        try:
            # fallbacks="default": if the model declines for policy reasons, the API retries on the
            # model's default fallback. Models without fallbacks simply run alone.
            response = client.beta.messages.create(
                model=model,
                max_tokens=MAX_TOKENS,
                betas=['server-side-fallback-2026-07-01'],
                fallbacks='default',
                **params,
            )
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
            raise UserError(_('Claude rejected the API key. Check it in Settings > CRM > LeadEdge AI.'))
        except anthropic.NotFoundError:
            raise UserError(_('Claude does not know the model "%s". Check the model name in Settings.', model))
        except anthropic.RateLimitError:
            raise LeadedgeAiTemporaryError(_('The Claude usage limit was reached. Wait a minute and try again; '
                              'if it keeps happening, check your plan and billing at console.anthropic.com.'))
        except anthropic.BadRequestError as error:
            raise UserError(_('Claude rejected the request: %s', error.message))
        except anthropic.APITimeoutError:
            raise LeadedgeAiTemporaryError(_('Claude did not answer in time. Please try again.'))
        except anthropic.APIConnectionError:
            raise UserError(_('Could not reach Claude. Check the server internet connection.'))
        except anthropic.APIStatusError as error:
            raise UserError(_('Claude returned an error (HTTP %s).', error.status_code))
        if response.stop_reason == 'refusal':
            raise UserError(_('Claude declined to process this card.'))
        if response.stop_reason == 'max_tokens':
            raise UserError(_('Claude stopped before finishing its answer. Please try again.'))
        return response

    @api.model
    def _anthropic_text(self, response):
        # Text can be split into several blocks around citations; thinking blocks are skipped.
        return ''.join(block.text for block in response.content if block.type == 'text')

    @api.model
    def _complete_anthropic(self, config, prompt, images, system, timeout, schema):
        content = [
            {'type': 'image', 'source': {'type': 'base64', 'media_type': img['mime'], 'data': img['data']}}
            for img in images
        ] + [{'type': 'text', 'text': prompt}]
        params = {'messages': [{'role': 'user', 'content': content}]}
        if system:
            params['system'] = system
        if schema:
            params['output_config'] = {'format': {'type': 'json_schema', 'schema': schema}}
        # Reading a card and picking from lists are simple tasks: low effort keeps them fast.
        response = self._anthropic_create(config, timeout, 'low', **params)
        return parse_json_object(self._anthropic_text(response))

    @api.model
    def _research_web_anthropic(self, config, prompt):
        """Claude with its server-side web search tool. Returns (json_object, sources)."""
        messages = [{'role': 'user', 'content': prompt}]
        params = {
            'messages': messages,
            'tools': [{'type': 'web_search_20260318', 'name': 'web_search', 'max_uses': WEB_SEARCH_MAX_USES}],
        }
        sources = []
        for _attempt in range(MAX_RESEARCH_RESUMES + 1):
            response = self._anthropic_create(config, WEB_RESEARCH_TIMEOUT, 'medium', **params)
            sources += self._anthropic_sources(response)
            if response.stop_reason != 'pause_turn':
                return parse_json_object(self._anthropic_text(response)), sources
            # The server paused a long search: send the turn back unchanged and it carries on.
            messages.append({'role': 'assistant', 'content': response.content})
            container = getattr(response, 'container', None)
            if container:
                params['container'] = container.id
        raise UserError(_('Claude did not finish the research. Please try again.'))

    @api.model
    def _anthropic_sources(self, response):
        """Cited pages first, then every search result."""
        cited, found = [], []
        for block in response.content:
            if block.type == 'text':
                cited += [
                    {'title': c.title, 'url': c.url}
                    for c in getattr(block, 'citations', None) or [] if c.type == 'web_search_result_location'
                ]
            elif block.type == 'web_search_tool_result' and isinstance(block.content, list):
                # On error, content is a single error object instead of a list.
                found += [{'title': r.title, 'url': r.url} for r in block.content if r.type == 'web_search_result']
        return cited + found
