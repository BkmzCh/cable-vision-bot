import sys
from typing import Optional
from google import genai
from config import GEMINI_API_KEY, PROMPT_FILE_PATH, logger

gemini_client: Optional[genai.Client] = None
GLOBAL_SYSTEM_PROMPT: str = ""

def load_system_prompt(file_path: str = PROMPT_FILE_PATH) -> str:
    """Загружает системную инструкцию (system_prompt.txt) для Gemini."""
    global GLOBAL_SYSTEM_PROMPT
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read().strip()
            GLOBAL_SYSTEM_PROMPT = content
            logger.info(f"✅ Системная инструкция успешно загружена из: {file_path}")
            return content
    except FileNotFoundError:
        logger.error(f"❌ Файл промпта не найден: {file_path}")
        GLOBAL_SYSTEM_PROMPT = "Анализ невозможен. Системная инструкция отсутствует."
        return GLOBAL_SYSTEM_PROMPT
    except Exception as e:
        logger.error(f"❌ Ошибка при чтении файла промпта: {e}")
        GLOBAL_SYSTEM_PROMPT = "Анализ невозможен. Ошибка чтения файла."
        return GLOBAL_SYSTEM_PROMPT

def init_gemini_client():
    """Инициализирует глобальный клиент Gemini API."""
    global gemini_client
    if GEMINI_API_KEY:
        try:
            gemini_client = genai.Client(api_key=GEMINI_API_KEY)
            logger.info("✅ Gemini Client инициализирован.")
        except Exception as e:
            logger.error(f"❌ Ошибка инициализации Gemini Client: {e}")
            sys.exit(1)
    else:
        logger.error("❌ GEMINI_API_KEY не найден в .env")
        sys.exit(1)
