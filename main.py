from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters
from telegram import Update

import config
import database
import gemini_client
import handlers

def main() -> None:
    """Точка запуска распределенной структуры бота."""
    gemini_client.init_gemini_client()
    database.init_db()

    application = (
        Application.builder()
        .token(config.TELEGRAM_TOKEN)
        .connect_timeout(config.DEFAULT_TIMEOUT)
        .read_timeout(config.DEFAULT_TIMEOUT)
        .write_timeout(config.DEFAULT_TIMEOUT)
        .build()
    )

    photo_and_doc_filter = (
        filters.PHOTO |
        filters.Document.MimeType("image/jpeg") |
        filters.Document.MimeType("image/png") |
        filters.Document.MimeType("image/webp") |
        filters.Document.MimeType("application/pdf")
    )

    # Регистрация команд
    application.add_handler(CommandHandler("start", handlers.start_analyze))
    application.add_handler(CommandHandler("cancel", handlers.cancel))
    application.add_handler(CommandHandler("status", handlers.status))
    application.add_handler(CommandHandler("prompt", handlers.get_prompt_text))

    # Регистрация инлайн-кнопок
    application.add_handler(CallbackQueryHandler(handlers.handle_sewn_choice, pattern=f"^{config.CALLBACK_SEWN_YES}$"))
    application.add_handler(CallbackQueryHandler(handlers.handle_sewn_choice, pattern=f"^{config.CALLBACK_SEWN_NO}$"))
    
    pattern_location = f"^{config.CALLBACK_LOCATION_1V}$|^{config.CALLBACK_LOCATION_2V}$|^{config.CALLBACK_LOCATION_3V}$|^{config.CALLBACK_LOCATION_ANALYZE_TAGS}$"
    application.add_handler(CallbackQueryHandler(handlers.handle_location_choice, pattern=pattern_location))
    
    application.add_handler(CallbackQueryHandler(handlers.start_analyze, pattern='^/start$'))
    application.add_handler(CallbackQueryHandler(handlers.handle_download_callback, pattern=f"^{config.CALLBACK_DOWNLOAD_XLSX}$"))
    application.add_handler(CallbackQueryHandler(handlers.handle_download_callback, pattern=f"^{config.CALLBACK_DOWNLOAD_PDF}$"))
    application.add_handler(CallbackQueryHandler(handlers.handle_download_callback, pattern=f"^{config.CALLBACK_DOWNLOAD_DOCX}$"))
    application.add_handler(CallbackQueryHandler(handlers.handle_clear_batch_callback, pattern=f"^{config.CALLBACK_CLEAR_BATCH}$"))

    # Регистрация медиа-потока
    application.add_handler(MessageHandler(photo_and_doc_filter, handlers.message_handler_photo_or_document))
    application.add_error_handler(handlers.error_handler)

    config.logger.info("🤖 Модульный бот успешно запущен и слушает Telegram...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
