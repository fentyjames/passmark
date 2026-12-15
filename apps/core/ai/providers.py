"""Online AI providers (OpenAI, Anthropic, Google Gemini) for the AI tutor's
chat -- an opt-in next to the local Ollama server, never a replacement.

Nothing here runs unless the server .env sets AI_ONLINE_PROVIDERS_ALLOWED=true
*and* a super admin (or a granted platform admin) turned the provider on in
System configuration (`runtime_config.ai_providers()` reads every provider as
off otherwise). Plain `requests` calls: no vendor SDK, so nothing new in
requirements.txt and no SDK telemetry.

Secret handling:
* the API key comes from `secrets_store` (env first, else the encrypted
  saved key) and only ever travels in a request header -- Gemini included
  (`x-goog-api-key`, never `?key=` in the URL, which ends up in logs);
* redirects are not followed (they could carry the key to another host);
* a failure is a `ProviderError` with a short code ('auth_failed',
  'timeout', ...). Provider response bodies and exception texts are never
  passed on, because they can echo the key or the request.
"""
import json
import logging
from urllib.parse import quote

import requests

from apps.core import outbound, runtime_config, secrets_store

logger = logging.getLogger(__name__)

LABELS = {'openai': 'OpenAI', 'anthropic': 'Anthropic Claude', 'gemini': 'Google Gemini'}


class ProviderError(Exception):
    """`code` is safe to log and to show an admin; nothing else is kept."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _status_code(status):
    if status in (401, 403):
        return 'auth_failed'
    if status == 404:
        return 'not_found'
    if status == 429:
        return 'rate_limited'
    if status >= 500:
        return 'provider_error'
    if 300 <= status < 400:
        return 'redirected'
    return 'bad_request'


class OnlineProvider:
    name = ''

    def __init__(self, cfg=None):
        self.cfg = cfg or runtime_config.ai_providers()

    # ── plumbing ──
    @property
    def model(self):
        return self.cfg[f'{self.name}_model']

    @property
    def base_url(self):
        return self.cfg[f'{self.name}_base_url'].rstrip('/')

    def _key(self):
        key = secrets_store.get_secret(f'ai.{self.name}.api_key')
        if not key:
            raise ProviderError('no_api_key')
        return key

    def _headers(self, key):
        raise NotImplementedError

    def _request(self, method, path, body=None, stream=False):
        if not runtime_config.online_allowed():
            raise ProviderError('online_disabled')
        url = self.base_url + path
        # A base URL saved from System configuration is connected to via a
        # DNS-pinned, re-validated request (no rebinding between check & use).
        send = outbound.safe_request if runtime_config.is_overridden(
            'ai_providers', f'{self.name}_base_url') else requests.request
        headers = self._headers(self._key())
        try:
            resp = send(method, url, headers=headers,
                        data=json.dumps(body) if body is not None else None,
                        timeout=self.cfg['online_timeout'], stream=stream,
                        allow_redirects=False)
        except outbound.OutboundBlocked as exc:
            raise ProviderError(exc.code)
        except requests.Timeout:
            raise ProviderError('timeout')
        except requests.RequestException:
            raise ProviderError('network')
        if resp.status_code >= 300:
            resp.close()
            raise ProviderError(_status_code(resp.status_code))
        return resp

    def _json(self, resp):
        try:
            return resp.json()
        except ValueError:
            raise ProviderError('bad_response')

    @staticmethod
    def _sse(resp):
        """Yield each `data:` payload of a server-sent-events response as JSON."""
        for raw in resp.iter_lines(decode_unicode=True):
            if not raw or not raw.startswith('data:'):
                continue
            data = raw[5:].strip()
            if data == '[DONE]':
                return
            try:
                yield json.loads(data)
            except ValueError:
                continue

    # ── public ──
    def chat(self, messages, temperature=0.7, max_tokens=1024, stream=False):
        """Content string, or a generator of text chunks when `stream`."""
        raise NotImplementedError

    def list_models(self):
        raise NotImplementedError

    def test_connection(self):
        """List the account's models -- a free call that proves the key works
        without spending tokens. Never raises."""
        try:
            models = self.list_models()
        except ProviderError as e:
            return {'ok': False, 'error': e.code}
        except Exception:
            logger.warning('AI provider %s test failed unexpectedly', self.name)
            return {'ok': False, 'error': 'failed'}
        return {'ok': True, 'models': models[:100], 'model_listed': self.model in models}


class OpenAIProvider(OnlineProvider):
    """OpenAI Chat Completions; also fits OpenAI-compatible base URLs."""
    name = 'openai'

    def _headers(self, key):
        return {'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}

    def chat(self, messages, temperature=0.7, max_tokens=1024, stream=False):
        body = {'model': self.model, 'messages': messages, 'temperature': temperature,
                'max_tokens': max_tokens, 'stream': stream}
        resp = self._request('POST', '/chat/completions', body, stream=stream)
        if stream:
            return self._stream(resp)
        try:
            return self._json(resp)['choices'][0]['message']['content'] or ''
        except (KeyError, IndexError, TypeError):
            raise ProviderError('bad_response')

    def _stream(self, resp):
        with resp:
            for event in self._sse(resp):
                try:
                    text = event['choices'][0].get('delta', {}).get('content')
                except (KeyError, IndexError, TypeError, AttributeError):
                    continue
                if text:
                    yield text

    def list_models(self):
        data = self._json(self._request('GET', '/models'))
        return sorted(m.get('id', '') for m in data.get('data', []) if isinstance(m, dict) and m.get('id'))


def _split_system(messages):
    system = '\n\n'.join(m['content'] for m in messages if m.get('role') == 'system' and m.get('content'))
    rest = [m for m in messages if m.get('role') in ('user', 'assistant') and m.get('content')]
    return system, rest


class AnthropicProvider(OnlineProvider):
    name = 'anthropic'
    API_VERSION = '2023-06-01'

    def _headers(self, key):
        return {'x-api-key': key, 'anthropic-version': self.API_VERSION,
                'Content-Type': 'application/json'}

    def chat(self, messages, temperature=0.7, max_tokens=1024, stream=False):
        system, rest = _split_system(messages)
        body = {'model': self.model, 'max_tokens': max_tokens, 'messages': rest,
                'temperature': max(0.0, min(float(temperature), 1.0)), 'stream': stream}
        if system:
            body['system'] = system
        resp = self._request('POST', '/v1/messages', body, stream=stream)
        if stream:
            return self._stream(resp)
        try:
            parts = self._json(resp)['content']
            return ''.join(p.get('text', '') for p in parts if p.get('type') == 'text')
        except (KeyError, TypeError, AttributeError):
            raise ProviderError('bad_response')

    def _stream(self, resp):
        with resp:
            for event in self._sse(resp):
                if event.get('type') == 'content_block_delta':
                    text = (event.get('delta') or {}).get('text')
                    if text:
                        yield text
                elif event.get('type') == 'error':
                    raise ProviderError('provider_error')

    def list_models(self):
        data = self._json(self._request('GET', '/v1/models?limit=100'))
        return sorted(m.get('id', '') for m in data.get('data', []) if isinstance(m, dict) and m.get('id'))


class GeminiProvider(OnlineProvider):
    name = 'gemini'

    def _headers(self, key):
        return {'x-goog-api-key': key, 'Content-Type': 'application/json'}

    def _body(self, messages, temperature, max_tokens):
        system, rest = _split_system(messages)
        body = {
            'contents': [{'role': 'model' if m['role'] == 'assistant' else 'user',
                          'parts': [{'text': m['content']}]} for m in rest],
            'generationConfig': {'temperature': temperature, 'maxOutputTokens': max_tokens},
        }
        if system:
            body['systemInstruction'] = {'parts': [{'text': system}]}
        return body

    @staticmethod
    def _text(payload):
        try:
            parts = payload['candidates'][0]['content']['parts']
        except (KeyError, IndexError, TypeError):
            return None
        return ''.join(p.get('text', '') for p in parts if isinstance(p, dict))

    def chat(self, messages, temperature=0.7, max_tokens=1024, stream=False):
        model = quote(self.model, safe='')    # the model name is a path segment
        body = self._body(messages, temperature, max_tokens)
        if stream:
            resp = self._request('POST', f'/v1beta/models/{model}:streamGenerateContent?alt=sse',
                                 body, stream=True)
            return self._stream(resp)
        text = self._text(self._json(self._request('POST', f'/v1beta/models/{model}:generateContent', body)))
        if text is None:
            raise ProviderError('bad_response')
        return text

    def _stream(self, resp):
        with resp:
            for event in self._sse(resp):
                text = self._text(event)
                if text:
                    yield text

    def list_models(self):
        data = self._json(self._request('GET', '/v1beta/models?pageSize=100'))
        names = [m.get('name', '') for m in data.get('models', []) if isinstance(m, dict)]
        return sorted(n.split('/', 1)[1] if n.startswith('models/') else n for n in names if n)


PROVIDERS = {'openai': OpenAIProvider, 'anthropic': AnthropicProvider, 'gemini': GeminiProvider}


def get_provider(name, cfg=None):
    return PROVIDERS[name](cfg)
