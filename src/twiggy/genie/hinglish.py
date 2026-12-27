"""Hinglish -> the English phrases the deterministic parser knows (bonus).

Used by the rule engine, the allergen memory and the consent gate, so "bina mungfali ke" is enforced in code
exactly like "no peanuts". Speech recognition set to Hindi returns Devanagari, so known words are romanised first. The LLM brain understands Hinglish by itself but still gets the same enforcement."""
from __future__ import annotations

import re
import unicodedata

_FOOD = r"mungfali|moongfali|moongphali|mungphali|doodh|dudh|anda|ande|jhinga|jhinge|kaju|badam|soya|gluten|dairy|egg|eggs|peanuts?|nuts?|soy|shellfish|milk|cheese|paneer"
_FOODS = rf"(?:{_FOOD})(?:(?:\s*,\s*|\s+(?:aur|ya|and|or)\s+)(?:{_FOOD}))*"  # "mungfali aur doodh"

# Devanagari -> Latin, for the words the rules, the allergen memory and the consent gate need.
_DEVANAGARI = {
    # consent
    "हां": "haan", "हा": "haan", "जी": "ji", "ठीक": "theek", "है": "hai", "हैं": "hai", "नहीं": "nahi", "नही": "nahi", "ना": "nahi", "मत": "mat",
    "कर": "kar", "करो": "karo", "करदो": "kar do", "दो": "do", "रहने": "rehne", "यस": "yes", "ओके": "ok", "नो": "no", "कन्फर्म": "confirm", "कंफर्म": "confirm",
    # avoiding things
    "बिना": "bina", "बगैर": "bina", "के": "ke", "का": "ka", "की": "ki", "को": "ko", "से": "se", "एलर्जी": "allergy", "एलर्जिक": "allergic", "मूंगफली": "mungfali", "मुंगफली": "mungfali",
    "पीनट": "peanut", "दूध": "doodh", "डेयरी": "dairy", "डेरी": "dairy", "पनीर": "paneer", "चीज": "cheese", "अंडा": "anda", "अंडे": "ande", "अण्डा": "anda", "एग": "egg",
    "झींगा": "jhinga", "झींगे": "jhinge", "काजू": "kaju", "बादाम": "badam", "सोया": "soya", "ग्लूटेन": "gluten", "नट्स": "nuts", "डालना": "dalna", "खाता": "khata", "खाती": "khati",
    # requests
    "मुझे": "mujhe", "मेरा": "mera", "कुछ": "kuch", "चाहिए": "chahiye", "चाहिये": "chahiye", "और": "aur", "या": "ya", "तीखा": "teekha", "तीखी": "teekhi", "मीठा": "meetha", "कम": "kam",
    "ज्यादा": "zyada", "बहुत": "bahut", "अंदर": "andar", "नीचे": "neeche", "तक": "tak", "रुपए": "rupaye", "रुपये": "rupaye", "मिनट": "minute", "में": "mein",
    "एक": "ek", "तीन": "teen", "चार": "chaar", "पांच": "paanch", "प्लेट": "plate", "भेज": "bhej", "मंगवा": "mangwa", "मंगाओ": "mangao", "मंगवाओ": "mangwao", "इसको": "isko", "इसे": "ise",
    "ऑर्डर": "order", "आर्डर": "order", "कहां": "kahan", "कैंसल": "cancel", "कैंसिल": "cancel", "हमेशा": "hamesha", "वाला": "wala", "वाली": "wali", "वही": "wahi", "नाश्ता": "nashta",
    "मसाला": "masala", "डोसा": "dosa", "गुलाब": "gulab", "जामुन": "jamun", "चावल": "chawal", "बिरयानी": "biryani", "चिकन": "chicken", "इडली": "idli", "सांभर": "sambar", "वेज": "veg",
    "पाव": "pav", "भाजी": "bhaji", "वड़ा": "vada", "बड़ा": "vada", "पिज्जा": "pizza", "बर्गर": "burger", "पानी": "pani", "पूरी": "puri", "समोसा": "samosa", "शाकाहारी": "shakahari",
}


def _fold(word: str) -> str:
    """One spelling per word: no nukta, chandrabindu written as anusvara."""
    return unicodedata.normalize("NFD", word).replace("\u093c", "").replace("\u0901", "\u0902")


_FOLDED = {_fold(k): v for k, v in _DEVANAGARI.items()}


def romanise(text: str) -> str:
    """Known Devanagari words in Latin letters. Unknown ones stay as they are, so they never count as a yes."""
    text = (text or "").replace("।", ".").translate({0x0966 + i: str(i) for i in range(10)})
    return re.sub(r"[\u0900-\u097F]+", lambda m: _FOLDED.get(_fold(m.group()), m.group()), text)


_WORDS = {
    r"mungfali|moongfali|moongphali|mungphali": "peanut", r"doodh|dudh": "milk", r"anda|ande": "egg", r"jhinga|jhinge": "prawn",
    r"kaju": "cashew", r"badam": "almond", r"meetha|mithai": "dessert", r"shakahari": "vegetarian", r"murg|murgh": "chicken",
    r"chawal": "rice", r"ya": "or", r"kuch": "something", r"aur": "and", r"ek": "one", r"teen": "three", r"chaar": "four", r"paanch": "five",
    r"jaldi": "within 30 minutes", r"nashta": "breakfast",
}
_RULES = [
    # avoiding something
    (rf"\bbina\s+({_FOODS})(?:\s+(?:ke|ka|ki|wala|wali))?\b", r"no \1; "),
    (rf"\b({_FOODS})\s+(?:ke|ka|ki)\s+bina\b", r"no \1; "),
    (rf"\b({_FOODS})\s+(?:se|ki|ka)\s+(?:mujhe\s+)?allergy(?:\s+hai)?\b", r"allergic to \1; "),
    (rf"\b({_FOODS})\s+(?:nahi|nahin|mat)(?:\s+(?:chahiye|dalna|daalna|khata|khati|hona))?\b", r"no \1; "),
    # orders and cart
    (r"\b(?:mera\s+)?order\s+kaha+n?\s+(?:hai|pahuncha)\b", "where is my order"),
    (r"\b(?:mera\s+)?order\s+cancel\s+(?:karo|kar\s+do|kardo|karna\s+hai)\b", "cancel my order"),
    (r"\b(?:hamesha\s+wala|wahi\s+(?:hamesha\s+wala|purana))(?:\s+order)?\b", "my usual"),
    (r"^\s*(?:isko|ise|isse)?\s*do\s+(?:kar\s+do|kardo|karo)\b", "make it two"),
    (r"^\s*(?:isko|ise|isse)?\s*(teen|chaar|paanch)\s+(?:kar\s+do|kardo|karo)\b", r"make it \1"),
    # limits
    (r"(?:₹|rs\.?\s*)?(\d+)\s*(?:rupaye|rupay|rupees|rs)?\s*(?:ke\s+andar|se\s+kam|ke\s+neeche|tak)\b", r"under \1"),
    (r"\b(\d+)\s*(?:min|mins|minute|minutes)\s+(?:mein|me|main|ke\s+andar)\b", r"in \1 minutes"),
    # spice
    (r"\bkam\s+(?:teekha|tikha|teekhi|tikhi|mirchi)\b", "less spicy"),
    (r"\b(?:zyada|bahut|bohot)\s+(?:teekha|tikha|teekhi|tikhi)\b", "very spicy"),
    (r"\b(?:teekha|tikha|teekhi|tikhi|teekhe|masaledar)\b", "spicy"),
    # quantity: "do" is two only before a food or a portion, never in "do it" / "kar do"
    (r"\b(mujhe|aur|bhai|yaar)\s+do\s+(?!it\b|not\b)", r"\1 two "),
    (r"\bdo\s+(?=(?:plate|plates|masala|paneer|chicken|veg|egg|mutton|gulab|butter|vada|pav|idli|dosa)\b)", "two "),
    # polite endings carry no meaning here
    (r"\b(?:de|bhej|mangwa|manga|la)\s*do\b|\b(?:chahiye|chaiye|mangwao|mangao|mangwana\s+hai|khana\s+hai|khilao|mujhe|yaar|bhai|hai)\b", " "),
]


def to_english(text: str) -> str:
    text = romanise(text)
    out = text
    for pattern, repl in _RULES:
        out = re.sub(pattern, repl, out, flags=re.I)
    for pattern, repl in _WORDS.items():
        out = re.sub(rf"\b(?:{pattern})\b", repl, out, flags=re.I)
    return re.sub(r"[ \t]+", " ", out).strip() if out != text else text
