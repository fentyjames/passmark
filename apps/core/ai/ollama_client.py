# ai_tutor/services/ollama_client.py
"""
Ollama API client for local LLM inference.
Supports chat, generation, embeddings, and streaming.
"""

import os
import json
import logging
from typing import Optional, List, Dict, Any, Generator, AsyncGenerator
from dataclasses import dataclass

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


@dataclass
class OllamaResponse:
    """Structured response from Ollama API."""
    content: str
    model: str
    done: bool = True
    total_duration: Optional[int] = None
    load_duration: Optional[int] = None
    prompt_eval_count: Optional[int] = None
    eval_count: Optional[int] = None


@dataclass
class OllamaEmbedding:
    """Embedding response from Ollama."""
    embedding: List[float]
    model: str


class OllamaClient:
    """
    Client for interacting with Ollama local LLM server.
    Provides synchronous and asynchronous methods for all Ollama operations.
    """
    
    def __init__(
        self,
        base_url: Optional[str] = None,
        default_model: Optional[str] = None,
        timeout: Optional[int] = None
    ):
        self.base_url = (base_url or settings.OLLAMA_BASE_URL).rstrip('/')
        self._default_model = default_model
        self.timeout = timeout or settings.OLLAMA_TIMEOUT
        self.session = requests.Session()
        
        logger.info(f"OllamaClient initialized: {self.base_url}, model: {self.default_model}")

    @property
    def default_model(self) -> str:
        """The model passed in, else the one chosen in Security settings
        (falls back to OLLAMA_DEFAULT_MODEL). Read per call, so a change
        reaches the long-lived singleton client."""
        if self._default_model:
            return self._default_model
        from apps.core import runtime_config
        return runtime_config.ai_tutor()['chat_model']
    
    def _make_request(self, endpoint: str, data: Dict[str, Any]) -> Dict[str, Any]:
        """Make a POST request to Ollama API."""
        url = f"{self.base_url}/api/{endpoint}"
        try:
            response = self.session.post(
                url,
                json=data,
                timeout=self.timeout,
                stream=data.get('stream', False)
            )
            response.raise_for_status()
            return response
        except requests.exceptions.ConnectionError:
            logger.error(f"Cannot connect to Ollama at {self.base_url}")
            raise OllamaConnectionError(
                f"Cannot connect to Ollama. Is it running? "
                f"Run 'ollama serve' or check {self.base_url}"
            )
        except requests.exceptions.Timeout:
            logger.error(f"Ollama request timed out after {self.timeout}s")
            raise OllamaTimeoutError(f"Request timed out after {self.timeout} seconds")
        except requests.exceptions.RequestException as e:
            logger.error(f"Ollama request failed: {e}")
            raise OllamaAPIError(f"API request failed: {e}")

    def resolve_model(self, model: Optional[str] = None) -> str:
        """Resolve model name, falling back to an available installed model if requested model is unavailable."""
        requested = model or self.default_model
        try:
            available = self.list_models()
            available_names = [m.get('name') for m in available if m.get('name')]
            if available_names:
                if any(name == requested or name.startswith(requested + ':') or requested.startswith(name.split(':')[0]) for name in available_names):
                    return requested
                chat_models = [name for name in available_names if not any(x in name.lower() for x in ['embed', 'bge', 'rerank'])]
                if chat_models:
                    logger.info(f"Model '{requested}' not available in Ollama. Falling back to '{chat_models[0]}'.")
                    return chat_models[0]
        except Exception as e:
            logger.debug(f"Failed to check available Ollama models: {e}")
        return requested

    # ── Chat Methods ───────────────────────────────────────────────────────────
    
    def chat(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        system: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        stream: bool = False
    ) -> OllamaResponse:
        """
        Send a chat completion request to Ollama.
        
        Args:
            messages: List of {"role": "user"|"assistant"|"system", "content": "..."}
            model: Model name (defaults to configured default)
            system: System prompt override
            temperature: Sampling temperature (0.0 - 1.0)
            max_tokens: Maximum tokens to generate
            stream: Whether to stream the response
        
        Returns:
            OllamaResponse with generated content
        """
        model = self.resolve_model(model)
        
        payload = {
            'model': model,
            'messages': messages,
            'stream': stream,
        }
        
        if system:
            payload['system'] = system
        if temperature is not None:
            payload['options'] = payload.get('options', {})
            payload['options']['temperature'] = temperature
        if max_tokens is not None:
            payload['options'] = payload.get('options', {})
            payload['options']['num_predict'] = max_tokens
        
        if stream:
            return self._stream_chat(payload)
        
        response = self._make_request('chat', payload)
        data = response.json()
        
        return OllamaResponse(
            content=data['message']['content'],
            model=data.get('model', model),
            done=data.get('done', True),
            total_duration=data.get('total_duration'),
            load_duration=data.get('load_duration'),
            prompt_eval_count=data.get('prompt_eval_count'),
            eval_count=data.get('eval_count')
        )
    
    def _stream_chat(self, payload: Dict[str, Any]) -> Generator[str, None, None]:
        """Stream chat responses from Ollama."""
        response = self._make_request('chat', payload)
        
        for line in response.iter_lines():
            if line:
                try:
                    data = json.loads(line)
                    if 'message' in data and 'content' in data['message']:
                        yield data['message']['content']
                except json.JSONDecodeError:
                    continue
    
    def generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        system: Optional[str] = None,
        temperature: Optional[float] = None,
        stream: bool = False
    ) -> OllamaResponse:
        """
        Generate text from a single prompt (non-chat mode).
        """
        model = self.resolve_model(model)
        
        payload = {
            'model': model,
            'prompt': prompt,
            'stream': stream,
        }
        
        if system:
            payload['system'] = system
        if temperature is not None:
            payload['options'] = {'temperature': temperature}
        
        if stream:
            return self._stream_generate(payload)
        
        response = self._make_request('generate', payload)
        data = response.json()
        
        return OllamaResponse(
            content=data['response'],
            model=data.get('model', model),
            done=data.get('done', True),
            total_duration=data.get('total_duration'),
            prompt_eval_count=data.get('prompt_eval_count'),
            eval_count=data.get('eval_count')
        )
    
    def _stream_generate(self, payload: Dict[str, Any]) -> Generator[str, None, None]:
        """Stream generation responses from Ollama."""
        response = self._make_request('generate', payload)
        
        for line in response.iter_lines():
            if line:
                try:
                    data = json.loads(line)
                    if 'response' in data:
                        yield data['response']
                except json.JSONDecodeError:
                    continue
    
    # ── Embedding Methods ──────────────────────────────────────────────────────
    
    def embed(
        self,
        texts: List[str],
        model: Optional[str] = None
    ) -> List[OllamaEmbedding]:
        """
        Generate embeddings for a list of texts using Ollama.
        
        Args:
            texts: List of texts to embed
            model: Embedding model name (defaults to nomic-embed-text)
        
        Returns:
            List of OllamaEmbedding objects
        """
        if not texts:
            return []

        embed_model = model or settings.OLLAMA_EMBEDDING_MODEL

        # Attempt single batch request first
        try:
            payload = {
                'model': embed_model,
                'input': texts,
            }
            response = self._make_request('embed', payload)
            data = response.json()
            if 'embeddings' in data and len(data['embeddings']) == len(texts):
                return [
                    OllamaEmbedding(
                        embedding=emb,
                        model=data.get('model', embed_model)
                    )
                    for emb in data['embeddings']
                ]
        except Exception as e:
            logger.debug(f"Batch embedding failed, falling back to serial: {e}")

        # Serial fallback
        results = []
        for text in texts:
            payload = {
                'model': embed_model,
                'input': text,
            }
            response = self._make_request('embed', payload)
            data = response.json()
            results.append(OllamaEmbedding(
                embedding=data['embeddings'][0],
                model=data.get('model', embed_model)
            ))
        return results
    
    def embed_single(self, text: str, model: Optional[str] = None) -> List[float]:
        """Generate embedding for a single text."""
        results = self.embed([text], model=model)
        return results[0].embedding if results else []
    
    # ── Model Management ───────────────────────────────────────────────────────
    
    def list_models(self) -> List[Dict[str, Any]]:
        """List available models on the Ollama server."""
        try:
            response = self.session.get(
                f"{self.base_url}/api/tags",
                timeout=self.timeout
            )
            response.raise_for_status()
            return response.json().get('models', [])
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to list models: {e}")
            return []
    
    def running_models(self) -> List[Dict[str, Any]]:
        """Models Ollama currently holds in memory (GET /api/ps)."""
        response = self.session.get(f"{self.base_url}/api/ps", timeout=self.timeout)
        response.raise_for_status()
        return response.json().get('models', [])

    def unload_model(self, model_name: str) -> None:
        """Free a model's memory now (keep_alive=0). Ollama itself keeps
        running; the model loads again on the next request."""
        response = self.session.post(f"{self.base_url}/api/generate",
                                     json={'model': model_name, 'keep_alive': 0},
                                     timeout=self.timeout)
        response.raise_for_status()

    def pull_model(self, model_name: str) -> bool:
        """Pull a model from Ollama registry."""
        try:
            response = self.session.post(
                f"{self.base_url}/api/pull",
                json={'name': model_name, 'stream': False},
                timeout=300  # Longer timeout for model download
            )
            response.raise_for_status()
            return True
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to pull model {model_name}: {e}")
            return False
    
    def check_model_available(self, model_name: Optional[str] = None) -> bool:
        """Check if a model is available locally."""
        model_name = model_name or self.default_model
        models = self.list_models()
        return any(m.get('name') == model_name for m in models)
    
    # ── Health Check ───────────────────────────────────────────────────────────
    
    def health_check(self) -> Dict[str, Any]:
        """Check Ollama server health and return status."""
        try:
            response = self.session.get(
                f"{self.base_url}/api/tags",
                timeout=5
            )
            if response.status_code == 200:
                models = response.json().get('models', [])
                return {
                    'status': 'healthy',
                    'available': True,
                    'models': [m.get('name') for m in models],
                    'model_count': len(models)
                }
        except requests.exceptions.RequestException:
            pass
        
        return {
            'status': 'unavailable',
            'available': False,
            'models': [],
            'model_count': 0
        }


class OllamaConnectionError(Exception):
    """Raised when cannot connect to Ollama server."""
    pass


class OllamaTimeoutError(Exception):
    """Raised when Ollama request times out."""
    pass


class OllamaAPIError(Exception):
    """Raised when Ollama API returns an error."""
    pass


# Singleton instance
_ollama_client: Optional[OllamaClient] = None


def get_ollama_client() -> OllamaClient:
    """Get or create the singleton Ollama client instance."""
    global _ollama_client
    if _ollama_client is None:
        _ollama_client = OllamaClient()
    return _ollama_client