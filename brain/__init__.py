# brain/__init__.py
from brain.memory import init_db, save_message, load_history, clear_history
from brain.llm import run_agent, stream_final, chat, is_brain_alive
