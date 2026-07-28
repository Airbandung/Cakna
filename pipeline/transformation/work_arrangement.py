from transformation.constant import (
    REMOTE_KEYWORDS, 
    HYBRID_KEYWORDS, 
    ONSITE_KEYWORDS
    )

def parse_work_arrangement(text):

    if not text:
        return "Unknown"

    text = text.lower()


    for keyword in REMOTE_KEYWORDS:
        if keyword in text:
            return "Remote"


    for keyword in HYBRID_KEYWORDS:
        if keyword in text:
            return "Hybrid"


    for keyword in ONSITE_KEYWORDS:
        if keyword in text:
            return "On-site"


    return "Unknown"