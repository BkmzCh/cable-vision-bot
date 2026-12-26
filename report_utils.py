import os
import io
import re
import asyncio
import pandas as pd
from datetime import datetime
from typing import List, Optional, IO
from fpdf import FPDF
from PIL import Image

from docx import Document
from docx.shared import Cm, Pt, Inches
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH

from config import PDF_FONT_PATH_REG, PDF_FONT_PATH_BOLD, PDF_FONT_PATH_ITALIC, logger
from database import StoredFile
from image_utils import process_tag_image, process_doc_image

def sort_and_fill_drum_gaps(df: pd.DataFrame) -> pd.DataFrame:
    """
    Автоматически сортирует строки отчета по номеру тары (например: г0001, г0002)
    и добавляет строки-заглушки, если в последовательности пропущен шаг +1.
    """
    if 'Складской номер тары' not in df.columns:
        return df

    # Регулярное выражение: 1 буква (рус/лат) + любые цифры
    pattern = re.compile(r'^([a-zA-Zа-яА-Я])(\d+)$')

    drum_rows = []
    other_rows = []

    # Разделяем строки на те, которые содержат валидный номер барабана, и остальные (УПД, ошибки)
    for _, row in df.iterrows():
        val = str(row['Складской номер тары']).strip()
        match = pattern.match(val)
        if match:
            drum_rows.append({
                'prefix_lower': match.group(1).lower(),
                'orig_prefix': match.group(1),
                'num': int(match.group(2)),
                'digits_len': len(match.group(2)),
                'row_data': row.to_dict()
            })
        else:
            other_rows.append(row.to_dict())

    if not drum_rows:
        return df

    # 1. Сортируем барабаны сначала по букве-префиксу, затем по числовому значению
    drum_rows.sort(key=lambda x: (x['prefix_lower'], x['num']))

    final_rows = []

    # 2. Ищем пропуски в числовом ряду
    for i in range(len(drum_rows)):
        final_rows.append(drum_rows[i]['row_data'])

        # Если есть следующий элемент и у него такой же префикс (буква)
        if i < len(drum_rows) - 1:
            curr_item = drum_rows[i]
            next_item = drum_rows[i + 1]

            if curr_item['prefix_lower'] == next_item['prefix_lower']:
                # Если шаг между номерами больше 1 — обнаружена пропажа!
                if next_item['num'] > curr_item['num'] + 1:
                    for missing_num in range(curr_item['num'] + 1, next_item['num']):
                        # Восстанавливаем исходный формат с ведущими нулями (г0002)
                        fmt_str = f"{{:0{curr_item['digits_len']}d}}"
                        missing_drum_id = f"{curr_item['orig_prefix']}{fmt_str.format(missing_num)}"

                        # Создаем пустую строку-карточку для пропущенного барабана
                        new_row = {col: "" for col in df.columns}
                        new_row['Складской номер тары'] = missing_drum_id
                        new_row['Аналитика'] = "⚠️ Вероятно пропустили один барабан"
                        
                        # Проставляем прочерки в критичные поля, чтобы отчет выглядел аккуратно
                        for col in ['Марка кабеля', 'Место хранения', 'Завод изготовитель', 'Тип тары', 'Заш/Откр', 'Метраж/Длина']:
                            if col in new_row:
                                new_row[col] = "—"

                        final_rows.append(new_row)

    # 3. Присоединяем в конец отчета все остальные строки (например, избыточные позиции из УПД)
    final_rows.extend(other_rows)

    # Пересобираем итоговый DataFrame
    new_df = pd.DataFrame(final_rows)

    # 4. Пересчитываем сквозную нумерацию строк (колонка №)
    if '№' in new_df.columns:
        new_df['№'] = range(1, len(new_df) + 1)

    return new_df

def parse_markdown_table(markdown_text: str) -> Optional[pd.DataFrame]:
    """Конвертирует сырой Markdown-текст таблицы от Gemini в Pandas DataFrame."""
    try:
        lines = [line.strip() for line in markdown_text.strip().split('\n') if line.strip()]
        table_data = []
        is_table_section = False
        separator_line = None

        for line in lines:
            if line.startswith('|') and '---' in line:
                separator_line = line
                is_table_section = True
                continue
            if not is_table_section:
                if line.startswith('|') and not table_data:
                    table_data.append(line)
            elif is_table_section and separator_line:
                if line.startswith('|'):
                    table_data.append(line)
                else:
                    break

        if len(table_data) < 2:
            return None

        data_for_df = []
        for line in table_data:
            raw_row = line.split('|')
            row = [cell.strip() for cell in raw_row[1:-1]]
            if row:
                data_for_df.append(row)

        if len(data_for_df) < 2:
            return None

        headers = data_for_df[0]
        data = data_for_df[1:]
        expected_len = len(headers)
        data_normalized = []

        for row in data:
            row_len = len(row)
            if row_len == expected_len:
                data_normalized.append(row)
            elif row_len > expected_len:
                data_normalized.append(row[:expected_len])
            else:
                data_normalized.append(row + [''] * (expected_len - row_len))

        if not data_normalized:
            return None

        df = pd.DataFrame(data_normalized, columns=headers)
        for col in df.columns:
            if df[col].dtype == object:
                df[col] = df[col].astype(str).str.replace('\n', ' ', regex=False).str.strip()
        
        # ==============================================================================
        # АВТО-СОРТИРОВКА И ПРОВЕРКА ПРОПУЩЕННЫХ БАРАБАНОВ (ЗАЩИТА ОТ ДУРАКА)
        # ==============================================================================
        df = sort_and_fill_drum_gaps(df)
        # ==============================================================================

        return df
    except Exception as e:
        logger.error(f"❌ Ошибка парсинга Markdown-таблицы: {e}")
        return None

def get_dominant_manufacturer(df: pd.DataFrame) -> str:
    if 'Завод изготовитель' in df.columns:
        manufacturers = df['Завод изготовитель'].dropna().str.strip().str.upper()
        if not manufacturers.empty:
            mode = manufacturers.mode()
            if not mode.empty:
                safe_name = mode.iloc[0].replace('-', '_').replace(' ', '_')
                return re.sub(r'[^\w_]', '', safe_name) or "ЗАВОД"
    return "ОТЧЕТ_КАБЕЛЯ"

def convert_markdown_table_to_xlsx(markdown_text: str) -> Optional[IO]:
    df = parse_markdown_table(markdown_text)
    if df is None:
        return None
    try:
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='Анализ Кабеля')
        output.seek(0)
        return output
    except Exception as e:
        logger.error(f"❌ Ошибка генерации XLSX: {e}")
        return None

class PDF(FPDF):
    pass

def _add_table_to_pdf(pdf: FPDF, markdown_text: str):
    try:
        csv_data = io.StringIO(markdown_text.strip())
        df = pd.read_csv(csv_data, sep='|', skiprows=[1], skipinitialspace=True)
        df = df.iloc[:, 1:-1].rename(columns=lambda x: x.strip())
        for col in df.columns:
            if df[col].dtype == 'object':
                df[col] = df[col].str.replace('\n', ' ').str.strip()
    except Exception as e:
        logger.error(f"❌ Ошибка fpdf таблицы: {e}")
        return

    table_width = pdf.w - 2 * pdf.l_margin
    col_weights = [8, 25, 10, 10, 10, 15, 8, 8, 8, 10, 8, 8]
    col_widths = [(w / sum(col_weights)) * table_width for w in col_weights]
    alignments = ("CENTER", "LEFT", "CENTER", "CENTER", "CENTER", "LEFT", "CENTER", "CENTER", "CENTER", "RIGHT", "LEFT", "LEFT")

    with pdf.table(col_widths=col_widths, line_height=5, text_align=alignments) as table:
        row = table.row()
        pdf.set_font('DejaVu', 'B', 7)
        for col_name in df.columns:
            header_text = col_name.replace(' ', '\n').replace('номер/парти', 'Зав.№/\nПартия').replace('Складской\nномер', 'Склад.\n№').replace('изготовителе', 'Завод\nизгот.').replace('Метраж/\nДлина', 'Метраж/\nДлина')
            row.cell(header_text, align="C")

        pdf.set_font('DejaVu', '', 7)
        for _, row_data in df.iterrows():
            row = table.row()
            for i, cell_data in enumerate(row_data):
                row.cell(str(cell_data).strip(), align="RIGHT" if i == 9 else alignments[i])
    pdf.ln(5)

async def generate_full_pdf_report(bot, stored_files: List[StoredFile], markdown_text: str) -> Optional[IO]:
    pdf = PDF(orientation='L', unit='mm', format='A4')
    margin = 10
    usable_w_L = pdf.w - 2 * margin
    usable_h_L = pdf.h - 2 * margin

    if os.path.exists(PDF_FONT_PATH_REG): pdf.add_font('DejaVu', '', PDF_FONT_PATH_REG)
    if os.path.exists(PDF_FONT_PATH_BOLD): pdf.add_font('DejaVu', 'B', PDF_FONT_PATH_BOLD)
    if os.path.exists(PDF_FONT_PATH_ITALIC): pdf.add_font('DejaVu', 'I', PDF_FONT_PATH_ITALIC)
    pdf.set_font('DejaVu', '', 8)

    # Страница 1. Таблица
    pdf.add_page(orientation='L')
    pdf.set_font(style='B', size=16)
    pdf.cell(0, 10, 'О Т Ч Е Т', 0, new_x='LMARGIN', new_y='NEXT', align='C')
    pdf.set_font(style='', size=10)
    pdf.cell(0, 5, f'Дата составления: {datetime.now().strftime("%d.%m.%Y %H:%M:%S")}', 0, new_x='LMARGIN', new_y='NEXT', align='R')
    pdf.ln(5)
    _add_table_to_pdf(pdf, markdown_text)

    # Приложение 1. Бирки
    tag_files = [f for f in stored_files if f.file_type == 'Бирка с комментарием']
    tag_tasks = [process_tag_image(bot, f) for f in tag_files]
    watermarked_tag_buffers = [res for res in await asyncio.gather(*tag_tasks) if res is not None]

    if watermarked_tag_buffers:
        pdf.add_page(orientation='L')
        pdf.set_font(style='B', size=14)
        pdf.cell(0, 10, 'ПРИЛОЖЕНИЕ №1 (Фотографии бирок)', 0, new_x='LMARGIN', new_y='NEXT', align='C')
        pdf.ln(5)

        slot_w_mm = usable_w_L / 2
        slot_h_mm = usable_h_L - 25
        current_y_start = pdf.get_y()
        max_final_h_mm = 0

        for i, buffer in enumerate(watermarked_tag_buffers):
            if i % 2 == 0 and i > 0:
                pdf.add_page(orientation='L')
                current_y_start = pdf.get_y()
                max_final_h_mm = 0
            try:
                img = Image.open(buffer)
                ratio = min(slot_w_mm / (img.size[0] * 25.4 / 96), slot_h_mm / (img.size[1] * 25.4 / 96))
                final_w_mm = (img.size[0] * 25.4 / 96) * ratio
                final_h_mm = (img.size[1] * 25.4 / 96) * ratio
                max_final_h_mm = max(max_final_h_mm, final_h_mm)

                pdf.set_xy(margin + slot_w_mm * (i % 2) + (slot_w_mm - final_w_mm) / 2, current_y_start + (slot_h_mm - final_h_mm) / 2)
                pdf.image(buffer, w=final_w_mm, h=final_h_mm, type=img.format)
                if i % 2 != 0: pdf.set_y(current_y_start + max_final_h_mm + 5)
            except Exception as e: logger.error(f"Ошибка вставки бирки в PDF: {e}")
            finally: buffer.close()

    # Приложение 2. Документы УПД
    doc_files = [f for f in stored_files if f.file_type == 'Документ УПД']
    doc_tasks = [process_doc_image(bot, f) for f in doc_files]
    processed_doc_buffers = [res for res in await asyncio.gather(*doc_tasks) if res is not None]

    if processed_doc_buffers:
        pdf.add_page(orientation='P')
        pdf.set_font(style='B', size=14)
        pdf.cell(0, 10, 'ПРИЛОЖЕНИЕ №2 (Товарные документы УПД)', 0, new_x='LMARGIN', new_y='NEXT', align='C')
        pdf.ln(5)

        for i, buffer in enumerate(processed_doc_buffers):
            if i > 0: pdf.add_page(orientation='P')
            current_y_start = pdf.get_y()
            available_h = (pdf.h - margin) - current_y_start
            try:
                img = Image.open(buffer)
                ratio = min((pdf.w - 2 * margin) / (img.size[0] * 25.4 / 96), available_h / (img.size[1] * 25.4 / 96))
                final_w_mm = (img.size[0] * 25.4 / 96) * ratio
                final_h_mm = (img.size[1] * 25.4 / 96) * ratio
                pdf.set_xy(margin + ((pdf.w - 2 * margin) - final_w_mm) / 2, current_y_start + (available_h - final_h_mm) / 2)
                pdf.image(buffer, w=final_w_mm, h=final_h_mm, type=img.format)
            except Exception as e: logger.error(f"Ошибка вставки УПД в PDF: {e}")
            finally: buffer.close()

    return io.BytesIO(pdf.output())
async def generate_full_docx_report(bot, stored_files: List[StoredFile], markdown_text: str) -> Optional[IO]:
    """Генерирует полноценный редактируемый отчет в формате DOCX (Word/LibreOffice)."""
    try:
        doc = Document()
        
        # --- СЕКЦИЯ 1: Альбомная ориентация (Таблица и Фото бирок) ---
        section_main = doc.sections[0]
        section_main.orientation = WD_ORIENT.LANDSCAPE
        # Меняем местами ширину и высоту для формата A4 Альбомный
        section_main.page_width, section_main.page_height = Cm(29.7), Cm(21)
        # Устанавливаем аккуратные поля по 1.5 см
        section_main.top_margin = Cm(1.5)
        section_main.bottom_margin = Cm(1.5)
        section_main.left_margin = Cm(1.5)
        section_main.right_margin = Cm(1.5)

        # Заголовок отчета
        title_p = doc.add_paragraph()
        title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        title_run = title_p.add_run('О Т Ч Е Т  А Н А Л И З А  К А Б Е Л Я')
        title_run.bold = True
        title_run.font.name = 'Arial'
        title_run.font.size = Pt(16)

        # Дата составления
        date_p = doc.add_paragraph()
        date_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        date_run = date_p.add_run(f'Дата составления: {datetime.now().strftime("%d.%m.%Y %H:%M:%S")}')
        date_run.font.name = 'Arial'
        date_run.font.size = Pt(10)
        
        doc.add_paragraph() # Пустая строка

        # Парсим маркдаун таблицу
        df = parse_markdown_table(markdown_text)
        if df is not None:
            # Создаем таблицу в документе Word
            table = doc.add_table(rows=1, cols=len(df.columns))
            table.style = 'Table Grid' # Стандартная сетка с границами
            
            # Заполняем заголовки таблицы
            hdr_cells = table.rows[0].cells
            for i, col_name in enumerate(df.columns):
                hdr_cells[i].text = str(col_name)
                # Стилизуем текст заголовка
                for paragraph in hdr_cells[i].paragraphs:
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    for run in paragraph.runs:
                        run.font.bold = True
                        run.font.name = 'Arial'
                        run.font.size = Pt(8.5)
            
            # Заполняем строки данными
            for _, row_data in df.iterrows():
                row_cells = table.add_row().cells
                for i, cell_data in enumerate(row_data):
                    row_cells[i].text = str(cell_data).strip()
                    for paragraph in row_cells[i].paragraphs:
                        # Выравнивание: правый край для числовых колонок (например, длина), левый для текста
                        paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT if i == 9 else WD_ALIGN_PARAGRAPH.LEFT
                        for run in paragraph.runs:
                            run.font.name = 'Arial'
                            run.font.size = Pt(8)
        else:
            doc.add_paragraph("❌ Ошибка: Не удалось распарсить таблицу данных.")

        # --- ПРИЛОЖЕНИЕ 1: Фотографии бирок ---
        tag_files = [f for f in stored_files if f.file_type == 'Бирка с комментарием']
        tag_tasks = [process_tag_image(bot, f) for f in tag_files]
        watermarked_tag_buffers = [res for res in await asyncio.gather(*tag_tasks) if res is not None]

        if watermarked_tag_buffers:
            doc.add_page_break() # Перенос на новую страницу
            
            p1 = doc.add_paragraph()
            p1.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p1_run = p1.add_run('ПРИЛОЖЕНИЕ №1\n(Фотографии бирок с водяными знаками)')
            p1_run.bold = True
            p1_run.font.name = 'Arial'
            p1_run.font.size = Pt(14)
            doc.add_paragraph()

            # Добавляем бирки друг за другом
            for buffer in watermarked_tag_buffers:
                try:
                    # Ограничиваем ширину картинки до 4.5 дюймов (~11.4 см), чтобы красиво смотрелось
                    doc.add_picture(buffer, width=Inches(4.5))
                    p_space = doc.add_paragraph()
                    p_space.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p_space.add_run("—" * 30) # Визуальный разделитель между картинками
                except Exception as e:
                    logger.error(f"Ошибка вставки бирки в DOCX: {e}")
                finally:
                    buffer.close()

        # --- СЕКЦИЯ 2: Книжная ориентация (Товарные документы УПД) ---
        doc_files = [f for f in stored_files if f.file_type == 'Документ УПД']
        doc_tasks = [process_doc_image(bot, f) for f in doc_files]
        processed_doc_buffers = [res for res in await asyncio.gather(*doc_tasks) if res is not None]

        if processed_doc_buffers:
            # Создаем новую секцию для перехода в Книжный формат (Portrait)
            section_upd = doc.add_section()
            section_upd.orientation = WD_ORIENT.PORTRAIT
            section_upd.page_width, section_upd.page_height = Cm(21), Cm(29.7)
            section_upd.top_margin = Cm(1.5)
            section_upd.bottom_margin = Cm(1.5)
            section_upd.left_margin = Cm(1.5)
            section_upd.right_margin = Cm(1.5)

            p2 = doc.add_paragraph()
            p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p2_run = p2.add_run('ПРИЛОЖЕНИЕ №2\n(Товарные документы УПД)')
            p2_run.bold = True
            p2_run.font.name = 'Arial'
            p2_run.font.size = Pt(14)
            doc.add_paragraph()

            # Добавляем УПД
            for buffer in processed_doc_buffers:
                try:
                    # Для книжной страницы УПД делаем пошире — 6.0 дюймов (~15.2 см)
                    doc.add_picture(buffer, width=Inches(6.0))
                    doc.add_page_break()
                except Exception as e:
                    logger.error(f"Ошибка вставки УПД в DOCX: {e}")
                finally:
                    buffer.close()

        # Сохраняем результат в байтовый буфер памяти
        output = io.BytesIO()
        doc.save(output)
        output.seek(0)
        return output
    except Exception as e:
        logger.error(f"❌ Ошибка генерации DOCX: {e}")
        return None
