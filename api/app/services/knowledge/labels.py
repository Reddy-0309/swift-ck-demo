"""Words shown with a block type. The ones outside English are drafts until a native reader
has checked them, like the rest of the interface."""

from __future__ import annotations

LABELS: dict[str, dict[str, str]] = {
    "en": {"warning": "Warning", "prohibition": "Do not", "condition": "Before you start",
           "exception": "Exception", "escalation": "Get help", "note": "Note"},
    "kn": {"warning": "ಎಚ್ಚರಿಕೆ", "prohibition": "ಮಾಡಬೇಡಿ", "condition": "ಪ್ರಾರಂಭಿಸುವ ಮೊದಲು",
           "exception": "ವಿನಾಯಿತಿ", "escalation": "ಮೇಲಧಿಕಾರಿಗೆ ತಿಳಿಸಿ", "note": "ಸೂಚನೆ"},
    "ta": {"warning": "எச்சரிக்கை", "prohibition": "செய்யக்கூடாது", "condition": "தொடங்கும் முன்",
           "exception": "விதிவிலக்கு", "escalation": "மேலதிகாரிக்குத் தெரிவிக்கவும்",
           "note": "குறிப்பு"},
    "te": {"warning": "హెచ్చరిక", "prohibition": "చేయవద్దు", "condition": "ప్రారంభించే ముందు",
           "exception": "మినహాయింపు", "escalation": "పై అధికారికి తెలియజేయండి", "note": "గమనిక"},
    "hi": {"warning": "चेतावनी", "prohibition": "ऐसा न करें", "condition": "शुरू करने से पहले",
           "exception": "अपवाद", "escalation": "वरिष्ठ को सूचित करें", "note": "नोट"},
    "ml": {"warning": "മുന്നറിയിപ്പ്", "prohibition": "ചെയ്യരുത്", "condition": "തുടങ്ങുന്നതിന് മുമ്പ്",
           "exception": "ഒഴിവാക്കൽ", "escalation": "മേലധികാരിയെ അറിയിക്കുക", "note": "കുറിപ്പ്"},
    "mr": {"warning": "इशारा", "prohibition": "हे करू नका", "condition": "सुरू करण्यापूर्वी",
           "exception": "अपवाद", "escalation": "वरिष्ठांना कळवा", "note": "टीप"},
    "bn": {"warning": "সতর্কতা", "prohibition": "করবেন না", "condition": "শুরু করার আগে",
           "exception": "ব্যতিক্রম", "escalation": "ঊর্ধ্বতনকে জানান", "note": "নোট"},
    "ar": {"warning": "تحذير", "prohibition": "لا تفعل", "condition": "قبل أن تبدأ",
           "exception": "استثناء", "escalation": "أبلغ المشرف", "note": "ملاحظة"},
    "fr": {"warning": "Avertissement", "prohibition": "Ne pas faire",
           "condition": "Avant de commencer",
           "exception": "Exception", "escalation": "Demander de l'aide", "note": "Remarque"},
    "es": {"warning": "Advertencia", "prohibition": "No hacer", "condition": "Antes de empezar",
           "exception": "Excepción", "escalation": "Pedir ayuda", "note": "Nota"},
    "de": {"warning": "Warnung", "prohibition": "Verboten", "condition": "Vor dem Start",
           "exception": "Ausnahme", "escalation": "Hilfe holen", "note": "Hinweis"},
}  # fmt: skip
