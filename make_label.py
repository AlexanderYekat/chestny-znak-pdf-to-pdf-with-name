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

# Опционально используем PyMuPDF для извлечения изображений из PDF (находит картинки внутри Form XObject)
try:
    import fitz  # PyMuPDF
    HAS_PYMUPDF = True
except Exception:
    HAS_PYMUPDF = False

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


def extract_datamatrix_by_rasterization(pdf_path, page_index=0, dpi=400, margin_mm=2.0, box_mm=30.0, padding_px=3, debug=False, debug_dir=None):
    """Растеризовать страницу и вырезать верхний левый квадрат (где обычно DataMatrix).

    - dpi: разрешение растеризации
    - margin_mm: отступ слева/сверху
    - box_mm: размер вырезаемой области по стороне (30 мм для более точной обрезки)
    - padding_px: небольшой отступ после автообрезки
    Используем умное определение границ: ищем самый плотный квадратный блок.
    """
    if not HAS_PYMUPDF:
        return None
    try:
        doc = fitz.open(pdf_path)
        if page_index < 0 or page_index >= len(doc):
            return None
        page = doc[page_index]
        scale = dpi / 72.0
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        mode = "RGB" if pix.n >= 3 else "L"
        pil = Image.frombytes(mode, [pix.width, pix.height], pix.samples)

        px_per_mm = dpi / 25.4
        left = int(margin_mm * px_per_mm)
        top = int(margin_mm * px_per_mm)
        size_px = int(box_mm * px_per_mm)
        right = min(pil.width, left + size_px)
        bottom = min(pil.height, top + size_px)
        crop = pil.crop((left, top, right, bottom))

        # Бинаризация
        gray = crop.convert('L')
        bw = gray.point(lambda p: 0 if p > 230 else 255, mode='1')
        
        # Ищем начальную область bbox в верхней части (DataMatrix всегда сверху)
        upper_half = int(crop.height * 0.6)  # Увеличиваем до 60% для лучшего захвата
        upper_region = bw.crop((0, 0, crop.width, upper_half))
        initial_bbox = upper_region.getbbox()
        
        if initial_bbox:
            # Находим начальные координаты в верхней части
            x0_init, y0_init, x1_init, y1_init = initial_bbox
            
            # Ширина уже найдена правильно
            w_init = x1_init - x0_init
            
            # Теперь ищем полный bbox в вертикальной полосе найденной ширины
            # Вырезаем вертикальную полосу по ширине DataMatrix и ищем полный bbox там
            vertical_strip = bw.crop((max(0, x0_init - 2), 0, min(crop.width, x1_init + 2), crop.height))
            full_vertical_bbox = vertical_strip.getbbox()
            
            # Используем найденную ширину
            w_use = w_init
            
            if full_vertical_bbox:
                # Координаты относительно vertical_strip, переводим в абсолютные
                vs_x0, y_top_vs, vs_x1, y_bottom_vs = full_vertical_bbox
                y_top = y_top_vs
                y_bottom = y_bottom_vs
                # Проверяем, что высота не слишком маленькая - если меньше ширины * 0.8, расширяем
                h_found = y_bottom - y_top
                if h_found < w_use * 0.8:  # Если высота слишком мала
                    # Расширяем вниз до ширины (DataMatrix обычно квадратный)
                    y_bottom = min(crop.height, y_top + w_use)
            else:
                # Fallback - используем квадрат по ширине
                y_top = y0_init
                y_bottom = min(crop.height, y_top + w_use)
            
            # Создаём финальные координаты
            
            x0_final = x0_init
            y0_final = y_top
            x1_final = x0_final + w_use  # Используем найденную ширину
            x1_final = min(crop.width, x1_final)
            y1_final = min(crop.height, y_bottom)  # Используем найденную высоту без обрезки
            
            # НЕ подрезаем снизу! Оставляем как есть
            # Только добавляем padding
            
            # Добавляем небольшой padding
            x0_final = max(0, x0_final - padding_px)
            y0_final = max(0, y0_final - padding_px)
            x1_final = min(crop.width, x1_final + padding_px)
            y1_final = min(crop.height, y1_final + padding_px)  # Не обрезаем внизу!
            
            crop = crop.crop((x0_final, y0_final, x1_final, y1_final))
        else:
            # Fallback: берём bbox по всей области и строим квадрат вокруг центра
            full_bbox = bw.getbbox()
            if full_bbox:
                fx0, fy0, fx1, fy1 = full_bbox
                fw, fh = fx1 - fx0, fy1 - fy0
                side = max(fw, fh)
                cx = (fx0 + fx1) // 2
                cy = (fy0 + fy1) // 2
                x0_final = max(0, cx - side // 2 - padding_px)
                y0_final = max(0, cy - side // 2 - padding_px)
                x1_final = min(crop.width, cx + side // 2 + padding_px)
                y1_final = min(crop.height, cy + side // 2 + padding_px)
                crop = crop.crop((x0_final, y0_final, x1_final, y1_final))

        # Нормализуем до квадрата: берём наибольшую сторону и дополняем белым
        w, h = crop.size
        side = max(w, h)
        square = Image.new('RGB', (side, side), 'white')
        square.paste(crop, ((side - w)//2, (side - h)//2))

        if debug and debug_dir:
            try:
                os.makedirs(debug_dir, exist_ok=True)
                out_path = os.path.join(debug_dir, f"extracted_dm_p{page_index+1}_rast.png")
                square.save(out_path)
                print(f"Растеризация: сохранена вырезка: {out_path}")
            except Exception as e:
                print(f"Растеризация: не удалось сохранить картинку: {e}")

        return square
    except Exception as e:
        if debug:
            print(f"Растеризация ошибка: {e}")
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


def extract_datamatrix_image_from_pdf(pdf_path, page_index=0, debug=False, debug_dir=None):
    """Извлечь изображение DataMatrix напрямую из PDF.

    Используется pypdf>=3.15: у страницы есть коллекция images. Выбираем
    наиболее "квадратное" изображение (соотношение сторон ближе к 1) с
    наибольшей площадью. Если таких нет — берём просто самое крупное.
    Возвращает PIL.Image или None.
    """
    try:
        reader = pypdf.PdfReader(pdf_path)
        if page_index < 0 or page_index >= len(reader.pages):
            return None
        page = reader.pages[page_index]
        if not getattr(page, "images", None):
            if debug:
                print(f"Изображения на странице {page_index+1} не найдены через page.images")
            return None

        best_img = None
        best_score = -1.0

        for idx, img_obj in enumerate(page.images):
            try:
                img_bytes = img_obj.data
                pil_img = Image.open(io.BytesIO(img_bytes))
                pil_img.load()
                width, height = pil_img.size
                if debug:
                    print(f"Найдено изображение #{idx+1}: {width}x{height}, filter={getattr(img_obj, 'filter', None)}, cs={getattr(img_obj, 'color_space', None)}")
                if width == 0 or height == 0:
                    continue
                aspect = width / float(height)
                # Квадратность: чем ближе к 1, тем лучше
                squareness = 1.0 - abs(1.0 - aspect)
                area = width * height
                # Приоритизируем квадратные и большие изображения
                score = squareness * 10_000 + area
                if score > best_score:
                    best_score = score
                    # многие баркоды монохромные; конвертируем в RGB для совместимости
                    best_img = pil_img.convert('RGB').copy()
            except Exception:
                continue

        if best_img and debug and debug_dir:
            try:
                os.makedirs(debug_dir, exist_ok=True)
                out_path = os.path.join(debug_dir, f"extracted_dm_p{page_index+1}.png")
                best_img.save(out_path)
                print(f"Сохранена извлечённая картинка: {out_path}")
            except Exception as e:
                print(f"Не удалось сохранить отладочную картинку: {e}")

        return best_img
    except Exception:
        return None


def extract_datamatrix_by_detection(pdf_path, page_index=0, dpi=400, padding_px=4, debug=False, debug_dir=None):
    """Растеризовать всю страницу и найти DataMatrix через распознавание pylibdmtx.

    Возвращает PIL.Image с вырезанным кодом или None.
    """
    if not HAS_PYMUPDF or not HAS_LIBDMTX:
        return None
    try:
        doc = fitz.open(pdf_path)
        if page_index < 0 or page_index >= len(doc):
            return None
        page = doc[page_index]
        scale = dpi / 72.0
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        mode = "RGB" if pix.n >= 3 else "L"
        pil_full = Image.frombytes(mode, [pix.width, pix.height], pix.samples)

        # Пытаемся распознать область кода; даже если текст не нужен, decode возвращает полигон
        try:
            results = pylibdmtx.decode(pil_full)
        except Exception:
            results = []
        if debug:
            print(f"Detection: найдено областей DataMatrix: {len(results)}")
        if not results:
            return None
        # Берём самую большую область (по площадям bbox)
        best = None
        best_area = -1
        for r in results:
            # У r может быть polygon [(x,y), ...] или rect (left, top, width, height)
            if getattr(r, 'polygon', None):
                xs = [p[0] for p in r.polygon]
                ys = [p[1] for p in r.polygon]
                x0, x1 = min(xs), max(xs)
                y0, y1 = min(ys), max(ys)
            elif getattr(r, 'rect', None):
                x0, y0, w, h = r.rect
                x1, y1 = x0 + w, y0 + h
            else:
                continue
            area = (x1 - x0) * (y1 - y0)
            if area > best_area:
                best_area = area
                best = (int(x0), int(y0), int(x1), int(y1))
        if not best:
            return None
        x0, y0, x1, y1 = best
        # Добавим паддинги
        x0 = max(0, x0 - padding_px)
        y0 = max(0, y0 - padding_px)
        x1 = min(pil_full.width, x1 + padding_px)
        y1 = min(pil_full.height, y1 + padding_px)
        crop = pil_full.crop((x0, y0, x1, y1)).convert('RGB')

        if debug and debug_dir:
            try:
                os.makedirs(debug_dir, exist_ok=True)
                out_path = os.path.join(debug_dir, f"extracted_dm_p{page_index+1}_detect.png")
                crop.save(out_path)
                print(f"Detection: сохранена вырезка: {out_path}")
            except Exception as e:
                print(f"Detection: не удалось сохранить картинку: {e}")

        return crop
    except Exception as e:
        if debug:
            print(f"Detection ошибка: {e}")
        return None


def extract_datamatrix_by_fixed_box(pdf_path, page_index=0, left_mm=None, top_mm=None, width_mm=None, height_mm=None, dpi=400, debug=False, debug_dir=None):
    """Вырезать DataMatrix по фиксированному прямоугольнику в мм от левого верхнего угла.

    Если любой из параметров None — функция возвращает None (не активируется).
    """
    if not HAS_PYMUPDF:
        return None
    if left_mm is None or top_mm is None or width_mm is None or height_mm is None:
        return None
    try:
        doc = fitz.open(pdf_path)
        if page_index < 0 or page_index >= len(doc):
            return None
        page = doc[page_index]
        scale = dpi / 72.0
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        mode = "RGB" if pix.n >= 3 else "L"
        pil_full = Image.frombytes(mode, [pix.width, pix.height], pix.samples)

        px_per_mm = dpi / 25.4
        left = int(left_mm * px_per_mm)
        top = int(top_mm * px_per_mm)
        width_px = int(width_mm * px_per_mm)
        height_px = int(height_mm * px_per_mm)
        right = min(pil_full.width, left + width_px)
        bottom = min(pil_full.height, top + height_px)
        if right <= left or bottom <= top:
            return None
        crop = pil_full.crop((left, top, right, bottom)).convert('RGB')

        if debug and debug_dir:
            try:
                os.makedirs(debug_dir, exist_ok=True)
                out_path = os.path.join(debug_dir, f"extracted_dm_p{page_index+1}_fixed.png")
                crop.save(out_path)
                print(f"Fixed box: сохранена вырезка: {out_path}")
            except Exception:
                pass

        return crop
    except Exception as e:
        if debug:
            print(f"Fixed box ошибка: {e}")
        return None


def extract_datamatrix_image_with_pymupdf(pdf_path, page_index=0, debug=False, debug_dir=None):
    """Извлечь изображение DataMatrix с помощью PyMuPDF.

    PyMuPDF возвращает список всех изображений, включая находящиеся внутри
    форм/XObject. Выбираем самое квадратное и крупное, как в pypdf-версии.
    """
    if not HAS_PYMUPDF:
        return None
    try:
        doc = fitz.open(pdf_path)
        if page_index < 0 or page_index >= len(doc):
            return None
        page = doc[page_index]
        imgs = page.get_images(full=True)
        if debug:
            print(f"PyMuPDF: найдено изображений на странице {page_index+1}: {len(imgs)}")
        if not imgs:
            return None
        best = None
        best_score = -1.0
        for i, info in enumerate(imgs):
            xref = info[0]
            try:
                base = doc.extract_image(xref)
                img_bytes = base["image"]
                pil_img = Image.open(io.BytesIO(img_bytes))
                pil_img.load()
                width, height = pil_img.size
                if debug:
                    print(f"PyMuPDF изображение #{i+1}: {width}x{height}, ext={base.get('ext')} ")
                if width == 0 or height == 0:
                    continue
                aspect = width / float(height)
                squareness = 1.0 - abs(1.0 - aspect)
                area = width * height
                score = squareness * 10_000 + area
                if score > best_score:
                    best_score = score
                    best = pil_img.convert('RGB').copy()
            except Exception:
                continue
        if best and debug and debug_dir:
            try:
                os.makedirs(debug_dir, exist_ok=True)
                out_path = os.path.join(debug_dir, f"extracted_dm_p{page_index+1}_pymupdf.png")
                best.save(out_path)
                print(f"PyMuPDF: сохранена извлечённая картинка: {out_path}")
            except Exception as e:
                print(f"PyMuPDF: не удалось сохранить картинку: {e}")
        return best
    except Exception as e:
        if debug:
            print(f"PyMuPDF ошибка: {e}")
        return None

def create_multi_page_pdf(pages_text, csv_path, output_path, font_name, label_width_mm=99, label_height_mm=173, debug=False, source_pdf_path=None, fixed_box=None, image_top_margin_mm=2.0, gap_below_image_mm=3.0):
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
        
        # Пытаемся извлечь DataMatrix с исходной страницы
        dm_image = None
        if source_pdf_path is not None:
            # Если задан фиксированный прямоугольник — используем его в первую очередь
            if fixed_box is not None:
                dm_image = extract_datamatrix_by_fixed_box(
                    source_pdf_path,
                    page_index=page_num,
                    left_mm=fixed_box.get('left_mm'),
                    top_mm=fixed_box.get('top_mm'),
                    width_mm=fixed_box.get('width_mm'),
                    height_mm=fixed_box.get('height_mm'),
                    debug=debug,
                    debug_dir="_debug_images"
                )
            else:
                dm_image = None
            # Сначала пробуем pypdf
            if dm_image is None:
                dm_image = extract_datamatrix_image_from_pdf(source_pdf_path, page_index=page_num, debug=debug, debug_dir="_debug_images")
            # Если не нашли, пытаемся через PyMuPDF
            if dm_image is None:
                dm_image = extract_datamatrix_image_with_pymupdf(source_pdf_path, page_index=page_num, debug=debug, debug_dir="_debug_images")
            # Затем пробуем детекцию распознавателем на полной странице
            if dm_image is None:
                dm_image = extract_datamatrix_by_detection(source_pdf_path, page_index=page_num, debug=debug, debug_dir="_debug_images")
            # Если и это не помогло — делаем растеризацию и вырезку верхнего левого квадрата
            if dm_image is None:
                dm_image = extract_datamatrix_by_rasterization(source_pdf_path, page_index=page_num, debug=debug, debug_dir="_debug_images")
            if debug and dm_image is None:
                print(f"Страница {page_num + 1}: не удалось извлечь картинку, генерируем по тексту")
        # Если извлечь не удалось — генерируем из текста как раньше
        if dm_image is None:
            dm_image = generate_datamatrix_image(extracted_text)
        
        # Convert PIL image to bytes for ImageReader
        img_byte_arr = io.BytesIO()
        dm_image.save(img_byte_arr, format='PNG')
        img_byte_arr.seek(0)
        
        # Add DataMatrix to PDF using ImageReader with preserved aspect ratio
        img_width_px, img_height_px = dm_image.size
        if img_width_px > 0 and img_height_px > 0:
            # Сохраняем пропорции: используем реальный размер картинки
            # Конвертируем пиксели в мм (при dpi=400: 400 px = 25.4 мм, 1 px = 0.0635 мм)
            px_to_mm = 25.4 / 400.0  # Для dpi=400, можно настроить под ваш dpi
            width_mm = img_width_px * px_to_mm
            height_mm = img_height_px * px_to_mm
        else:
            width_mm = 30
            height_mm = 30
        
        # Позиционируем картинку от верхнего края с учётом её высоты
        top_margin_mm = image_top_margin_mm
        image_y = label_height_mm*mm - top_margin_mm*mm - height_mm*mm
        c.drawImage(ImageReader(img_byte_arr), 5*mm, image_y, width=width_mm*mm, height=height_mm*mm, preserveAspectRatio=True)
        
        # Add product name (reduced font size) — ниже картинки с зазором
        c.setFont(font_name, 7)
        # Wrap text if too long
        words = product_name.split()
        y_pos = image_y - gap_below_image_mm*mm
        line_width = label_width_mm - 10  # Leave margins
        
        current_line = []
        current_width = 0
        
        for word in words:
            word_width = c.stringWidth(word + ' ', font_name, 7) / mm
            if current_width + word_width > line_width:
                # Draw current line and start new one
                c.drawString(5*mm, y_pos, ' '.join(current_line))
                current_line = [word]
                current_width = word_width
                y_pos -= 3.5*mm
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


def create_pdf_label(gs1_code, product_name, output_path, label_width_mm=99, label_height_mm=173, font_path=None, image_top_margin_mm=2.0, gap_below_image_mm=3.0):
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
    
    # Add DataMatrix to PDF using ImageReader with preserved aspect ratio
    img_width_px, img_height_px = dm_image.size
    if img_width_px > 0 and img_height_px > 0:
        # Сохраняем пропорции: используем реальный размер картинки
        # Конвертируем пиксели в мм (при dpi=400: 400 px = 25.4 мм, 1 px = 0.0635 мм)
        px_to_mm = 25.4 / 400.0  # Для dpi=400, можно настроить под ваш dpi
        width_mm = img_width_px * px_to_mm
        height_mm = img_height_px * px_to_mm
    else:
        width_mm = 30
        height_mm = 30
    
    # Позиционируем картинку от верхнего края с учётом её высоты
    top_margin_mm = image_top_margin_mm
    image_y = label_height_mm*mm - top_margin_mm*mm - height_mm*mm
    c.drawImage(ImageReader(img_byte_arr), 5*mm, image_y, width=width_mm*mm, height=height_mm*mm, preserveAspectRatio=True)
    
    # Add product name (reduced font size) — ниже картинки с зазором
    c.setFont(font_name, 7)
    # Wrap text if too long
    words = product_name.split()
    y_pos = image_y - gap_below_image_mm*mm
    line_width = label_width_mm - 10  # Leave margins
    
    current_line = []
    current_width = 0
    
    for word in words:
        word_width = c.stringWidth(word + ' ', font_name, 7) / mm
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
    parser.add_argument('--pdf', default='test.pdf', help='Путь к входному PDF файлу (по умолчанию test.pdf)')
    parser.add_argument('--csv', default='ki.csv', help='CSV файл с картой товаров (по умолчанию ki.csv)')
    parser.add_argument('--out', default='output.pdf', help='Путь к выходному PDF файлу (по умолчанию output.pdf)')
    parser.add_argument('--font', help='Путь к TTF шрифту (опционально)')
    parser.add_argument('--debug', action='store_true', default=True, help='Режим отладки (по умолчанию включён)')
    parser.add_argument('--top-margin', type=float, default=-2.0, help='Верхний отступ изображения в мм (по умолчанию -2.0)')
    parser.add_argument('--gap-below-image', type=float, default=4.0, help='Зазор под изображением до текста в мм (по умолчанию 4)')
    parser.add_argument('--dm-left', type=float, default=4.0, help='Смещение слева в мм для фиксированного прямоугольника кода (по умолчанию 4)')
    parser.add_argument('--dm-top', type=float, default=4.0, help='Смещение сверху в мм для фиксированного прямоугольника кода (по умолчанию 4)')
    parser.add_argument('--dm-width', type=float, default=24.0, help='Ширина прямоугольника кода в мм (по умолчанию 24)')
    parser.add_argument('--dm-height', type=float, default=40.0, help='Высота прямоугольника кода в мм (по умолчанию 40)')
    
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
    fixed_box = None
    if args.dm_left is not None and args.dm_top is not None and args.dm_width is not None and args.dm_height is not None:
        fixed_box = {
            'left_mm': args.dm_left,
            'top_mm': args.dm_top,
            'width_mm': args.dm_width,
            'height_mm': args.dm_height,
        }
        if args.debug:
            print(f"Использую фиксированный прямоугольник: left={args.dm_left}мм, top={args.dm_top}мм, width={args.dm_width}мм, height={args.dm_height}мм")

    # Переопределяем отступы из CLI при наличии (с дефолтами из argparse)
    image_top_margin_mm = args.top_margin if args.top_margin is not None else -2.0
    gap_below_image_mm = args.gap_below_image if args.gap_below_image is not None else 4.0

    create_multi_page_pdf(pages_text, args.csv, args.out, font_name, 
                          label_width_mm=width_mm, label_height_mm=height_mm, debug=args.debug, source_pdf_path=args.pdf, fixed_box=fixed_box,
                          image_top_margin_mm=image_top_margin_mm, gap_below_image_mm=gap_below_image_mm)


if __name__ == '__main__':
    main()
