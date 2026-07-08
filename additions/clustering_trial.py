import json
import urllib.request
from langdetect import detect
from deep_translator import GoogleTranslator


apikey = "123aede532c4ad7da12211207594a091"

countries = ["ua", "us", "gb", "ca", "au"]
all_articles = []   # ⭐ MASTER LIST

for country in countries:

    print(f"\n Fetching articles for country: {country}")

    url = f"https://gnews.io/api/v4/top-headlines?country={country}&max=10&apikey={apikey}"

    with urllib.request.urlopen(url) as response:
        data = json.loads(response.read().decode("utf-8"))
        articles = data.get("articles", [])

        for article in articles:

            title = article.get("title", "")
            description = article.get("description", "")
            link = article.get("url", "")

            # ---------- LANGUAGE NORMALIZATION ----------
            try:
                lang = detect(title)
            except:
                lang = "unknown"

            if lang != "en":
                title = GoogleTranslator(source="auto", target="en").translate(title)
                description = GoogleTranslator(source="auto", target="en").translate(description)

            # ---------- STORE ARTICLE ----------
            all_articles.append({
                "country": country,
                "title": title,
                "description": description,
                "url": link
            })

# ---------- WRITE TO FILE ----------
with open("articles.json", "w", encoding="utf-8") as f:
    json.dump(all_articles, f, indent=2, ensure_ascii=False)

print("\n✅ Saved all articles to articles.json")
