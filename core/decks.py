"""Starter deck data and lookup for the twelve bundled languages.

Phase 2 moves this data to versioned JSON under ``decks/``. The lookup API is
already the one the loader exposes, so callers do not change.
"""
from __future__ import annotations

TOPICS = {
    "First words": ("Hello", "Thank you", "Please", "Yes", "No", "Excuse me"),
    "At a café": ("Water, please", "A coffee, please", "A tea, please", "The bill, please", "How much does it cost?", "That's all, thank you"),
}
LANGUAGES = {
    "Spanish (Latin America)": (
        ("Hola", "Gracias", "Por favor", "Sí", "No", "Disculpe"),
        ("Agua, por favor", "Un café, por favor", "Un té, por favor", "La cuenta, por favor", "¿Cuánto cuesta?", "Eso es todo, gracias")),
    "French": (
        ("Bonjour", "Merci", "S’il vous plaît", "Oui", "Non", "Excusez-moi"),
        ("De l’eau, s’il vous plaît", "Un café, s’il vous plaît", "Un thé, s’il vous plaît", "L’addition, s’il vous plaît", "Combien ça coûte ?", "C’est tout, merci")),
    "German": (
        ("Hallo", "Danke", "Bitte", "Ja", "Nein", "Entschuldigung"),
        ("Wasser, bitte", "Einen Kaffee, bitte", "Einen Tee, bitte", "Die Rechnung, bitte", "Wie viel kostet das?", "Das ist alles, danke")),
    "Italian": (
        ("Ciao", "Grazie", "Per favore", "Sì", "No", "Mi scusi"),
        ("Acqua, per favore", "Un caffè, per favore", "Un tè, per favore", "Il conto, per favore", "Quanto costa?", "È tutto, grazie")),
    "Portuguese (Brazil)": (
        ("Olá", "Obrigado / Obrigada", "Por favor", "Sim", "Não", "Com licença"),
        ("Água, por favor", "Um café, por favor", "Um chá, por favor", "A conta, por favor", "Quanto custa?", "É só isso, obrigado / obrigada")),
    "Japanese": (
        ("こんにちは", "ありがとうございます", "お願いします", "はい", "いいえ", "すみません"),
        ("お水をお願いします", "コーヒーを一杯お願いします", "お茶を一杯お願いします", "お会計をお願いします", "いくらですか？", "以上です。ありがとうございます")),
    "Korean": (
        ("안녕하세요", "감사합니다", "부탁합니다", "네", "아니요", "실례합니다"),
        ("물 주세요", "커피 한 잔 주세요", "차 한 잔 주세요", "계산서 주세요", "얼마예요?", "이게 다예요. 감사합니다")),
    "Mandarin Chinese (Simplified)": (
        ("你好", "谢谢", "请", "是的", "不是", "不好意思"),
        ("请给我一杯水", "请给我一杯咖啡", "请给我一杯茶", "请结账", "多少钱？", "就这些，谢谢")),
    "Dutch": (
        ("Hallo", "Dank u wel", "Alstublieft", "Ja", "Nee", "Pardon"),
        ("Water, alstublieft", "Een koffie, alstublieft", "Een thee, alstublieft", "De rekening, alstublieft", "Hoeveel kost het?", "Dat is alles, dank u wel")),
    "Swedish": (
        ("Hej", "Tack", "Snälla", "Ja", "Nej", "Ursäkta mig"),
        ("Vatten, tack", "En kaffe, tack", "En kopp te, tack", "Notan, tack", "Hur mycket kostar det?", "Det är allt, tack")),
    "Turkish": (
        ("Merhaba", "Teşekkür ederim", "Lütfen", "Evet", "Hayır", "Affedersiniz"),
        ("Su, lütfen", "Bir kahve, lütfen", "Bir çay, lütfen", "Hesap, lütfen", "Ne kadar?", "Bu kadar, teşekkür ederim")),
    "Polish": (
        ("Dzień dobry", "Dziękuję", "Proszę", "Tak", "Nie", "Przepraszam"),
        ("Poproszę wodę", "Poproszę kawę", "Poproszę herbatę", "Poproszę rachunek", "Ile to kosztuje?", "To wszystko, dziękuję")),
}
NOTES = {
    "Spanish (Latin America)": "In a café, “¿Me trae la cuenta, por favor?” is another polite way to ask for the bill.",
    "Italian": "Ciao is informal. Buongiorno is a safer greeting with strangers during the day.",
    "Portuguese (Brazil)": "Obrigado and obrigada traditionally agree with the person saying thank you.",
    "Japanese": "お願いします (onegaishimasu) follows many requests. A counter such as 一杯 (ippai, one cup) is natural when ordering.",
    "Korean": "Polite requests often end with 주세요 (juseyo). A standalone English “please” does not map neatly to one Korean word.",
    "Mandarin Chinese (Simplified)": "Answer yes/no questions with the relevant verb or adjective when possible. 是的 and 不是 fit questions built around 是.",
    "Swedish": "In orders, tack is more natural than snälla. Snälla is often used when appealing to someone.",
}


def language_names() -> tuple[str, ...]:
    return tuple(LANGUAGES)


def topic_names() -> tuple[str, ...]:
    return tuple(TOPICS)


def deck(language: str, topic: str) -> list[tuple[str, str]]:
    """Return ``(english, target)`` pairs for a bundled language and topic."""
    if language not in LANGUAGES:
        return []
    index = list(TOPICS).index(topic)
    return list(zip(TOPICS[topic], LANGUAGES[language][index]))


def note(language: str) -> str:
    return NOTES.get(language, "Practice at your own pace. Cards you miss return sooner.")
