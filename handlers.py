import asyncio
import io
from datetime import datetime
from google.genai.errors import APIError
import pandas as pd
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.constants import ParseMode, ChatType
from telegram.ext import ContextTypes

import gemini_client
from config import (
    logger, CALLBACK_SEWN_YES, CALLBACK_SEWN_NO, CALLBACK_LOCATION_1V,
    CALLBACK_LOCATION_2V, CALLBACK_LOCATION_3V, CALLBACK_LOCATION_ANALYZE_TAGS,
    ZONE_1, ZONE_2, ZONE_3,
    LOCATION_MAPPING, CALLBACK_DOWNLOAD_XLSX, CALLBACK_DOWNLOAD_PDF, CALLBACK_DOWNLOAD_DOCX, CALLBACK_CLEAR_BATCH,
    MEDIA_WRITE_TIMEOUT, GEMINI_MODEL, PROMPT_FILE_PATH
)
from database import db_get_files, db_save_file, db_delete_files
from image_utils import get_image_from_file_id
from report_utils import generate_full_pdf_report, convert_markdown_table_to_xlsx, parse_markdown_table, get_dominant_manufacturer, generate_full_docx_report

def get_main_reply_keyboard() -> ReplyKeyboardMarkup:
    keyboard = [
        [KeyboardButton("Спектр. Анализ /start"), KeyboardButton("Отмена /cancel")],
        [KeyboardButton("Статус /status"), KeyboardButton("Промпт /prompt")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

async def ask_location_question(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.callback_query.message if update.callback_query else update.effective_message
    keyboard = [
        [
            InlineKeyboardButton(ZONE_1, callback_data=CALLBACK_LOCATION_1V),
            InlineKeyboardButton(ZONE_2, callback_data=CALLBACK_LOCATION_2V),
            InlineKeyboardButton(ZONE_3, callback_data=CALLBACK_LOCATION_3V),
        ],
        [InlineKeyboardButton("Определить по биркам (комментариям)", callback_data=CALLBACK_LOCATION_ANALYZE_TAGS)]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    text = "❓ Отлично. Теперь укажите, пожалуйста, **Место Хранения Кабеля** для данной партии:"
    
    if update.callback_query:
        await update.callback_query.edit_message_text(text=text, reply_markup=reply_markup, parse_mode=ParseMode.MARKDOWN)
    else:
        await message.reply_text(text, reply_markup=reply_markup, message_thread_id=message.message_thread_id, parse_mode=ParseMode.MARKDOWN)

async def handle_location_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    message = query.message
    context_key = f"{message.chat_id}_{message.message_thread_id}"

    location_value = LOCATION_MAPPING.get(query.data)
    if location_value is None:
        await message.reply_text("❌ Ошибка: Неизвестный выбор места хранения.", message_thread_id=message.message_thread_id)
        return

    data = context.chat_data.get(context_key, {})
    data['location_choice'] = location_value
    context.chat_data[context_key] = data

    display_text = 'По комментариям (По биркам)' if location_value == 'ANALYZE_TAGS' else location_value
    await message.edit_text(f"✅ **Выбор сделан!**\nМесто хранения: **{display_text}**\n\n⏳ **Запуск анализа. Ожидайте...**", parse_mode=ParseMode.MARKDOWN)
    await run_analysis(update, context)

async def send_batch_summary(context: ContextTypes.DEFAULT_TYPE) -> None:
    job_data = context.job.data
    chat_id, topic_id = job_data['chat_id'], job_data['topic_id']
    stored_files = await asyncio.to_thread(db_get_files, chat_id, topic_id)
    
    if len(stored_files) > 0:
        status_text = f"📥 **Прием партии завершен.**\nВсего файлов в очереди: **{len(stored_files)}**\nНажмите **Спектр. Анализ /start** для запуска анализа."
        await context.bot.send_message(chat_id=chat_id, message_thread_id=topic_id, text=status_text, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Спектр. Анализ /start", callback_data="/start")]]), parse_mode=ParseMode.MARKDOWN)
        await context.bot.send_message(chat_id=chat_id, message_thread_id=topic_id, text="🤖 **Основные команды доступны на клавиатуре внизу.**", reply_markup=get_main_reply_keyboard(), parse_mode=ParseMode.MARKDOWN)

async def start_analyze(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.callback_query.message if update.callback_query else update.effective_message
    if update.callback_query: await update.callback_query.answer()

    stored_files = await asyncio.to_thread(db_get_files, message.chat_id, message.message_thread_id)
    if not stored_files:
        await message.reply_text("ℹ️ В этом топике нет накопленных файлов. Пришлите бирки и УПД.", message_thread_id=message.message_thread_id, reply_markup=get_main_reply_keyboard())
        return

    keyboard = [
        [InlineKeyboardButton("Да (Все Зашитые)", callback_data=CALLBACK_SEWN_YES)],
        [InlineKeyboardButton("Нет (Определить по биркам)", callback_data=CALLBACK_SEWN_NO)]
    ]
    await message.reply_text("❓ **Все барабаны в этой партии зашитые?**\nВаш ответ повлияет на столбец 'Заш/Откр'.", message_thread_id=message.message_thread_id, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)

async def handle_sewn_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    message = query.message
    context_key = f"{message.chat_id}_{message.message_thread_id}"

    context.chat_data.setdefault(context_key, {})
    is_sewn_override = query.data == CALLBACK_SEWN_YES
    context.chat_data[context_key]['is_sewn_override'] = is_sewn_override

    await query.edit_message_text(f"✅ Принято. Статус 'Зашитые': **{'ВСЕ Зашитые' if is_sewn_override else 'Определить по биркам'}**.", parse_mode=ParseMode.MARKDOWN)
    await ask_location_question(update, context)

async def run_analysis(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.callback_query.message
    context_key = f"{message.chat_id}_{message.message_thread_id}"
    data = context.chat_data.get(context_key, {})
    is_sewn_override = data.get('is_sewn_override', False)
    location_choice = data.get('location_choice')

    gemini_client.load_system_prompt(PROMPT_FILE_PATH)
    if not gemini_client.gemini_client:
        await message.reply_text("❌ Клиент Gemini не инициализирован.", message_thread_id=message.message_thread_id)
        return

    stored_files = await asyncio.to_thread(db_get_files, message.chat_id, message.message_thread_id)
    download_coroutines = []
    prepared_text_parts = []

    for sf in stored_files:
        download_coroutines.append(get_image_from_file_id(context.bot, sf.file_id, sf.mime_type))
        text_content = f"\nУНИКАЛЬНЫЙ АНКОР ЗАПИСИ: ROW_ANCHOR_MSG_{sf.message_id}\n"
        if sf.telegram_link: text_content += f"|TELEGRAM_LINK_FOR_BIRKA|: {sf.telegram_link}\n"
        if sf.caption: text_content += f"ТЕКСТОВЫЙ КОММЕНТАРИЙ БИРКИ:\n{sf.caption}\n"
        prepared_text_parts.append(text_content)

    image_parts_results = await asyncio.gather(*download_coroutines)
    valid_parts = []
    for img, txt in zip(image_parts_results, prepared_text_parts):
        if img: valid_parts.append(img)
        if txt: valid_parts.append(txt)

    if not valid_parts:
        await message.reply_text("❌ Не удалось загрузить ни один файл.", message_thread_id=message.message_thread_id)
        return

    final_system_prompt = gemini_client.GLOBAL_SYSTEM_PROMPT
    if is_sewn_override:
        final_system_prompt += "\n\nКРИТИЧЕСКАЯ ИНСТРУКЦИЯ: Установите для всех строк в столбце 'Заш/Откр' значение 'Заш'."
    if location_choice:
        if location_choice == 'ANALYZE_TAGS':
            final_system_prompt += "\n\nИНСТРУКЦИЯ: Извлеките 'Место хранения' из текстовых комментариев к биркам."
        else:
            final_system_prompt += f"\n\n***КРИТИЧЕСКОЕ ПРАВИЛО***\nДля КАЖДОЙ строки в колонке 'Место хранения' жестко пропишите: **{location_choice}**."

    final_output_content = ""
    for attempt in range(3):
        try:
            response = await asyncio.to_thread(gemini_client.gemini_client.models.generate_content, model=GEMINI_MODEL, contents=[final_system_prompt] + valid_parts)
            final_output_content = response.text
            break
        except APIError as e:
            if attempt < 2 and '503' in str(e):
                await asyncio.sleep(5 * (attempt + 1))
                continue
            final_output_content = f"❌ Ошибка API Gemini: {e}"
            break

    context.chat_data[context_key]['gemini_output'] = final_output_content

    sewn_display = "Зашит" if is_sewn_override else "Определено автоматически"
    loc_display = "Определено по комментариям" if location_choice == 'ANALYZE_TAGS' else (location_choice or "Н/Д")

    status_text = f"✅ **Анализ завершен!**\n\n**Выбранные параметры:**\n➡️ Заш/Откр: **{sewn_display}**\n➡️ Место хранения: **{loc_display}**"
    keyboard = [
        [
        InlineKeyboardButton("📊 XLSX", callback_data=CALLBACK_DOWNLOAD_XLSX), 
        InlineKeyboardButton("📄 PDF", callback_data=CALLBACK_DOWNLOAD_PDF),
        InlineKeyboardButton("📝 DOCX", callback_data=CALLBACK_DOWNLOAD_DOCX)
        ],
        [InlineKeyboardButton("🗑️ Очистить партию", callback_data=CALLBACK_CLEAR_BATCH)]
    ]
        
    await message.edit_text(status_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)

async def handle_download_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer("Подготовка файла... ⏳")
    message = query.message
    context_key = f"{message.chat_id}_{message.message_thread_id}"
    data = context.chat_data.get(context_key)

    if not data or not data.get('gemini_output'):
        await message.reply_text("❌ Ошибка: Результаты не найдены.", message_thread_id=message.message_thread_id)
        return

    gemini_output = data['gemini_output']
    
    # Определяем выбранный тип файла
    is_pdf = query.data == CALLBACK_DOWNLOAD_PDF
    is_docx = query.data == CALLBACK_DOWNLOAD_DOCX

    if is_pdf:
        stored_files = await asyncio.to_thread(db_get_files, message.chat_id, message.message_thread_id)
        file_buffer = await generate_full_pdf_report(context.bot, stored_files, gemini_output)
        file_extension = ".pdf"
    elif is_docx:
        # Логика для генерации редактируемого Word файла
        stored_files = await asyncio.to_thread(db_get_files, message.chat_id, message.message_thread_id)
        file_buffer = await generate_full_docx_report(context.bot, stored_files, gemini_output)
        file_extension = ".docx"
    else:
        file_buffer = await asyncio.to_thread(convert_markdown_table_to_xlsx, gemini_output)
        file_extension = ".xlsx"

    if not file_buffer:
        await message.reply_text("❌ Не удалось сформировать файл отчета.", message_thread_id=message.message_thread_id)
        return

    df = await asyncio.to_thread(parse_markdown_table, gemini_output)
    manufacturer = await asyncio.to_thread(get_dominant_manufacturer, df if df is not None else pd.DataFrame())
    file_name = f"ОТЧЕТ_{manufacturer}_{datetime.now().strftime('%Y%m%d_%H%M%S')}{file_extension}"

    await context.bot.send_document(
        chat_id=message.chat_id, 
        document=file_buffer, 
        filename=file_name, 
        caption=f"✅ Отчет успешно сгенерирован.", 
        message_thread_id=message.message_thread_id, 
        write_timeout=MEDIA_WRITE_TIMEOUT
    )
    
async def handle_clear_batch_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer("Очистка...")
    message = query.message

    for job in context.job_queue.get_jobs_by_name(f"batch_summary_{message.chat_id}_{message.message_thread_id}"):
        job.schedule_removal()

    context.chat_data.pop(f"{message.chat_id}_{message.message_thread_id}", None)
    deleted_count = await asyncio.to_thread(db_delete_files, message.chat_id, message.message_thread_id)
    await query.edit_message_text(f"🗑️ Партия очищена. Удалено **{deleted_count}** записей из базы.", parse_mode="Markdown")

async def message_handler_photo_or_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    file_id, mime_type = None, None

    if message.photo:
        file_id = max(message.photo, key=lambda p: p.file_size).file_id
        mime_type = 'image/jpeg'
    elif message.document and message.document.mime_type in ["image/jpeg", "image/png", "image/webp", "application/pdf"]:
        file_id = message.document.file_id
        mime_type = message.document.mime_type

    if not file_id: return

    chat_id_str = str(message.chat_id)
    chat_id_cleaned = chat_id_str[4:] if chat_id_str.startswith('-100') else (chat_id_str[1:] if chat_id_str.startswith('-') else chat_id_str)
    
    telegram_link = f"https://t.me/c/{chat_id_cleaned}/{message.message_thread_id}/{message.message_id}" if message.chat.type == ChatType.SUPERGROUP and message.message_thread_id else f"https://t.me/c/{chat_id_cleaned}/{message.message_id}"

    try:
        await asyncio.to_thread(db_save_file, message.chat_id, message.message_thread_id, message.message_id, file_id, mime_type, message.caption, telegram_link)
        job_name = f"batch_summary_{message.chat_id}_{message.message_thread_id}"
        for job in context.job_queue.get_jobs_by_name(job_name): job.schedule_removal()
        context.job_queue.run_once(send_batch_summary, when=5, name=job_name, data={'chat_id': message.chat_id, 'topic_id': message.message_thread_id})
    except Exception as e: logger.error(f"Ошибка сохранения: {e}")

async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    stored_files = await asyncio.to_thread(db_get_files, message.chat_id, message.message_thread_id)
    if not stored_files:
        await message.reply_text("ℹ️ Очередь пуста.", message_thread_id=message.message_thread_id)
    else:
        await message.reply_text(f"📊 Файлов в текущей очереди: **{len(stored_files)}**.\nИспользуйте /start для запуска анализа.", parse_mode="Markdown", message_thread_id=message.message_thread_id)

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    for job in context.job_queue.get_jobs_by_name(f"batch_summary_{message.chat_id}_{message.message_thread_id}"): job.schedule_removal()
    context.chat_data.pop(f"{message.chat_id}_{message.message_thread_id}", None)
    deleted_count = await asyncio.to_thread(db_delete_files, message.chat_id, message.message_thread_id)
    await message.reply_text(f"Процесс отменен. Удалено **{deleted_count}** записей из базы.", parse_mode="Markdown", message_thread_id=message.message_thread_id, reply_markup=get_main_reply_keyboard())

async def get_prompt_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if gemini_client.GLOBAL_SYSTEM_PROMPT:
        await context.bot.send_document(chat_id=message.chat_id, document=io.BytesIO(gemini_client.GLOBAL_SYSTEM_PROMPT.encode('utf-8')), filename="system_prompt_current.txt", caption="🤖 **Текущий системный промпт.**", message_thread_id=message.message_thread_id)
    else:
        await message.reply_text("❌ Инструкция пуста.", message_thread_id=message.message_thread_id)

async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error("Ошибка в обработчике:", exc_info=context.error)
    if update and update.effective_message:
        await context.bot.send_message(chat_id=update.effective_message.chat_id, message_thread_id=update.effective_message.message_thread_id, text=f"❌ Ошибка: `{context.error}`.", parse_mode=ParseMode.MARKDOWN)
