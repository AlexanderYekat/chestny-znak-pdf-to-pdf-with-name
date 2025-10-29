#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Тесты для проверки извлечения текста из PDF
"""

import pypdf
import re

def test_extract_text():
    """Тест извлечения текста из PDF"""
    pdf = pypdf.PdfReader('test.pdf')
    all_text = ""
    for i, page in enumerate(pdf.pages):
        text = page.extract_text()
        print(f"Страница {i+1}:")
        print(text)
        all_text += text
        print("---")
    
    # Очистка текста: удаление переносов и пробелов
    cleaned_text = re.sub(r'\s+', '', all_text)
    print(f"\nОчищенный текст: {cleaned_text}")
    print(f"Длина текста: {len(cleaned_text)}")
    
    # Проверка наличия данных
    assert len(cleaned_text) > 0, "Текст не извлечён из PDF"
    print("\n✓ Тест пройден: текст успешно извлечён")
    
    return cleaned_text

if __name__ == '__main__':
    test_extract_text()
