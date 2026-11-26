"""Long-term memory tools: what Crimson remembers between sessions (stored by crimson/memory.py)."""
from .. import memory

TOOLS = {
    "remember": ('save a fact about the user for future sessions, only when asked to remember something. '
                 'args: {"fact": "short fact in third person"}', lambda fact: memory.remember(fact)),
    "forget": ('forget remembered facts containing some words. args: {"about": "words"}',
               lambda about: memory.forget(about)),
}
