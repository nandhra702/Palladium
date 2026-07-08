import json
import urllib.request
import trafilatura
from langdetect import detect
import argostranslate.translate
import requests
from bs4 import BeautifulSoup



countries = {
    "ua": "Ukraine",
    "ru": "Russia",
    "il": "Israel",
    "au": "Australia",
    "us": "United States",
    "gb": "United Kingdom",
}

all_articles = []

installed_languages = argostranslate.translate.get_installed_languages()

# ---------------- TRANSLATION ----------------
def translate_text(text):
    try:
        if len(text) < 50:
            return text, False

        lang = detect(text)
    except:
        return text, False

    if lang == "en":
        return text, False

    try:
        from_lang = next((l for l in installed_languages if l.code == lang), None)
        to_lang = next((l for l in installed_languages if l.code == "en"), None)

        if from_lang and to_lang:
            translation = from_lang.get_translation(to_lang)
            return translation.translate(text), True
    except:
        pass

    return text, False


# ---------------- FETCH WITH HEADERS ----------------
def fetch_html(url):
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Accept-Language": "en-US,en;q=0.9",
        }
        res = requests.get(url, headers=headers, timeout=10)

        if res.status_code == 200:
            return res.text
        else:
            print(f"⚠️ HTTP {res.status_code}")
    except Exception as e:
        print(f"⚠️ Request failed: {e}")

    return None


# ---------------- FALLBACK PARSER ----------------
def fallback_extract(html):
    try:
        soup = BeautifulSoup(html, "html.parser")

        paragraphs = soup.find_all("p")
        text = " ".join(p.get_text() for p in paragraphs)

        return text.strip()
    except:
        return None


# ---------------- MAIN LOOP ----------------
for code, country_name in countries.items():

    print("\n" + "#" * 70)
    print(f"Fetching from {country_name}")

    url = f"https://gnews.io/api/v4/top-headlines?category=world&country={code}&max=5&apikey={apikey}"

    with urllib.request.urlopen(url) as response:
        data = json.loads(response.read().decode("utf-8"))
        articles = data["articles"]

        for i, article in enumerate(articles):

            print("\n" + "=" * 60)
            print(f"{country_name} Article {i+1}")

            title = article.get("title", "")
            link = article.get("url", "")

            # ---------- TITLE ----------
            title, title_translated = translate_text(title)

            print("Title:", title)
            if title_translated:
                print("(translated to english)")
            print("URL:", link)

            # ---------- CONTENT ----------
            content_text = ""
            translated_flag = False

            html = fetch_html(link)

            if not html:
                print("❌ Failed to download page")
                continue

            # --- TRY TRAFILATURA ---
            content = trafilatura.extract(html)

            # --- FALLBACK ---
            if not content:
                print("⚠️ Trafilatura failed, using fallback parser...")
                content = fallback_extract(html)

            if content:
                content = " ".join(content.split())

                if len(content) < 200:
                    print("⚠️ Content too short, skipping...")
                    continue

                words = content.split(" ")
                content_text = " ".join(words[:3000])

                content_text, translated_flag = translate_text(content_text)

                print("\n--- Article Content (preview) ---")
                print(content_text[:1200])

                if translated_flag:
                    print("\n(translated to english)")

                # ---------- STORE ----------
                all_articles.append({
                    "country": country_name,
                    "title": title,
                    "url": link,
                    "content": content_text,
                    "translated": "translated to english" if (title_translated or translated_flag) else "original english"
                })

            else:
                print("❌ Could not extract article content.")


# ---------- SAVE ----------
with open("articles.json", "w", encoding="utf-8") as f:
    json.dump(all_articles, f, indent=2, ensure_ascii=False)

print("\nSaved articles to articles.json")