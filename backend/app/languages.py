"""Languages a reminder can be given in.

Indian languages are translated (and later spoken) by Bhashini once its key is set, otherwise by
MyMemory. Foreign languages are translated by MyMemory. Speaking happens on the elder's phone.
"""

INDIAN_LANGUAGES = {
    "en": "English", "hi": "Hindi", "kn": "Kannada", "ta": "Tamil", "te": "Telugu", "ml": "Malayalam",
    "mr": "Marathi", "bn": "Bengali", "gu": "Gujarati", "pa": "Punjabi", "or": "Odia", "as": "Assamese",
    "ur": "Urdu", "ne": "Nepali", "kok": "Konkani",
}
FOREIGN_LANGUAGES = {
    "ar": "Arabic", "fr": "French", "de": "German", "es": "Spanish", "pt": "Portuguese", "it": "Italian",
    "ru": "Russian", "ja": "Japanese", "zh-CN": "Chinese (Simplified)", "ms": "Malay",
}
LANGUAGES = {**INDIAN_LANGUAGES, **FOREIGN_LANGUAGES}

# The word on the big Done button. NOTE: have native speakers check these before real use.
DONE_WORD = {
    "en": "Done", "hi": "हो गया", "kn": "ಆಯಿತು", "ta": "முடிந்தது", "te": "అయింది", "ml": "കഴിഞ്ഞു",
    "mr": "झाले", "bn": "হয়ে গেছে", "gu": "થઈ ગયું", "pa": "ਹੋ ਗਿਆ", "or": "ହୋଇଗଲା", "ur": "ہو گیا",
}


def is_indian(code: str) -> bool:
    return code in INDIAN_LANGUAGES
