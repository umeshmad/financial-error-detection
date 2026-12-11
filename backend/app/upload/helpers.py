import re
from datetime import datetime

DAY_FIRST=True

MONTHS = (r"(?i:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|"
          r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")

ORDINAL = r"(?:st|nd|rd|th)?"

DATE_PATTERN = (
    r"(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}"
    r"|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}"
    r"|\d{1,2}" + ORDINAL + r"[ -]" + MONTHS + r"\.?,?[ -]\d{2,4}"
    r"|" + MONTHS + r"\.?[ -]\d{1,2}" + ORDINAL + r",?[ -]\d{2,4})"
)

def clean_number(text):
    if text is None:
        return None
    text=str(text).strip()

    is_negative=text.startswith("(") or text.startswith("-") or text.upper().endswith("DR")

    text=re.sub(r"[^\d,.]","",text).strip(",.").replace(",", "")
    if not text:
        return None

    try:
        number = float(text)
    except ValueError: 
        return None
    return -number if is_negative else number

def clean_date(text,day_first=None):
    if not text:
        return None
    if day_first is None:
        day_first = DAY_FIRST

    # Tidy the text so fewer formats are needed

    text = str(text).replace(",", " ")
    text = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", text, flags=re.I)  # 5th -> 5
    text = re.sub(r"\bsept\b", "Sep", text, flags=re.I)  # Sept -> Sep
    text = re.sub(r"(?<=[A-Za-z])\.", "", text)  # "Mar." -> "Mar"
    text = re.sub(r"\s+", " ", text).strip()

    # define the formats 

    day_first_formats = ["%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y", "%d.%m.%y"]
    month_first_formats = ["%m/%d/%Y", "%m-%d-%Y", "%m.%d.%Y", "%m/%d/%y", "%m-%d-%y", "%m.%d.%y"]
    year_first_formats = ["%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"]
    word_formats = ["%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%d-%B-%Y", "%d %b %y", "%d-%b-%y",
                    "%d %B %y", "%b %d %Y", "%B %d %Y", "%b-%d-%Y", "%b %d %y", "%B %d %y"]


    if day_first:
        formats = year_first_formats + day_first_formats + month_first_formats + word_formats
    else:
        formats = year_first_formats + month_first_formats + day_first_formats + word_formats

    for fmt in formats:
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue  
        if 1990 <= parsed.year <= 2100:
            return parsed.strftime("%Y-%m-%d")
    return None


