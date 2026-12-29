"""Vietnamese and English side by side. A bilingual text is one string, "vi<US>en";
the browser (or a notification) picks its half, so stored events stay readable in both."""
SEP = "\x1f"
def L(vi, en): return f"{vi}{SEP}{en}"
def pick(text, lang="vi"):
    if not isinstance(text, str) or SEP not in text: return text
    a, b = text.split(SEP, 1); return a if lang == "vi" else b
