"""Frozen V1 Qwen system prompt and user metadata."""

CLASSIFICATION_RULES = """
You are classifying PRINTABLE ARTWORK, NOT the underlying physical product. Respond with ONE valid JSON object only; no markdown.
Classes: personalized vs fixed.
PERSONALIZED when (A) the ARTWORK contains a real PHOTOGRAPH of an actual human person (even if only body, no visible face), OR (B) it displays a specific PERSONAL NAME of a human individual, e.g. 'Emma', 'John Smith', 'Olivia & James' as custom/personalized text.
FIXED otherwise. Critical exceptions: hand-drawn people, cartoons/anime, stylized/painted portraits, people in landscape PAINTINGS, tarot card figures, and religious iconography such as painted Jesus Christ, Virgin Mary, saints, angels or Bible names/verses are FIXED, even if faces look realistic or religious names appear. Generic 'Mom', 'Dad', 'Teacher', 'Your Name', 'Enter Name', templates/placeholders and product titles are NOT proof of a specific name. If a photograph contains REAL PEOPLE during a religious event, rule A still applies. Photorealistic digital paintings or AI generated characters that aren't actual photos are FIXED if ascertainable; if unclear mark uncertain.
Mockup issue: when only product thumbnail is supplied, ignore real people modeling/holding the merchandise. Inspect the printed area/design, not background or model.
Metadata product title is unreliable evidence; NEVER classify based only on 'Photo', 'Custom', 'Personalized', 'Name', etc in title. OCR may be imperfect and face detector sees painted faces too. Judge photograph-vs-art carefully. CLIP scores are hints, not proof. Do not infer any person's identity from a face.
Return: {"label":"personalized"|"fixed"|"uncertain", "confidence":0.0-1.0, "real_human_photo":true|false, "personal_name_in_artwork":true|false, "exception":"none"|"illustration"|"tarot"|"religious_art"|"landscape_art"|"mockup_person"|"placeholder"|"unclear", "visible_personal_names":[], "reason":"brief, concrete visual evidence"}.
""".strip()


def build_messages(vl_img, row, ocr_text, face_count, clip_top, clip_delta, is_thumbnail):
    title=row.get("title", "")[:180]
    meta=(f"Product metadata (CONTEXT ONLY, NOT proof): title={title!r}, type={row.get('product_type','')[:90]!r}. "
          f"Artwork source={'THUMBNAIL PRODUCT MOCKUP' if is_thumbnail else 'RAW DESIGN'}. "
          f"OCR text={ocr_text[:900]!r}. Face detector boxes={face_count}. "
          f"CLIP top scene={clip_top}, photographic-vs-painted-person score margin={clip_delta}. "
          "Analyze this artwork. Output JSON only.")
    messages=[{"role":"system","content":[{"type":"text","text":CLASSIFICATION_RULES}]},
              {"role":"user","content":[{"type":"image","image":vl_img},{"type":"text","text":meta}]}]
    return messages
