import io
import asyncio
from typing import Optional
from PIL import Image, ImageDraw, ImageFont, ImageOps
from google import genai
from telegram import Bot
from config import PDF_FONT_PATH_REG, MEDIA_WRITE_TIMEOUT, logger
from database import StoredFile

async def download_raw_file(bot: Bot, file_id: str) -> Optional[io.BytesIO]:
    """Асинхронно скачивает файл из Telegram в память."""
    try:
        file_tg = await bot.get_file(file_id)
        file_data = io.BytesIO()
        await file_tg.download_to_memory(file_data, read_timeout=MEDIA_WRITE_TIMEOUT)
        file_data.seek(0)
        return file_data
    except Exception as e:
        logger.error(f"❌ Ошибка при скачивании файла {file_id}: {e}")
        return None

async def get_image_from_file_id(bot: Bot, file_id: str, mime_type: str) -> Optional[genai.types.Part]:
    """Скачивает файл и форматирует его в Part для отправки в Gemini API."""
    try:
        buffer = await download_raw_file(bot, file_id)
        if not buffer:
            return None
        return genai.types.Part.from_bytes(data=buffer.getvalue(), mime_type=mime_type)
    except Exception as e:
        logger.error(f"❌ Ошибка подготовки Part для Gemini: {e}")
        return None

def apply_watermark(image_buffer: io.BytesIO, watermark_text: str) -> io.BytesIO:
    """Накладывает полупрозрачный красный водяной знак по центру изображения."""
    try:
        img = Image.open(image_buffer)
        img = ImageOps.exif_transpose(img)
        draw = ImageDraw.Draw(img, 'RGBA')
        width, height = img.size

        try:
            font_size = int(height / 30)
            font = ImageFont.truetype(PDF_FONT_PATH_REG, font_size)
        except IOError:
            font = ImageFont.load_default()

        text_w, text_h = draw.textbbox((0, 0), watermark_text, font=font)[2:]
        x = (width - text_w) / 2
        y = (height - text_h) / 2
        
        draw.text((x, y), watermark_text, font=font, fill=(255, 0, 0, 80))
        output_buffer = io.BytesIO()
        img.save(output_buffer, format='JPEG', quality=95)
        output_buffer.seek(0)
        return output_buffer
    except Exception as e:
        logger.error(f"❌ Ошибка наложения водяного знака: {e}")
        image_buffer.seek(0)
        return image_buffer

def rotate_and_reformat_doc_image(buffer: io.BytesIO) -> io.BytesIO:
    """Выравнивает ориентацию документа по EXIF."""
    try:
        img = Image.open(buffer)
        img = ImageOps.exif_transpose(img)
        output_buffer = io.BytesIO()
        img.save(output_buffer, format='JPEG')
        output_buffer.seek(0)
        return output_buffer
    except Exception as e:
        logger.error(f"❌ Ошибка трансформации документа: {e}")
        buffer.seek(0)
        return buffer

async def process_tag_image(bot: Bot, file: StoredFile) -> Optional[io.BytesIO]:
    buffer = await download_raw_file(bot, file.file_id)
    if not buffer:
        return None
    return await asyncio.to_thread(apply_watermark, buffer, file.caption or "НЕТ КОММЕНТАРИЯ")

async def process_doc_image(bot: Bot, file: StoredFile) -> Optional[io.BytesIO]:
    buffer = await download_raw_file(bot, file.file_id)
    if not buffer:
        return None
    return await asyncio.to_thread(rotate_and_reformat_doc_image, buffer)
