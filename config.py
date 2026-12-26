import os
import logging
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# Настройки логирования
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", 
    level=logging.INFO
)
logger = logging.getLogger(__name__)

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

# Пути к файлам
DB_PATH = os.path.join(os.getcwd(), 'data', 'bot.db')
PROMPT_FILE_PATH = os.path.join(os.getcwd(), 'system_prompt.txt')

# Константы для шрифтов
PDF_FONT_DIR = os.path.join(os.getcwd(), 'TTF')
PDF_FONT_PATH_REG = os.path.join(PDF_FONT_DIR, 'DejaVuSansCondensed.ttf')
PDF_FONT_PATH_BOLD = os.path.join(PDF_FONT_DIR, 'DejaVuSansCondensed-Bold.ttf')
PDF_FONT_PATH_ITALIC = os.path.join(PDF_FONT_DIR, 'DejaVuSansCondensed-Oblique.ttf')

DEFAULT_TIMEOUT = 30.0
MEDIA_WRITE_TIMEOUT = 60.0

# Константы для Callback-данных
CALLBACK_SEWN_YES = "sewn_yes"
CALLBACK_SEWN_NO = "sewn_no"

_zones = [z.strip() for z in os.getenv("STORAGE_ZONES", "Zone-A,Zone-B,Zone-C").split(",") if z.strip()]
while len(_zones) < 3:
    _zones.append(f"Zone-{len(_zones) + 1}")
ZONE_1, ZONE_2, ZONE_3 = _zones[0], _zones[1], _zones[2]

CALLBACK_LOCATION_1V = 'LOC_1V'
CALLBACK_LOCATION_2V = 'LOC_2V'
CALLBACK_LOCATION_3V = 'LOC_3V'
CALLBACK_LOCATION_ANALYZE_TAGS = 'LOC_ANALYZE'

LOCATION_MAPPING = {
    CALLBACK_LOCATION_1V: ZONE_1,
    CALLBACK_LOCATION_2V: ZONE_2,
    CALLBACK_LOCATION_3V: ZONE_3,
    CALLBACK_LOCATION_ANALYZE_TAGS: 'ANALYZE_TAGS'
}

CALLBACK_DOWNLOAD_XLSX = "download_xlsx"
CALLBACK_DOWNLOAD_PDF = "download_pdf"
CALLBACK_DOWNLOAD_DOCX = "download_docx"
CALLBACK_CLEAR_BATCH = "clear_batch"

