"""Compatibility import; channel-independent conversational policy lives in one module."""
from .conversation_core import *  # noqa: F403
from .conversation_core import _known_intent, _model_intent, _one
