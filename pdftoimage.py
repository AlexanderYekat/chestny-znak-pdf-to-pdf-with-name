import fitz  # PyMuPDF
import os

# Открываем PDF файл
pdf_path = "test.pdf"
# pdf_path = 'C:\Users\Enduro\Documents\ctoksm\chestznak\parsing\test.pdf'
doc = fitz.open(pdf_path)

# Конвертируем первую страницу в изображение (DPI = 500 для высокого качества)
page = doc[0]  # Берем первую страницу (индекс 0)
zoom = 500 / 72  # DPI 500 (по умолчанию 72 DPI)
mat = fitz.Matrix(zoom, zoom)
pix = page.get_pixmap(matrix=mat)

# Сохраняем как PNG (удаляем файл, если существует)
output_file = 'out0.png'
if os.path.exists(output_file):
    os.remove(output_file)
pix.save(output_file)

# Закрываем документ
doc.close()