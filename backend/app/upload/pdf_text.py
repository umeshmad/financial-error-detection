import io
import fitz
import pytesseract
from PIL import Image,ImageOps

def ocr_image(image):
    image=ImageOps.exif_transpose(image)
    image=image.convert("L")
    image=ImageOps.autocontrast(image)
    return pytesseract.image_to_string(image,config="--psm 6")

def page_text_in_rows(page):

    words = page.get_text("words")  
    words.sort(key=lambda w: (w[1] + w[3]) / 2)  

    rows = []  
    row_height = None 
    for word in words:
        centre = (word[1] + word[3]) / 2
        tolerance = max(2, (word[3] - word[1]) * 0.5)
        if rows and abs(centre - row_height) <= tolerance:
            rows[-1].append(word)  
        else:
            rows.append([word])  # new row
            row_height = centre

    lines = []
    for row in rows:
        row.sort(key=lambda w: w[0])  # left to right
        lines.append(" ".join(w[4] for w in row))
    return "\n".join(lines)

def read_file(file_byte,filename):
    filename=filename.lower()
    all_text=""
    method=[]
    if filename.endswith(".pdf"):
        pdf=fitz.open(stream=file_byte, filetype="pdf")

        for page in pdf:
            text=page_text_in_rows(page)

            if len(text.strip())<30:
                picture=page.get_pixmap(dpi=300)
                image=Image.open(io.BytesIO(picture.tobytes("png")))
                text=ocr_image(image)
                method.append("OCR")
            else:
                method.append("text")

            all_text +=text + "\n"

    else:
        image=Image.open(io.BytesIO(file_byte))
        all_text=ocr_image(image)
        method.append("OCR")

    return all_text,method



