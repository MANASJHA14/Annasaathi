"""
AnnaSaathi - English / Hindi UI strings. Server-side toggle: GET /lang/hi stores session["lang"]="hi" (and users.lang when logged in);
templates call t("key") which uses the session language and falls back to English, so a missing Hindi string never breaks a page.
Use the Noto Sans Devanagari font (a local .woff2 file in static/, no CDN) so the demo works offline.
Farmer-friendly labels replace technical names everywhere in the UI ("Sell now / Wait", not "Sell-vs-Hold").
Have a Hindi speaker review these strings before the demo.
"""
STR = {
    "en": {
        "tagline": "A trusted deal, the right price", "login": "Log in", "register": "Register", "phone": "Phone number", "password": "Password",
        "crop": "Crop", "quantity": "Quantity (quintal)", "price": "Price (per quintal)", "listings": "Crop Listings",
        "contact": "Contact seller", "propose": "Propose price", "accept": "Accept price", "deal_confirmed": "Deal confirmed",
        "trust_score": "Trust Score", "vouch": "{n} people vouch", "not_enough_history": "Not enough history yet",
        "right_deals": "Deals done right", "replies_on_time": "Replies on time", "disputes": "Disputes",
        "advice_sell": "Sell now", "advice_wait": "Wait", "advice_none": "No clear trend: sell when you need cash",
        "msp": "Support price (MSP)", "data_as_of": "Price data as of {d}", "paid": "Paid", "pending": "Pending",
        "report_bad_input": "Report Bad Input", "why_this_score": "Why this score?", "privacy_notice": "Privacy policy",
        "delete_account": "Delete my account", "consent": "I agree to the privacy terms", "mid_score_tip": "One regular buyer gives a mid score. It rises as more people deal with you.",
        "home": "Home", "dealers": "Input Dealers", "prices": "Mandi Rates", "my_deals": "My Deals", "admin": "Admin Queue", "logout": "Log out", "privacy": "Privacy Policy",
    },
    "hi": {
        "tagline": "भरोसेमंद सौदा, सही दाम", "login": "लॉगिन", "register": "पंजीकरण", "phone": "फ़ोन नंबर", "password": "पासवर्ड",
        "crop": "फसल", "quantity": "मात्रा (क्विंटल)", "price": "भाव (प्रति क्विंटल)", "listings": "फसल लिस्टिंग्स",
        "contact": "विक्रेता से संपर्क करें", "propose": "दाम प्रस्तावित करें", "accept": "यह दाम मंज़ूर करें", "deal_confirmed": "सौदा पक्का",
        "trust_score": "भरोसा स्कोर", "vouch": "{n} लोगों ने भरोसा किया", "not_enough_history": "अभी पर्याप्त इतिहास नहीं है",
        "right_deals": "सही सौदे", "replies_on_time": "समय पर जवाब", "disputes": "विवाद",
        "advice_sell": "अभी बेचें", "advice_wait": "रुकें और देखें", "advice_none": "कोई साफ़ रुझान नहीं: ज़रूरत पर बेचें",
        "msp": "न्यूनतम समर्थन मूल्य", "data_as_of": "भाव का डेटा {d} तक का", "paid": "पैसा मिला", "pending": "बाकी",
        "report_bad_input": "खराब खाद/बीज शिकायत", "why_this_score": "यह स्कोर क्यों?", "privacy_notice": "गोपनीयता नीति",
        "delete_account": "मेरा खाता हटाएँ", "consent": "मैं गोपनीयता शर्तों से सहमत हूँ", "mid_score_tip": "एक नियमित खरीदार से मध्यम स्कोर मिलता है। जैसे-जैसे ज़्यादा लोग आपसे सौदा करेंगे, यह बढ़ेगा।",
        "home": "होम", "dealers": "खाद-बीज विक्रेता", "prices": "मंडी भाव", "my_deals": "मेरे सौदे", "admin": "एडमिन पैनल", "logout": "लॉगआउट", "privacy": "गोपनीयता नीति",
    },
}


def t(key, lang="en", **kw):
    text = STR.get(lang, {}).get(key) or STR["en"].get(key, key)
    return text.format(**kw) if kw else text
