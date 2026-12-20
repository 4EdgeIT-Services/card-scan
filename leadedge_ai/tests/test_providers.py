import json
import sys
import types
from types import SimpleNamespace
from unittest.mock import patch

import requests

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.leadedge_ai.models.leadedge_ai_ai_service import (
    DEFAULT_ANTHROPIC_MODEL, DEFAULT_OPENAI_MODEL, EXTRACTION_SCHEMA, GEMINI_URL, GROQ_CHAT_URL,
    OPENAI_CHAT_URL, OPENAI_RESPONSES_URL, TAVILY_URL, LeadedgeAiAiService,
)
from odoo.addons.leadedge_ai.tests.test_scan import CARD, _jpeg_b64

RESEARCH_REPLY = {
    'about': {'value': 'Makes pumps', 'confidence': 'high', 'note': 'https://zentrix.example/about'},
    'industry': {'value': 'Machinery', 'confidence': 'medium', 'note': ''},
}


def _chat_reply(payload):
    return {'choices': [{'message': {'content': json.dumps(payload)}}]}


def _fake_anthropic(responses, calls):
    """A stand-in for the `anthropic` package: records every create() call and returns
    the given responses (or raises them) in order."""
    module = types.ModuleType('anthropic')

    class APIStatusError(Exception):
        def __init__(self, message='error', status_code=500):
            super().__init__(message)
            self.message, self.status_code = message, status_code

    class APIConnectionError(Exception):
        pass

    module.APIStatusError = APIStatusError
    module.APIConnectionError = APIConnectionError
    module.APITimeoutError = type('APITimeoutError', (APIConnectionError,), {})
    for name in ('BadRequestError', 'AuthenticationError', 'PermissionDeniedError', 'NotFoundError', 'RateLimitError'):
        setattr(module, name, type(name, (APIStatusError,), {}))

    def create(**params):
        calls.append({**params, 'messages': list(params['messages'])})
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    class Anthropic:
        def __init__(self, **options):
            calls.append({'client_options': options})
            self.beta = SimpleNamespace(messages=SimpleNamespace(create=create))

    module.Anthropic = Anthropic
    return module


def _claude_response(text='', stop_reason='end_turn', blocks=(), container=None):
    content = list(blocks) + ([SimpleNamespace(type='text', text=text, citations=None)] if text else [])
    return SimpleNamespace(content=content, stop_reason=stop_reason, container=container)


@tagged('post_install', '-at_install')
class TestProviders(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.params = cls.env['ir.config_parameter'].sudo()
        cls.params.set_bool('leadedge_ai.auto_classify', False)
        # Start every test from a database with no provider set up.
        for key in ('groq_api_key', 'openai_api_key', 'anthropic_api_key', 'gemini_api_key', 'tavily_api_key',
                    'custom_base_url', 'custom_api_key', 'custom_model'):
            cls.params.set_str('leadedge_ai.%s' % key, '')
        cls.scan = cls.env['leadedge_ai.scan'].create({
            'image_front': _jpeg_b64(), 'contact_name': 'Priya Sharma', 'company_name': 'Zentrix Pumps',
            'function': 'Sales Director', 'state': 'extracted',
        })

    def _set(self, **values):
        for key, value in values.items():
            self.params.set_str('leadedge_ai.%s' % key, value)

    def _patch_http(self, handler):
        """Replace every HTTP call; handler(url, payload, headers) returns the JSON reply."""
        self.requests = []

        def fake_post(service, url, payload, headers=None, timeout=30):
            self.requests.append({'url': url, 'payload': payload, 'headers': headers or {}})
            return handler(url, payload, headers or {})

        return patch.object(LeadedgeAiAiService, '_post_json', autospec=True, side_effect=fake_post)

    def _patch_anthropic(self, *responses):
        self.claude_calls = []
        return patch.dict(sys.modules, {'anthropic': _fake_anthropic(list(responses), self.claude_calls)})

    # ------------------------------------------------------------------
    # Card reading
    # ------------------------------------------------------------------
    def test_openai_card_reading(self):
        self._set(extract_provider='openai', openai_api_key='sk-test')
        with self._patch_http(lambda url, payload, headers: _chat_reply(CARD)):
            self.scan.action_extract()
        request = self.requests[0]
        self.assertEqual(request['url'], OPENAI_CHAT_URL)
        self.assertEqual(request['payload']['model'], DEFAULT_OPENAI_MODEL)
        self.assertNotIn('temperature', request['payload'], 'OpenAI models only take their default temperature')
        self.assertEqual(request['headers'], {'Authorization': 'Bearer sk-test'})
        image = request['payload']['messages'][0]['content'][1]
        self.assertTrue(image['image_url']['url'].startswith('data:image/jpeg;base64,'))
        self.assertEqual(self.scan.provider, 'openai')
        self.assertEqual(self.scan.contact_name, 'Priya Sharma')

    def test_custom_endpoint_without_key(self):
        self._set(extract_provider='custom', custom_base_url='http://localhost:11434/v1/', custom_model='llava')
        with self._patch_http(lambda url, payload, headers: _chat_reply(CARD)):
            self.scan.action_extract()
        request = self.requests[0]
        self.assertEqual(request['url'], 'http://localhost:11434/v1/chat/completions')
        self.assertEqual(request['headers'], {}, 'A local server needs no key')
        self.assertEqual(request['payload']['model'], 'llava')
        self.assertEqual(request['payload']['temperature'], 0)
        self.assertEqual(self.scan.provider, 'custom')

    def test_fallback_skips_providers_that_are_not_set_up(self):
        self._set(extract_provider='anthropic', extract_fallback='groq', groq_api_key='gsk-test')
        with self._patch_http(lambda url, payload, headers: _chat_reply(CARD)):
            self.scan.action_extract()
        self.assertEqual(self.requests[0]['url'], GROQ_CHAT_URL)
        self.assertEqual(self.scan.provider, 'groq')

    def test_no_fallback_by_default(self):
        self._set(extract_provider='groq', groq_api_key='gsk', gemini_api_key='g-test', extract_fallback='')

        def handler(url, payload, headers):
            raise UserError('Groq is down')

        with self._patch_http(handler), self.assertRaisesRegex(UserError, 'Groq is down'):
            self.scan.action_extract()
        self.assertEqual([r['url'] for r in self.requests], [GROQ_CHAT_URL], 'Gemini is not tried unless chosen')

    def test_nothing_set_up(self):
        self._set(extract_provider='openai', extract_fallback='none')
        with self._patch_http(lambda *args: self.fail('No call expected')), \
                self.assertRaisesRegex(UserError, 'Card reading is not set up: The OpenAI API key is missing'):
            self.scan.action_extract()

    def test_custom_base_url_must_be_http(self):
        self._set(extract_provider='custom', extract_fallback='none', custom_base_url='ftp://x', custom_model='m')
        with self.assertRaisesRegex(UserError, 'must start with http'):
            self.scan.action_extract()

    # ------------------------------------------------------------------
    # Research and classification
    # ------------------------------------------------------------------
    def test_openai_web_research(self):
        self._set(research_provider='openai', openai_api_key='sk-test')
        reply = {'output': [
            {'type': 'web_search_call', 'id': 'ws_1', 'status': 'completed'},
            {'type': 'message', 'content': [{
                'type': 'output_text', 'text': json.dumps(RESEARCH_REPLY),
                'annotations': [
                    {'type': 'url_citation', 'url': 'https://zentrix.example/about', 'title': 'About'},
                    {'type': 'url_citation', 'url': 'https://zentrix.example/about', 'title': 'Duplicate'},
                    {'type': 'url_citation', 'url': 'javascript:alert(1)', 'title': 'Bad'},
                ],
            }]},
        ]}
        with self._patch_http(lambda url, payload, headers: reply):
            self.scan.action_research()
        self.assertEqual([r['url'] for r in self.requests], [OPENAI_RESPONSES_URL], 'No Tavily call')
        self.assertEqual(self.requests[0]['payload']['tools'], [{'type': 'web_search'}])
        about = self.scan.research_line_ids.filtered(lambda line: line.key == 'about')
        self.assertEqual((about.value, about.confidence), ('Makes pumps', 'high'))
        self.assertEqual(self.scan.source_ids.mapped('url'), ['https://zentrix.example/about'])

    def test_gemini_web_research(self):
        self._set(research_provider='gemini', gemini_api_key='g-test')
        reply = {'candidates': [{
            'content': {'parts': [{'text': '```json\n%s\n```' % json.dumps(RESEARCH_REPLY)}]},
            'groundingMetadata': {'groundingChunks': [
                {'web': {'uri': 'https://vertexaisearch.example/redirect/1', 'title': 'zentrix.example'}},
            ]},
        }]}
        with self._patch_http(lambda url, payload, headers: reply):
            self.scan.action_research()
        payload = self.requests[0]['payload']
        self.assertEqual(payload['tools'], [{'google_search': {}}])
        self.assertNotIn('responseMimeType', payload['generationConfig'])
        self.assertEqual(self.scan.source_ids.title, 'zentrix.example')

    def test_tavily_can_be_chosen_with_openai(self):
        self._set(research_provider='openai', search_engine='tavily', openai_api_key='sk', tavily_api_key='tv')

        def handler(url, payload, headers):
            if url == TAVILY_URL:
                return {'results': [{'url': 'https://zentrix.example', 'title': 'Zentrix', 'content': 'Pumps'}]}
            return _chat_reply(RESEARCH_REPLY)

        with self._patch_http(handler):
            self.scan.action_research()
        self.assertEqual([r['url'] for r in self.requests], [TAVILY_URL] * 3 + [OPENAI_CHAT_URL])

    def test_groq_research_needs_tavily(self):
        self._set(research_provider='groq', groq_api_key='gsk', tavily_api_key='')
        with self.assertRaisesRegex(UserError, 'needs a Tavily API key'):
            self.scan.action_research()

    def test_classify_uses_the_research_provider(self):
        self._set(research_provider='gemini', gemini_api_key='g-test')
        reply = {'candidates': [{'content': {'parts': [{'text': json.dumps(
            {'industry_id': None, 'industry_confidence': 'not_found',
             'designation_level_id': None, 'designation_confidence': 'not_found'})}]}}]}
        with self._patch_http(lambda url, payload, headers: reply):
            self.scan.action_classify()
        request = self.requests[0]
        self.assertTrue(request['url'].startswith(GEMINI_URL.split('%s')[0]))
        self.assertIn('Classify a business contact', request['payload']['systemInstruction']['parts'][0]['text'])
        self.assertEqual(self.scan.designation_level_id, self.env.ref('leadedge_ai.designation_level_senior'),
                         'The functional director rule still applies')

    # ------------------------------------------------------------------
    # Claude
    # ------------------------------------------------------------------
    def test_claude_card_reading(self):
        self._set(extract_provider='anthropic', anthropic_api_key='ak-test')
        with self._patch_anthropic(_claude_response(json.dumps(CARD))):
            self.scan.action_extract()
        options, call = self.claude_calls
        self.assertEqual(options['client_options']['api_key'], 'ak-test')
        self.assertEqual(call['model'], DEFAULT_ANTHROPIC_MODEL)
        self.assertEqual(call['fallbacks'], 'default')
        self.assertEqual(call['output_config'], {
            'format': {'type': 'json_schema', 'schema': EXTRACTION_SCHEMA}, 'effort': 'low',
        })
        content = call['messages'][0]['content']
        self.assertEqual([block['type'] for block in content], ['image', 'text'], 'Images go before the prompt')
        self.assertEqual(content[0]['source']['media_type'], 'image/jpeg')
        self.assertEqual(self.scan.provider, 'anthropic')
        self.assertEqual(self.scan.contact_name, 'Priya Sharma')

    def test_claude_web_research_resumes_a_paused_turn(self):
        self._set(research_provider='anthropic', anthropic_api_key='ak-test')
        search_result = SimpleNamespace(type='web_search_tool_result', content=[
            SimpleNamespace(type='web_search_result', url='https://found.example', title='Found'),
        ])
        cited = SimpleNamespace(type='text', text=json.dumps(RESEARCH_REPLY), citations=[
            SimpleNamespace(type='web_search_result_location', url='https://cited.example', title='Cited'),
        ])
        paused = _claude_response(stop_reason='pause_turn', blocks=[search_result],
                                  container=SimpleNamespace(id='container_1'))
        with self._patch_anthropic(paused, _claude_response(blocks=[cited])):
            self.scan.action_research()
        first, second = self.claude_calls[1], self.claude_calls[3]
        self.assertEqual(first['tools'][0]['type'], 'web_search_20260318')
        self.assertEqual(first['output_config'], {'effort': 'medium'})
        self.assertEqual(second['messages'][-1], {'role': 'assistant', 'content': paused.content})
        self.assertEqual(second['container'], 'container_1')
        self.assertEqual(self.scan.source_ids.mapped('url'), ['https://found.example', 'https://cited.example'])
        about = self.scan.research_line_ids.filtered(lambda line: line.key == 'about')
        self.assertEqual(about.value, 'Makes pumps')

    def test_claude_refusal(self):
        self._set(extract_provider='anthropic', extract_fallback='none', anthropic_api_key='ak-test')
        with self._patch_anthropic(_claude_response('', stop_reason='refusal')), \
                self.assertRaisesRegex(UserError, 'declined'):
            self.scan.action_extract()

    def test_claude_rejected_key(self):
        self._set(research_provider='anthropic', anthropic_api_key='bad')
        responses = []
        module = _fake_anthropic(responses, [])
        responses.append(module.AuthenticationError('invalid x-api-key', 401))
        with patch.dict(sys.modules, {'anthropic': module}), \
                self.assertRaisesRegex(UserError, 'Claude rejected the API key'):
            self.scan.action_classify()

    def test_claude_package_missing(self):
        self._set(research_provider='anthropic', anthropic_api_key='ak-test')
        with patch.dict(sys.modules, {'anthropic': None}), \
                self.assertRaisesRegex(UserError, 'pip install anthropic'):
            self.scan.action_classify()

    # ------------------------------------------------------------------
    # Errors
    # ------------------------------------------------------------------
    def _fake_response(self, status, body):
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(body).encode()
        return response

    def test_provider_error_message_is_shown(self):
        body = {'error': {'message': 'You have no credits remaining. Add credits to continue.',
                          'type': 'insufficient_quota', 'code': 'credit_balance_exhausted'}}
        with patch('requests.post', return_value=self._fake_response(429, body)), \
                self.assertRaisesRegex(UserError, 'HTTP 429.*You have no credits remaining'):
            self.env['leadedge_ai.ai.service']._post_json(OPENAI_CHAT_URL, {}, headers={'Authorization': 'Bearer sk-x'})

    def test_api_key_is_masked_in_error_message(self):
        body = {'error': {'message': 'Model not allowed for key sk-proj-SECRET123 in this project.'}}
        with patch('requests.post', return_value=self._fake_response(400, body)), \
                self.assertRaises(UserError) as caught:
            self.env['leadedge_ai.ai.service']._post_json(
                OPENAI_CHAT_URL, {}, headers={'Authorization': 'Bearer sk-proj-SECRET123'})
        self.assertNotIn('SECRET123', str(caught.exception))
        self.assertIn('Model not allowed for key ***', str(caught.exception))

    def test_rate_limit_without_explanation(self):
        with patch('requests.post', return_value=self._fake_response(429, {})), \
                self.assertRaisesRegex(UserError, 'Wait a minute'):
            self.env['leadedge_ai.ai.service']._post_json(GROQ_CHAT_URL, {})

    # ------------------------------------------------------------------
    # Settings: Test buttons
    # ------------------------------------------------------------------
    def test_test_button_uses_unsaved_values(self):
        settings = self.env['res.config.settings'].create({
            'leadedge_ai_openai_api_key': 'sk-unsaved', 'leadedge_ai_openai_model': 'my-model',
        })
        with self._patch_http(lambda url, payload, headers: _chat_reply({'ok': True})):
            action = settings.with_context(leadedge_ai_provider='openai').action_leadedge_ai_test_provider()
        self.assertEqual(action['params']['type'], 'success')
        self.assertEqual(self.requests[0]['headers'], {'Authorization': 'Bearer sk-unsaved'})
        self.assertEqual(self.requests[0]['payload']['model'], 'my-model')
        self.assertFalse(self.params.get_str('leadedge_ai.openai_api_key'), 'Testing does not save the key')

    def test_test_button_checks_both_groq_models(self):
        settings = self.env['res.config.settings'].create({
            'leadedge_ai_groq_api_key': 'gsk', 'leadedge_ai_groq_vision_model': 'vision-m',
            'leadedge_ai_groq_research_model': 'text-m',
        })
        with self._patch_http(lambda url, payload, headers: _chat_reply({'ok': True})):
            settings.with_context(leadedge_ai_provider='groq').action_leadedge_ai_test_provider()
        self.assertEqual([r['payload']['model'] for r in self.requests], ['text-m', 'vision-m'])

    def test_test_button_reports_missing_key(self):
        settings = self.env['res.config.settings'].create({})
        with self.assertRaisesRegex(UserError, 'Tavily API key is missing'):
            settings.with_context(leadedge_ai_provider='tavily').action_leadedge_ai_test_provider()
