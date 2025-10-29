#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Скрипт для создания PDF ярлыка с DataMatrix кодом и названием товара
"""

import argparse
import re
import sys
from pathlib import Path
import io

import pandas as pd
import pypdf
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from PIL import Image
import tempfile
import os

try:
    from pylibdmtx import pylibdmtx
    HAS_LIBDMTX = True
except ImportError:
    print("Warning: pylibdmtx not available, DataMatrix generation will be skipped")
    HAS_LIBDMTX = False


def get_pdf_dimensions(pdf_path):
    """Получить размеры страниц PDF в мм"""
    pdf = pypdf.PdfReader(pdf_path)
    if len(pdf.pages) > 0:
        page = pdf.pages[0]
        # Получаем размеры в точках (1 точка = 1/72 дюйма)
        width_pt = float(page.mediabox.width)
        height_pt = float(page.mediabox.height)
        
        # Конвертируем в мм (1 дюйм = 25.4 мм)
        width_mm = width_pt * 25.4 / 72.0
        height_mm = height_pt * 25.4 / 72.0
        
        return width_mm, height_mm
    return 99, 173  # Default fallback


def extract_text_from_pdf(pdf_path):
    """Извлечь текст из всех страниц PDF"""
    pdf = pypdf.PdfReader(pdf_path)
    pages_text = []
    
    for page_num, page in enumerate(pdf.pages):
        text = page.extract_text()
        # Удалить все пробелы и переносы строк для каждой страницы отдельно
        cleaned_text = re.sub(r'\s+', '', text)
        print(f"Страница {page_num + 1} текст: {cleaned_text}")
        pages_text.append(cleaned_text)
    
    return pages_text


def lookup_product_name(csv_path, code):
    """Найти название товара по коду из CSV"""
    # Try different encodings
    encodings = ['utf-8-sig', 'windows-1251', 'cp1251', 'utf-8']
    df = None
    
    for enc in encodings:
        try:
            df = pd.read_csv(csv_path, encoding=enc)
            break
        except UnicodeDecodeError:
            continue
    
    if df is None:
        print(f"Ошибка: Не удалось прочитать CSV файл")
        return None
    
    # Полагаем, что первый столбец - код, второй - название
    code_col = df.columns[0]
    name_col = df.columns[1]
    
    # Поиск точного совпадения
    matches = df[df[code_col] == code]
    
    if len(matches) > 0:
        product_name = matches.iloc[0][name_col]
        print(f"Найдено название товара: {product_name}")
        return product_name
    else:
        print(f"Предупреждение: Код '{code}' не найден в CSV")
        return None


def generate_datamatrix_image(code, target_size_mm=15, dpi=300):
    """Сгенерировать DataMatrix изображение из текста с высоким разрешением"""
    if not HAS_LIBDMTX:
        print("Предупреждение: pylibdmtx недоступен, создаю заглушку")
        # Create a placeholder image
        pixels = int(target_size_mm * dpi / 25.4)  # Convert mm to pixels at specified DPI
        img = Image.new('RGB', (pixels, pixels), 'white')
        return img
    
    try:
        # Encode the code as DataMatrix
        encoded = pylibdmtx.encode(code.encode('utf-8'))
        image = Image.frombytes('RGB', (encoded.width, encoded.height), encoded.pixels)
        
        # Resize to target size at high DPI for better quality
        target_pixels = int(target_size_mm * dpi / 25.4)  # Convert mm to pixels at high DPI
        # Use nearest neighbor for sharp barcode edges
        image = image.resize((target_pixels, target_pixels), Image.Resampling.NEAREST)
        
        return image
    except Exception as e:
        print(f"Ошибка генерации DataMatrix: {e}")
        # Create a placeholder image at correct DPI
        pixels = int(target_size_mm * dpi / 25.4)
        img = Image.new('RGB', (pixels, pixels), 'white')
        return img


def create_multi_page_pdf(pages_text, csv_path, output_path, font_name, label_width_mm=99, label_height_mm=173, debug=False):
    """Создать многостраничный PDF"""
    from reportlab.pdfbase import pdfmetrics
    
    # Page size in mm
    page_size = (label_width_mm * mm, label_height_mm * mm)
    
    c = canvas.Canvas(output_path, pagesize=page_size)
    
    for page_num, extracted_text in enumerate(pages_text):
        if not extracted_text:
            print(f"Страница {page_num + 1}: пустой текст, пропускаем")
            continue
        
        if debug:
            print(f"Обработка страницы {page_num + 1}: {extracted_text}")
        
        # Ищем название товара в CSV
        product_name = lookup_product_name(csv_path, extracted_text)
        
        if not product_name:
            print(f"Предупреждение: Не найдено название товара для текста '{extracted_text}' со страницы {page_num + 1}")
            continue
        
        # Generate DataMatrix image
        dm_image = generate_datamatrix_image(extracted_text)
        
        # Convert PIL image to bytes for ImageReader
        img_byte_arr = io.BytesIO()
        dm_image.save(img_byte_arr, format='PNG')
        img_byte_arr.seek(0)
        
        # Add DataMatrix to PDF using ImageReader
        c.drawImage(ImageReader(img_byte_arr), 5*mm, label_height_mm*mm - 25*mm, width=25*mm, height=25*mm)
        
        # Add code text (small font, below DataMatrix)
        code_text = extracted_text[:19] + "..." if len(extracted_text) > 19 else extracted_text
        c.setFont(font_name, 8)
        c.drawString(5*mm, label_height_mm*mm - 30*mm, code_text)
        
        # Add product name
        c.setFont(font_name, 10)
        # Wrap text if too long
        words = product_name.split()
        y_pos = label_height_mm*mm - 35*mm
        line_width = label_width_mm - 10  # Leave margins
        
        current_line = []
        current_width = 0
        
        for word in words:
            word_width = c.stringWidth(word + ' ', font_name, 10) / mm
            if current_width + word_width > line_width:
                # Draw current line and start new one
                c.drawString(5*mm, y_pos, ' '.join(current_line))
                current_line = [word]
                current_width = word_width
                y_pos -= 5*mm
            else:
                current_line.append(word)
                current_width += word_width
        
        # Draw remaining line
        if current_line:
            c.drawString(5*mm, y_pos, ' '.join(current_line))
        
        # Добавляем новую страницу если не последняя
        if page_num < len(pages_text) - 1:
            c.showPage()
    
    c.save()
    print(f"PDF сохранён: {output_path}")


def create_pdf_label(gs1_code, product_name, output_path, label_width_mm=99, label_height_mm=173, font_path=None):
    """Создать PDF с ярлыком"""
    # Page size in mm
    page_size = (label_width_mm * mm, label_height_mm * mm)
    
    c = canvas.Canvas(output_path, pagesize=page_size)
    
    # Register custom font if path provided
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
    except ImportError:
        # Fallback для разных версий reportlab
        try:
            from reportlab.pdfbase import pdfmetrics
            from reportlab.lib.fonts import TTFont
        except ImportError:
            try:
                from reportlab.pdfbase import pdfmetrics
                from reportlab.pdfbase import TTFont
            except ImportError:
                pdfmetrics = None
                TTFont = None
    
    # Register font if path provided
    font_name = "Helvetica"
    if font_path and os.path.exists(font_path) and pdfmetrics and TTFont:
        try:
            pdfmetrics.registerFont(TTFont('DejaVuSans', font_path))
            font_name = 'DejaVuSans'
        except Exception as e:
            print(f"Не удалось загрузить шрифт {font_path}: {e}")
            font_name = "Helvetica"
    
    # Generate DataMatrix image
    dm_image = generate_datamatrix_image(gs1_code)
    
    # Convert PIL image to bytes for ImageReader
    img_byte_arr = io.BytesIO()
    dm_image.save(img_byte_arr, format='PNG')
    img_byte_arr.seek(0)
    
    # Add DataMatrix to PDF using ImageReader (no temp files)
    c.drawImage(ImageReader(img_byte_arr), 5*mm, label_height_mm*mm - 25*mm, width=25*mm, height=25*mm)
    
    # Add GS1 code text (small font, below DataMatrix)
    code_text = gs1_code[:19] + "..." if len(gs1_code) > 19 else gs1_code
    c.setFont(font_name, 8)
    c.drawString(5*mm, label_height_mm*mm - 30*mm, code_text)
    
    # Add product name
    c.setFont(font_name, 10)
    # Wrap text if too long
    words = product_name.split()
    y_pos = label_height_mm*mm - 35*mm
    line_width = label_width_mm - 10  # Leave margins
    
    current_line = []
    current_width = 0
    
    for word in words:
        word_width = c.stringWidth(word + ' ', font_name, 10) / mm
        if current_width + word_width > line_width:
            # Draw current line and start new one
            c.drawString(5*mm, y_pos, ' '.join(current_line))
            current_line = [word]
            current_width = word_width
            y_pos -= 5*mm
        else:
            current_line.append(word)
            current_width += word_width
    
    # Draw remaining line
    if current_line:
        c.drawString(5*mm, y_pos, ' '.join(current_line))
    
    c.save()
    print(f"PDF сохранён: {output_path}")


def main():
    parser = argparse.ArgumentParser(description='Создание PDF ярлыка из GS1 кода')
    parser.add_argument('--pdf', required=True, help='Путь к входному PDF файлу')
    parser.add_argument('--csv', required=True, help='CSV файл с картой товаров')
    parser.add_argument('--out', default='out.pdf', help='Путь к выходному PDF файлу')
    parser.add_argument('--font', help='Путь к TTF шрифту (опционально)')
    parser.add_argument('--debug', action='store_true', help='Режим отладки')
    
    args = parser.parse_args()
    
    # Получаем размеры исходного PDF
    width_mm, height_mm = get_pdf_dimensions(args.pdf)
    print(f"Размеры исходного PDF: {width_mm:.1f} мм x {height_mm:.1f} мм")
    
    # Извлекаем текст из PDF (список по страницам)
    pages_text = extract_text_from_pdf(args.pdf)
    
    if not pages_text:
        print("Ошибка: Не удалось извлечь текст из PDF")
        sys.exit(1)
    
    # Регистрация шрифта для кириллицы
    from reportlab.pdfbase import pdfmetrics
    try:
        from reportlab.pdfbase.ttfonts import TTFont
    except ImportError:
        try:
            from reportlab.lib.fonts import TTFont
        except ImportError:
            from reportlab.pdfbase import TTFont
    
    font_name = "Helvetica"
    if args.font and os.path.exists(args.font):
        try:
            pdfmetrics.registerFont(TTFont('DejaVuSans', args.font))
            font_name = 'DejaVuSans'
            print(f"Загружен шрифт: {args.font}")
        except Exception as e:
            print(f"Не удалось загрузить шрифт {args.font}: {e}")
            font_name = "Helvetica"
    else:
        # Попробуем использовать системный шрифт Arial
        font_paths = [
            r"C:\Windows\Fonts\arial.ttf",
            r"C:\Windows\Fonts\DejaVuSans.ttf",
            r"C:\Windows\Fonts\times.ttf",
            r"C:\Windows\Fonts\verdana.ttf"
        ]
        
        font_loaded = False
        for path in font_paths:
            if os.path.exists(path):
                try:
                    pdfmetrics.registerFont(TTFont('CyrillicFont', path))
                    font_name = 'CyrillicFont'
                    print(f"Найден и загружен системный шрифт: {path}")
                    font_loaded = True
                    break
                except Exception as e:
                    continue
        
        if not font_loaded:
            print("⚠ ВНИМАНИЕ: Не найден шрифт с поддержкой кириллицы!")
            print("Кириллические символы будут отображаться как черные квадраты.")
            print("Скачайте и укажите шрифт через параметр --font")
            print("Пример: --font \"C:\\Windows\\Fonts\\arial.ttf\"")
    
    # Создаём один PDF файл со всеми страницами
    create_multi_page_pdf(pages_text, args.csv, args.out, font_name, 
                          label_width_mm=width_mm, label_height_mm=height_mm, debug=args.debug)


if __name__ == '__main__':
    main()
