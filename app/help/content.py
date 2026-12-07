"""Albanian help-center content.

Content is developer-authored and versioned with the code. Every article must
describe only behaviour that is implemented. Text is rendered with Jinja
autoescaping (no raw HTML). `links` reference real endpoints and are shown
only when the endpoint exists and, where given, the reader holds the permission.
"""
import unicodedata


CATEGORIES = {
    "fillimi": "Fillimi",
    "shitjet": "Shitjet",
    "katalogu": "Katalogu dhe stoku",
    "logjistika": "Logjistika",
    "financat": "Financat dhe raportet",
    "llogaria": "Llogaria, ekipi dhe abonimi",
}


ARTICLES = [
    {
        "slug": "fillimi-me-postaflow",
        "category": "fillimi",
        "title": "Fillimi me PostaFlow",
        "summary": "Hapat e parë pas regjistrimit të biznesit.",
        "keywords": "fillimi regjistrim prove biznes i ri hapat e pare onboarding",
        "sections": [
            ("Regjistrimi", [
                "Pas regjistrimit krijohet hapësira e biznesit dhe aktivizohet një periudhë prove 14-ditore.",
                "Verifikoni email-in nga lidhja e verifikimit. Pa konfigurim të një shërbimi email-i, lidhja nuk dërgohet automatikisht.",
            ]),
            ("Hapat e rekomanduar", [
                "1. Plotësoni profilin e biznesit te Cilësimet (adresë, email kontakti, zona kohore).",
                "2. Shtoni produktet dhe stokun fillestar.",
                "3. Shtoni klientët ose krijojini gjatë regjistrimit të porosisë.",
                "4. Shtoni korrierët me tarifat e tyre.",
                "5. Krijoni porosinë e parë dhe më pas dërgesën.",
                "Lista e hapave të fillimit në panel tregon progresin bazuar në të dhënat reale të biznesit.",
            ]),
        ],
        "links": [("Lista e fillimit", "onboarding.index", None)],
    },
    {
        "slug": "porosite",
        "category": "shitjet",
        "title": "Menaxhimi i porosive",
        "summary": "Krijimi, statuset, redaktimi, dublikimi dhe arkivimi i porosive.",
        "keywords": "porosi porosite status konfirmim pergatitje anulim redaktim dublikim arkivim printim pdf",
        "sections": [
            ("Statuset", [
                "Rrjedha e statuseve: E re → Konfirmuar → Në përgatitje → Gati për dërgesë → Dërguar → Dorëzuar ose Kthyer. Një porosi mund të anulohet para dërgimit.",
                "Çdo ndryshim statusi ruhet në historikun e aktivitetit të porosisë.",
            ]),
            ("Stoku dhe çmimet", [
                "Porosia rezervon stokun e produkteve ose varianteve të zgjedhura. Rezervimi konsumohet një herë kur porosia dërgohet dhe lirohet kur porosia anulohet.",
                "Çmimi i shitjes dhe kostoja ruhen në momentin e porosisë, prandaj raportet historike nuk ndryshojnë kur ndryshoni çmimet e produkteve.",
            ]),
            ("Redaktimi, dublikimi dhe arkivimi", [
                "Porosia mund të redaktohet vetëm para dërgimit.",
                "Dublikimi krijon një porosi të re me të njëjtat artikuj dhe referencë te porosia origjinale.",
                "Arkivimi e heq porosinë nga lista kryesore pa ndryshuar stokun ose totalet financiare; porosia mund të rikthehet.",
                "Nga detajet e porosisë mund të printoni përmbledhjen HTML/PDF ose fletën e paketimit. Këto janë dokumente operative, jo fatura fiskale.",
            ]),
        ],
        "links": [("Porositë", "orders.index", "view_orders")],
    },
    {
        "slug": "klientet",
        "category": "shitjet",
        "title": "Klientët",
        "summary": "Profilet e klientëve, kërkimi, arkivimi dhe eksportet.",
        "keywords": "klient kliente profil telefon kerkim dublikate arkivim eksport csv excel",
        "sections": [
            ("Profili i klientit", [
                "Çdo klient ka emër, telefon, qytet dhe adresë, si dhe statistika të blerjeve.",
                "Gjatë regjistrimit sistemi paralajmëron për klientë të mundshëm të dyfishtë sipas telefonit.",
            ]),
            ("Arkivimi dhe eksporti", [
                "Klientët mund të arkivohen dhe rikthehen pa humbur historikun e porosive.",
                "Lista e klientëve mund të eksportohet në CSV ose Excel nga përdoruesit me leje eksporti.",
            ]),
        ],
        "links": [("Klientët", "customers.index", "view_customers")],
    },
    {
        "slug": "produktet-dhe-stoku",
        "category": "katalogu",
        "title": "Produktet, variantet dhe stoku",
        "summary": "Kategoritë, furnitorët, variantet, stoku i disponueshëm dhe importi.",
        "keywords": "produkt produkte variant variante stok inventar minimum stok i ulet kategori furnitor import eksport",
        "sections": [
            ("Stoku fizik, i rezervuar dhe i disponueshëm", [
                "Stoku i disponueshëm = stoku fizik − stoku i rezervuar nga porositë e hapura.",
                "Stoku nuk mund të bëhet negativ dhe stoku i rezervuar nuk mund të kalojë stokun fizik.",
                "Çdo lëvizje stoku (rregullim, rezervim, dërgim, rikthim) regjistrohet në historikun e lëvizjeve.",
            ]),
            ("Stoku i ulët", [
                "Për çdo produkt ose variant mund të vendosni një stok minimal. Kur stoku i disponueshëm bie në ose nën këtë nivel, artikulli shfaqet si stok i ulët te Inventari dhe krijohet një njoftim për përdoruesit që shohin produktet.",
            ]),
            ("Importi dhe eksporti", [
                "Produktet mund të importohen nga CSV ose Excel me parapamje para konfirmimit (deri në 2 MB dhe 5000 rreshta).",
            ]),
        ],
        "links": [("Inventari", "products.inventory", "view_products"), ("Produktet", "products.index", "view_products")],
    },
    {
        "slug": "korrieret-dhe-dergesat",
        "category": "logjistika",
        "title": "Korrierët dhe dërgesat",
        "summary": "Tarifat e korrierëve, krijimi i dërgesave, statuset dhe manifestet.",
        "keywords": "korrier korrieret dergese dergesa tracking gjurmim manifest tarife tranzit vonese",
        "sections": [
            ("Korrierët", [
                "Për çdo korrier mund të vendosni tarifa sipas qytetit, tarifë dorëzimi dhe kthimi, si dhe komision.",
            ]),
            ("Dërgesat", [
                "Dërgesa lidhet me një porosi dhe një korrier me numër gjurmimi. Statuset: Në pritje, Dorëzuar korrierit, Në tranzit, Dorëzuar, Dështuar, Kthyer, Anuluar.",
                "Manifesti i printueshëm dhe eksportet CSV/Excel janë në faqen e dërgesave.",
                "Dërgesat që qëndrojnë te korrieri më gjatë se afati i konfiguruar gjenerojnë një njoftim vonese.",
            ]),
        ],
        "links": [("Dërgesat", "shipments.index", "view_shipments"), ("Korrierët", "couriers.index", "view_couriers")],
    },
    {
        "slug": "rakordimi-cod",
        "category": "logjistika",
        "title": "Rakordimi i pagesave COD",
        "summary": "Rakordimi i shumave të arkëtuara nga korrierët.",
        "keywords": "cod rakordim pagese arketim korrier diferenca transferim import",
        "sections": [
            ("Si funksionon", [
                "Rakordimi krahason shumën e pritur, të arkëtuar dhe të transferuar nga korrieri për porositë me pagesë në dorëzim.",
                "Diferenca pozitive konsiderohet shumë e pashlyer nga korrieri dhe gjeneron një njoftim.",
                "Transferimet nga korrieri janë lëvizje parash, jo të ardhura të reja.",
                "Rakordimet mund të krijohen manualisht ose të importohen nga CSV/Excel.",
            ]),
        ],
        "links": [("Rakordimi i pagesave", "reconciliation.index", "view_settlements")],
    },
    {
        "slug": "kthimet",
        "category": "logjistika",
        "title": "Kthimet dhe rikthimi në stok",
        "summary": "Regjistrimi i kthimeve dhe miratimi i rikthimit në stok.",
        "keywords": "kthim kthime rimbursim rikthim ne stok gjendje produkt i demtuar",
        "sections": [
            ("Rikthimi në stok", [
                "Regjistrimi i një kthimi nuk e rrit automatikisht stokun.",
                "Stoku rikthehet vetëm pasi produkti është marrë fizikisht dhe rikthimi është miratuar për gjendje të rishitshme.",
                "Kthimet e pjesshme dhe produktet e dëmtuara shfaqen te raportet e kthimeve.",
            ]),
        ],
        "links": [("Kthimet", "returns.index", "view_returns")],
    },
    {
        "slug": "financat",
        "category": "financat",
        "title": "Shpenzimet dhe financat",
        "summary": "Si llogariten të ardhurat, fitimi dhe fluksi i parasë.",
        "keywords": "financa fitim te ardhura shpenzime fluksi i parase rentabilitet kosto cogs",
        "sections": [
            ("Rregullat e llogaritjes", [
                "Të ardhurat njihen vetëm për porositë e dorëzuara dhe jo të anuluara, me çmimet historike të porosisë.",
                "Kostoja e mallrave përdor koston historike të artikujve dhe zbret sasitë e kthyera.",
                "Fitimi operativ zbret shpenzimet e regjistruara, komisionet e korrierëve dhe shpenzimet e kthimeve.",
            ]),
            ("Kufizime", [
                "PostaFlow është sistem menaxhimi dhe analitike, jo sistem i certifikuar kontabiliteti ose fiskalizimi.",
            ]),
        ],
        "links": [("Përmbledhje financiare", "financial.overview", "view_financial_reports"), ("Shpenzimet", "expenses.index", "view_expenses")],
    },
    {
        "slug": "raportet-dhe-eksportet",
        "category": "financat",
        "title": "Raportet dhe eksportet",
        "summary": "Qendra e raporteve, periudhat dhe eksportet CSV, Excel dhe PDF.",
        "keywords": "raport raporte analitike eksport csv excel xlsx pdf periudhe krahasim",
        "sections": [
            ("Qendra e raporteve", [
                "Raportet përfshijnë shitjet, klientët, korrierët, pagesat COD, kthimet, inventarin dhe financat, me krahasim periudhash.",
                "Periudhat e zgjedhura llogariten sipas zonës kohore të biznesit.",
                "Raportet mund të eksportohen në CSV, Excel ose PDF nga përdoruesit me leje.",
            ]),
        ],
        "links": [("Raportet", "reports.center", "view_sales_reports")],
    },
    {
        "slug": "ekipi-dhe-lejet",
        "category": "llogaria",
        "title": "Ekipi, rolet dhe lejet",
        "summary": "Ftesat, rolet dhe lejet individuale të punonjësve.",
        "keywords": "ekip punonjes ftese rol leje pronar menaxher magazinier financa caktivizim",
        "sections": [
            ("Ftesat", [
                "Pronari mund të ftojë punonjës me një rol. Ftesa shfaqet si lidhje e sigurt njëpërdorimshe që duhet t'ia dërgoni vetë personit, sepse dërgimi automatik i email-eve nuk është aktiv.",
            ]),
            ("Rolet dhe lejet", [
                "Rolet e disponueshme: pronar, menaxher, punonjës, shitje, magazinë dhe financa. Lejet mund të përshtaten për çdo punonjës.",
                "Numri i përdoruesve kufizohet sipas planit të abonimit.",
            ]),
        ],
        "links": [("Punonjësit", "team.index", "manage_team")],
    },
    {
        "slug": "abonimi-dhe-prova",
        "category": "llogaria",
        "title": "Abonimi dhe periudha e provës",
        "summary": "Prova 14-ditore, kufijtë e planit, rinovimi manual dhe skadimi.",
        "keywords": "abonim plan prove rinovim pagese skadim kufi perdorim fature",
        "sections": [
            ("Prova dhe kufijtë", [
                "Çdo biznes i ri ka 14 ditë provë. Faqja e abonimit tregon ditët e mbetura dhe përdorimin e kufijve të planit, me paralajmërime në 80%, 90% dhe 100%.",
                "Para skadimit të provës ose periudhës së abonimit dërgohen njoftime në aplikacion.",
            ]),
            ("Rinovimi", [
                "Pagesat nuk procesohen automatikisht. Kërkesa e rinovimit regjistrohet me referencën e pagesës dhe verifikohet manualisht nga administratori i platformës.",
            ]),
            ("Pas skadimit", [
                "Të dhënat nuk fshihen. Mund t'i shikoni dhe eksportoni, por krijimi i të dhënave të reja bllokohet deri në rinovim.",
            ]),
        ],
        "links": [("Abonimi", "subscriptions.index", "manage_subscription")],
    },
    {
        "slug": "siguria-e-llogarise",
        "category": "llogaria",
        "title": "Siguria e llogarisë",
        "summary": "Fjalëkalimi, rivendosja dhe verifikimi i email-it.",
        "keywords": "fjalekalim siguri rivendos harrova verifikim email hyrje llogari",
        "sections": [
            ("Fjalëkalimi", [
                "Fjalëkalimi mund të ndryshohet nga menyja e profilit. Fjalëkalimi i ri duhet të ketë të paktën 12 karaktere, të paktën një shkronjë dhe një numër. Pas ndryshimit mbyllen të gjitha seancat e hapura, edhe në pajisje të tjera; hyni përsëri me fjalëkalimin e ri.",
                "Nëse e keni harruar fjalëkalimin, përdorni “Harrova fjalëkalimin” në faqen e hyrjes. Lidhja e rivendosjes është njëpërdorimshe dhe skadon shpejt.",
                "Përpjekjet e shumta të dështuara për hyrje kufizohen përkohësisht.",
            ]),
        ],
        "links": [("Ndrysho fjalëkalimin", "settings.change_password", None)],
    },
    {
        "slug": "njoftimet",
        "category": "llogaria",
        "title": "Njoftimet",
        "summary": "Llojet e njoftimeve dhe preferencat.",
        "keywords": "njoftim njoftime zile alarm preferenca email stok vonese cod abonim",
        "sections": [
            ("Llojet e njoftimeve", [
                "Stok i ulët, porosi të vonuara, dërgesa të vonuara, shuma COD të pashlyera, skadimi i provës ose abonimit dhe përgjigjet e mbështetjes.",
                "Çdo përdorues sheh vetëm njoftimet e biznesit aktiv dhe vetëm për modulet ku ka leje. I njëjti alarm nuk përsëritet për të njëjtën ngjarje.",
            ]),
            ("Preferencat", [
                "Te Preferencat e njoftimeve mund të çaktivizoni njoftimet në aplikacion ose të zgjidhni njoftimet me email. Dërgimi i email-eve kërkon aktivizim nga platforma dhe aktualisht nuk është aktiv.",
            ]),
        ],
        "links": [("Njoftimet", "notifications.index", None), ("Preferencat", "notifications.preferences", None)],
    },
    {
        "slug": "mbeshtetja",
        "category": "llogaria",
        "title": "Kërkesat për mbështetje",
        "summary": "Si të hapni dhe ndiqni një kërkesë për mbështetje.",
        "keywords": "mbeshtetje ndihme kerkese tiket problem kontakt support",
        "sections": [
            ("Hapja e kërkesës", [
                "Zgjidhni kategorinë dhe prioritetin, përshkruani problemin dhe dërgoni kërkesën. Mos përfshini fjalëkalime ose të dhëna të panevojshme personale.",
                "Kur ekipi i PostaFlow përgjigjet, merrni një njoftim në aplikacion.",
                "Çdo anëtar sheh kërkesat e veta; përdoruesit me leje për cilësimet e biznesit shohin të gjitha kërkesat e biznesit.",
            ]),
        ],
        "links": [("Mbështetja", "support.index", None)],
    },
]

FAQ = [
    ("Sa zgjat prova falas?", "Çdo biznes i ri fillon me një periudhë prove 14-ditore."),
    ("A ka pagesë automatike?", "Jo. Kërkesat e rinovimit regjistrohen dhe verifikohen manualisht nga administratori i platformës."),
    ("Çfarë ndodh kur skadon abonimi?", "Të dhënat ruhen dhe mund të shikohen e eksportohen, por krijimi i të dhënave të reja bllokohet deri në rinovim."),
    ("A është PostaFlow sistem kontabiliteti i certifikuar?", "Jo. PostaFlow është platformë menaxhimi dhe analitike, jo sistem i certifikuar kontabiliteti ose fiskalizimi."),
    ("A integrohet PostaFlow me korrierët?", "Aktualisht jo. Dërgesat dhe statuset regjistrohen manualisht ose me import; integrimet me API të korrierëve nuk janë aktive."),
    ("Pse nuk më erdhi email-i?", "Dërgimi automatik i email-eve nuk është aktivizuar ende. Ftesat e ekipit shfaqen si lidhje që i dërgoni vetë."),
    ("Kush i sheh të dhënat e biznesit tim?", "Vetëm anëtarët aktivë të biznesit tuaj, sipas lejeve të tyre. Të dhënat e çdo biznesi janë të ndara nga bizneset e tjera."),
]

# Blueprint -> article slug, for contextual help from the application shell.
CONTEXT_MAP = {
    "dashboard": "fillimi-me-postaflow",
    "onboarding": "fillimi-me-postaflow",
    "orders": "porosite",
    "customers": "klientet",
    "products": "produktet-dhe-stoku",
    "couriers": "korrieret-dhe-dergesat",
    "shipments": "korrieret-dhe-dergesat",
    "reconciliation": "rakordimi-cod",
    "returns": "kthimet",
    "expenses": "financat",
    "financial": "financat",
    "reports": "raportet-dhe-eksportet",
    "team": "ekipi-dhe-lejet",
    "subscriptions": "abonimi-dhe-prova",
    "settings": "siguria-e-llogarise",
    "notifications": "njoftimet",
    "support": "mbeshtetja",
}

_BY_SLUG = {article["slug"]: article for article in ARTICLES}


def get_article(slug):
    return _BY_SLUG.get(slug)


def context_slug(blueprint):
    return CONTEXT_MAP.get(blueprint or "")


def normalize(text):
    """Lowercase and strip diacritics so 'ë'/'e' and 'ç'/'c' match."""
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _haystack(article):
    parts = [article["title"], article["summary"], article["keywords"]]
    for heading, paragraphs in article["sections"]:
        parts.append(heading)
        parts.extend(paragraphs)
    return normalize(" ".join(parts))


_INDEX = {article["slug"]: _haystack(article) for article in ARTICLES}


def search(query):
    terms = [term for term in normalize(query).split() if len(term) >= 2][:10]
    if not terms:
        return [], []
    scored = []
    for article in ARTICLES:
        haystack = _INDEX[article["slug"]]
        if all(term in haystack for term in terms):
            title = normalize(article["title"])
            score = sum(3 if term in title else 1 for term in terms)
            scored.append((score, article))
    scored.sort(key=lambda item: -item[0])
    faq = [
        (question, answer) for question, answer in FAQ
        if all(term in normalize(question + " " + answer) for term in terms)
    ]
    return [article for _, article in scored], faq
